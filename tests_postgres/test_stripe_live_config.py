"""Production Live contract doubles; all commercial writes stay in disposable PostgreSQL."""

from contextlib import contextmanager
from functools import partial
import json
from types import SimpleNamespace
from unittest.mock import mock_open, patch

import stripe
from django.conf import settings
from django.core import mail
from django.db import connection, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from applications.order.forms import CheckoutForm
from applications.order.models import PaymentEvent, PaymentNotification
from applications.order.stripe import Stripe, stripe_calls_enabled
from katyshop303.settings.base import get_secret
from katyshop303.settings.secret_source import load_secret
from tests_postgres.test_f14b import StripeFixtures


class ProductionStripeLiveTests(StripeFixtures, TestCase):
    def setUp(self):
        super().setUp()
        source = {
            'STRIPE_PRIVATE_KEY': 'sk_live_synthetic_postgres_only',
            'STRIPE_ENDPOINT_SECRET': 'whsec_synthetic_live_postgres_only',
            'PAYPAL_CLIENT_ID': 'synthetic-client',
            'PAYPAL_CLIENT_SECRET': 'synthetic-secret',
            'PAYPAL_LIVE_MERCHANT_ID': 'synthetic-merchant',
        }
        with patch.dict('os.environ', {'KATYSHOP303_STRIPE_ENVIRONMENT': 'live',
                                      'KATYSHOP303_PAYPAL_ENVIRONMENT': 'live'}), patch(
                'katyshop303.settings.secret_source.open',
                mock_open(read_data=json.dumps(source)), create=True):
            self.live_secrets = load_secret('katyshop303.settings.prod', 'synthetic-only.json')
        self.response.update(livemode=True, id='cs_live_synthetic_contract',
                             url='https://checkout.stripe.com/c/pay/cs_live_synthetic_contract')

    @contextmanager
    def production_contract(self, *, enabled=True, database='synthetic_production'):
        # Only provider modules receive production configuration doubles. Django's
        # settings, ORM connection, test DB name and runner protections are untouched.
        config = {'ENGINE': 'django.db.backends.postgresql', 'NAME': database}
        production = SimpleNamespace(
            SETTINGS_MODULE='katyshop303.settings.prod', PAYPAL_ENVIRONMENT='live',
            STRIPE_ENVIRONMENT='live', STRIPE_LIVE_ENABLED=enabled,
            DATABASES={'default': config})
        read_secret = partial(get_secret, secrets=self.live_secrets)
        self.assertEqual(settings.SETTINGS_MODULE, 'katyshop303.settings.postgres_test')
        self.assertEqual(connection.settings_dict['NAME'], 'test_katyshop303')
        with patch('applications.order.stripe.settings', production), patch(
                'applications.order.stripe.connection', SimpleNamespace(settings_dict=config)), patch(
                'applications.order.forms.settings', production), patch(
                'applications.order.views.settings', production), patch(
                'applications.order.stripe.get_secret', read_secret), patch(
                'applications.order.forms.get_secret', read_secret), patch(
                'applications.order.views.get_secret', read_secret):
            yield
        with connection.cursor() as cursor:
            cursor.execute('SELECT current_database()')
            self.assertEqual(cursor.fetchone(), ('test_katyshop303',))

    def signed_live_event(self, event, *, wrong_secret=False):
        body = json.dumps(event, separators=(',', ':'))
        secret = ('whsec_synthetic_wrong' if wrong_secret else
                  self.live_secrets['STRIPE_LIVE_ENDPOINT_SECRET'])
        signature = stripe.WebhookSignature.generate_signature_header(body, secret)
        return self.client.post(reverse('order_app:webhook_stripe'), data=body,
                                content_type='application/json', HTTP_STRIPE_SIGNATURE=signature)

    def live_event(self, *args, **kwargs):
        event = self.event(*args, **kwargs)
        event.update(livemode=True, object='event', api_version='2026-09-30.endive')
        event['data']['object'].update(id=self.response['id'], livemode=True,
                                      object='checkout.session', status='complete')
        return event

    def test_both_methods_render_and_live_session_uses_legacy_key_without_test_credentials(self):
        self.client.force_login(self.buyer)
        with self.production_contract(), patch('applications.order.stripe.stripe.StripeClient',
                                               return_value=self.sdk) as factory:
            response = self.client.get(reverse('order_app:checkout'))
            self.assertContains(response, 'value="Paypal"')
            self.assertContains(response, 'value="Stripe"')
            session = Stripe().create_order(
                self.order, self.attempt,
                'https://katyshop303.com' + reverse('order_app:payment_result', args=[self.attempt.pk]),
                'https://katyshop303.com' + reverse('order_app:retry_payment', args=[self.attempt.pk]) + '?cancel=1')
            self.assertEqual(session[0], 'cs_live_synthetic_contract')
            factory.assert_called_once_with(self.live_secrets['STRIPE_PRIVATE_KEY'],
                                           base_addresses={'api': 'https://api.stripe.com'},
                                           stripe_version='2026-09-30.endive')
            params = self.sdk.v1.checkout.sessions.create.call_args.args[0]
            self.assertEqual(params['payment_method_types'], ['card'])
            self.assertTrue(params['success_url'].startswith('https://katyshop303.com/'))
        self.assertFalse(any(name.startswith('STRIPE_TEST_') for name in self.live_secrets))
        self.assert_effects(False)

    def test_live_signed_confirmation_and_duplicates_keep_all_effects_and_notifications_once(self):
        with self.production_contract(), self.captureOnCommitCallbacks(execute=True):
            for event in (self.live_event(), self.live_event(), self.live_event('evt_live_second')):
                self.assertEqual(self.signed_live_event(event).status_code, 200)
        self.assert_effects(True)
        self.attempt.refresh_from_db()
        self.assertEqual((self.attempt.status, self.order.status), ('Paid', 'On hold'))
        notification = PaymentNotification.objects.get(order=self.order)
        self.assertEqual((notification.status, notification.attempts), ('Sent', 1))
        notices = [message for message in mail.outbox if f'#{self.order.pk}' in message.subject]
        self.assertEqual(len(notices), 2)
        self.assertEqual(PaymentEvent.objects.count(), 2)

    def test_live_signature_and_both_event_environments_remain_mandatory(self):
        with self.production_contract():
            self.assertEqual(self.signed_live_event(self.live_event(), wrong_secret=True).status_code, 400)
            self.assertEqual(self.signed_live_event(self.event()).status_code, 400)
            event = self.live_event()
            event['data']['object']['livemode'] = False
            self.assertEqual(self.signed_live_event(event).status_code, 400)
        self.assertFalse(PaymentEvent.objects.exists())
        self.assert_effects(False)

    def test_live_amount_and_currency_mismatch_still_require_review_without_fulfillment(self):
        for changes in ({'amount_total': 901}, {'currency': 'eur'}):
            with self.subTest(changes=changes), transaction.atomic():
                with self.production_contract():
                    self.assertEqual(self.signed_live_event(self.live_event(**changes)).status_code, 200)
                self.attempt.refresh_from_db()
                self.assertEqual(self.attempt.status, 'Review')
                self.assert_effects(False)
                transaction.set_rollback(True)
        self.attempt.refresh_from_db()

    def test_explicit_activation_and_test_database_guard_are_not_bypassed(self):
        for options in ({'enabled': False}, {'database': 'test_katyshop303'}):
            with self.subTest(options=options), self.production_contract(**options):
                self.assertFalse(stripe_calls_enabled())
                self.assertEqual([key for key, label in CheckoutForm().fields['payment_method'].choices], ['Paypal'])
                with self.assertRaises(ValueError):
                    Stripe()
                self.assertEqual(self.signed_live_event(self.live_event()).status_code, 503)
        self.assert_effects(False)

    def test_live_remains_forbidden_in_dev_and_automated_test_settings(self):
        for module in ('dev', 'postgres_test'):
            with self.subTest(module=module), override_settings(
                    SETTINGS_MODULE='katyshop303.settings.' + module,
                    STRIPE_ENVIRONMENT='live', STRIPE_LIVE_ENABLED=True):
                with self.assertRaisesRegex(ValueError, 'forbidden outside production'):
                    Stripe()
        self.sdk.v1.checkout.sessions.create.assert_not_called()
