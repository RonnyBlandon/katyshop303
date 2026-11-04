"""F-14B: synthetic Stripe audit on isolated PostgreSQL; no external API."""

import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch
from urllib.parse import parse_qs

import stripe
from stripe import StripeClient as InstalledStripeClient
from django.conf import settings
from django.db import connection, close_old_connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from applications.order.models import PaymentEvent
from applications.order.stripe import Stripe, stripe_calls_enabled
from applications.order.views import _payment_destination, _start_payment
from tests_postgres import test_f14 as f14


class StripeFixtures:
    setUp = f14.StripeTestModeTests.setUp
    create_session = f14.StripeTestModeTests.create_session
    event = f14.StripeTestModeTests.event
    deliver = f14.StripeTestModeTests.deliver
    assert_effects = f14.StripeTestModeTests.assert_effects


class StripeAuditTests(StripeFixtures, TestCase):
    def test_local_and_unknown_settings_block_creation_even_with_injected_test_key(self):
        for module in ('dev', 'test', 'unknown'):
            with self.subTest(module=module), override_settings(
                    SETTINGS_MODULE='katyshop303.settings.' + module):
                with self.assertRaises(ValueError):
                    Stripe()
        self.sdk.v1.checkout.sessions.create.assert_not_called()

    @override_settings(SETTINGS_MODULE='katyshop303.settings.prod', STRIPE_ENVIRONMENT='live',
                       STRIPE_LIVE_ENABLED=False)
    def test_live_requires_independent_activation_and_test_database_is_always_blocked(self):
        with patch('applications.order.stripe.get_secret', return_value='sk_live_synthetic'):
            with self.assertRaises(ValueError):
                Stripe()
            with override_settings(STRIPE_LIVE_ENABLED=True):
                with self.assertRaises(ValueError):
                    Stripe()
                self.assertEqual(self.deliver(dict(self.event(), livemode=True)).status_code, 503)
        self.assert_effects(False)

    @override_settings(SETTINGS_MODULE='katyshop303.settings.prod', STRIPE_ENVIRONMENT='live',
                       STRIPE_LIVE_ENABLED=True)
    def test_synthetic_production_gate_checks_effective_database_and_both_event_environments(self):
        # Only settings dictionaries change temporarily; the existing test connection is never reopened.
        with patch.dict(settings.DATABASES['default'], NAME='f14b_synthetic_production'), patch.dict(
                connection.settings_dict, NAME='f14b_synthetic_production'):
            self.assertTrue(stripe_calls_enabled())
            with patch('applications.order.stripe.get_secret', return_value='sk_live_synthetic'):
                Stripe()  # The client factory is mocked by the fixture; no provider operation.
            self.assertEqual(self.deliver(self.event()).status_code, 400)
            live = dict(self.event(), livemode=True, type='payment_intent.created')
            self.assertEqual(self.deliver(live).status_code, 200)
            for name in ('test_other', 'katyshop303_f04', 'katyshop303_f06_sandbox',
                         'katyshop303_f14_stripe_test'):
                with self.subTest(database=name), patch.dict(connection.settings_dict, NAME=name):
                    self.assertFalse(stripe_calls_enabled())
        self.assertFalse(stripe_calls_enabled())
        self.assert_effects(False)

    def test_keys_reject_empty_suffix_whitespace_public_keys_and_support_restricted_test_keys(self):
        for key in ('', 'sk_test_', 'sk_test_synthetic ', 'pk_test_synthetic', 'rk_live_synthetic'):
            with self.subTest(key=key), patch('applications.order.stripe.get_secret', return_value=key):
                with self.assertRaises(ValueError):
                    Stripe()
        with patch('applications.order.stripe.get_secret', return_value='rk_test_synthetic'):
            self.create_session()
        self.assert_effects(False)

    @override_settings(SETTINGS_MODULE='katyshop303.settings.prod', STRIPE_ENVIRONMENT='live',
                       STRIPE_LIVE_ENABLED=False)
    def test_disabled_live_is_hidden_in_form_and_webhook_returns_retryable_status(self):
        with patch('applications.order.forms.get_secret', return_value='sk_live_synthetic'):
            choices = f14.CheckoutForm().fields['payment_method'].choices
            self.assertNotIn('Stripe', [key for key, label in choices])
        self.assertEqual(self.deliver(dict(self.event(), livemode=True)).status_code, 503)
        self.assert_effects(False)

    @override_settings(SETTINGS_MODULE='katyshop303.settings.dev')
    def test_local_settings_cannot_reuse_a_saved_checkout_link(self):
        self.attempt.external_order_id = 'cs_test_f14'
        self.attempt.checkout_url = self.response['url']
        self.attempt.checkout_expires_at = f14.timezone.now() + f14.timedelta(hours=1)
        with self.assertRaises(ValueError):
            _start_payment(None, self.attempt)

    def test_postgres_test_sdk_transport_blocks_before_any_http(self):
        with patch('applications.order.stripe.stripe.StripeClient', InstalledStripeClient), patch(
                'requests.sessions.Session.request', side_effect=AssertionError('External HTTP')) as http:
            with self.assertRaisesRegex(RuntimeError, 'isolated'):
                self.create_session()
            http.assert_not_called()
        self.assert_effects(False)

    def test_empty_or_malformed_webhook_secret_is_unavailable(self):
        for secret in ('', 'whsec_', 'wrong-prefix', ' whsec_synthetic'):
            with self.subTest(secret=secret):
                self.assertEqual(self.deliver(self.event(), signing_secret=secret,
                                             configured_secret=secret).status_code, 503)
        self.assertFalse(PaymentEvent.objects.exists())
        self.assert_effects(False)

    def deliver(self, event, *, signing_secret='whsec_f14_synthetic', configured_secret=None):
        # Keep raw body and the real installed signature verifier, including empty-key cases.
        body = json.dumps(event, separators=(',', ':'))
        signature = stripe.WebhookSignature.generate_signature_header(body, signing_secret)
        with patch('applications.order.views.get_secret', return_value=(
                signing_secret if configured_secret is None else configured_secret)):
            return self.client.post(reverse('order_app:webhook_stripe'), data=body,
                                    content_type='application/json', HTTP_STRIPE_SIGNATURE=signature)

    def test_malformed_coupon_identity_is_not_persisted_or_sent_to_checkout(self):
        for identity in ([], {'id': 'nested'}, 'x' * 129, 'coupon\nunsafe'):
            with self.subTest(identity=identity):
                self.sdk.v1.coupons.create.return_value = {'id': identity}
                with self.assertRaises(ValueError):
                    self.create_session()
                self.attempt.refresh_from_db()
                self.assertFalse(self.attempt.coupon_id)
                self.sdk.v1.checkout.sessions.create.assert_not_called()

    def test_fractional_discount_is_rejected_before_provider(self):
        self.order.discount = Decimal('1.001')
        self.order.total = self.attempt.expected_total = Decimal('8.999')
        with self.assertRaises(ValueError):
            self.create_session()
        self.sdk.v1.coupons.create.assert_not_called()
        self.sdk.v1.checkout.sessions.create.assert_not_called()

    def test_documented_line_item_limit_is_checked_before_coupon_creation(self):
        original = self.order.order_items.get()
        original.amount = 1
        original.unit_price = Decimal('0.10')
        original.subtotal = Decimal('0.10')
        original.pk = None
        type(original).objects.bulk_create([
            type(original)(id_order=self.order, product=self.product, product_name='Synthetic',
                           amount=1, unit_price=Decimal('0.10'), subtotal=Decimal('0.10'))
            for _ in range(100)])
        self.order.total = self.attempt.expected_total = Decimal('19.00')
        with self.assertRaises(ValueError):
            self.create_session()
        self.sdk.v1.coupons.create.assert_not_called()

    def test_session_identity_and_saved_provider_urls_are_strict(self):
        for identity in ('pi_wrong_object', 'cs_'):
            with self.subTest(identity=identity), self.assertRaises(ValueError):
                self.response['id'] = identity
                self.create_session()
        for url in ('https://checkout.stripe.com:444/pay/session',
                    'https://user@checkout.stripe.com/pay/session',
                    'https://@checkout.stripe.com/pay/session',
                    'https://checkout.stripe.com.evil.invalid/pay/session',
                    'https://checkout.stripe.com:bad/pay/session',
                    'http://checkout.stripe.com/pay/session'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                _payment_destination('Stripe', url)

    def test_real_sdk_serializes_checkout_and_coupon_contract_without_network(self):
        responses = [{'id': 'coupon_f14', 'object': 'coupon'},
                     dict(self.response, object='checkout.session')]
        requests = []

        class MemoryHTTP(stripe.HTTPClient):
            name = 'f14b-memory'

            def request(self, method, url, headers, post_data=None, **kwargs):
                requests.append((method, url, dict(headers), parse_qs(post_data)))
                return json.dumps(responses.pop(0)), 200, {}

        def make_client(key, **options):
            options['http_client'] = MemoryHTTP()
            return InstalledStripeClient(key, **options)

        with patch('applications.order.stripe.stripe.StripeClient', side_effect=make_client):
            self.create_session()
        coupon, session = requests
        self.assertEqual((coupon[0], coupon[1]), ('post', 'https://api.stripe.com/v1/coupons'))
        self.assertEqual(session[1], 'https://api.stripe.com/v1/checkout/sessions')
        self.assertEqual(coupon[2]['Stripe-Version'], '2026-09-30.endive')
        self.assertEqual(session[2]['Stripe-Version'], '2026-09-30.endive')
        self.assertEqual(session[2]['Idempotency-Key'], f'katyshop303-session-{self.attempt.pk}')
        self.assertEqual(coupon[2]['Idempotency-Key'], f'katyshop303-coupon-{self.attempt.pk}')
        self.assertEqual(coupon[3]['amount_off'], ['100'])
        self.assertEqual(coupon[3]['currency'], ['usd'])
        self.assertEqual(session[3]['discounts[0][coupon]'], ['coupon_f14'])
        self.assertEqual(session[3]['line_items[0][price_data][unit_amount]'], ['1000'])
        self.assertEqual(session[3]['mode'], ['payment'])
        self.assertEqual(session[3]['payment_method_types[0]'], ['card'])
        self.assertNotIn('ui_mode', session[3])  # Preserve the existing idempotent request parameters.
        self.assertNotIn('expires_at', session[3])  # Stripe's default; stable on idempotent retries.
        self.assertNotIn('allow_promotion_codes', session[3])
        self.assertEqual(session[3]['customer_email'], [self.buyer.email])
        self.assertEqual(session[3]['metadata[attempt_id]'], [str(self.attempt.pk)])
        self.assert_effects(False)

    def test_database_sql_failure_rolls_back_webhook_and_same_event_can_retry(self):
        def database_failure(*args, **kwargs):
            with connection.cursor() as cursor:
                cursor.execute('SELECT 1 / 0')

        with patch('applications.order.payment_service.PointsHistory.objects.create',
                   side_effect=database_failure), self.assertLogs('applications.order.views', 'ERROR') as logs:
            self.assertEqual(self.deliver(self.event()).status_code, 503)
        self.assertNotIn(self.buyer.email, str(logs.output))
        self.assertNotIn('SELECT', str(logs.output))
        self.assertFalse(PaymentEvent.objects.exists())
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.status, 'Pending')
        self.assert_effects(False)
        with patch('applications.order.payment_service.send_order_to_user') as mail, self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.deliver(self.event()).status_code, 200)
            self.assertEqual(self.deliver(self.event()).status_code, 200)
        self.assertEqual(mail.call_count, 1)
        self.assert_effects(True)

    def test_browser_return_before_and_after_webhook_never_fulfills(self):
        self.client.force_login(self.buyer)
        url = reverse('user_app:user_orders')
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assert_effects(False)
        self.assertEqual(self.deliver(self.event()).status_code, 200)
        for _ in range(2):
            self.assertEqual(self.client.get(url).status_code, 200)
        self.assert_effects(True)

    def test_completed_order_keeps_effects_on_late_failure_expiry_and_duplicate(self):
        self.assertEqual(self.deliver(self.event()).status_code, 200)
        self.order.status = 'Shipped'
        self.order.save(update_fields=['status'])
        for event in (self.event(), self.event('evt_expired', 'expired', payment_status='unpaid'),
                      self.event('evt_failed', 'async_payment_failed', payment_status='unpaid')):
            self.assertEqual(self.deliver(event).status_code, 200)
        self.assert_effects(True)
        self.assertEqual(self.order.status, 'Shipped')
        self.assertEqual(PaymentEvent.objects.count(), 3)

    def test_empty_signed_payload_is_a_bad_request_and_body_tampering_is_rejected(self):
        self.assertEqual(self.deliver([]).status_code, 400)
        body = json.dumps(self.event())
        signature = stripe.WebhookSignature.generate_signature_header(body, 'whsec_f14_synthetic')
        with patch('applications.order.views.get_secret', return_value='whsec_f14_synthetic'):
            response = self.client.post(reverse('order_app:webhook_stripe'), data=body + ' ',
                                        content_type='application/json', HTTP_STRIPE_SIGNATURE=signature)
        self.assertEqual(response.status_code, 400)
        self.assert_effects(False)

    def test_thin_payload_wrong_object_environment_and_missing_signature_are_rejected(self):
        self.assertEqual(self.deliver(dict(self.event(), object='v2.core.event')).status_code, 400)
        self.assertEqual(self.deliver(self.event(livemode=True)).status_code, 400)
        with patch('applications.order.views.get_secret', return_value='whsec_f14_synthetic'):
            self.assertEqual(self.client.post(reverse('order_app:webhook_stripe'), data='{}',
                                             content_type='application/json').status_code, 400)
            self.assertEqual(self.client.get(reverse('order_app:webhook_stripe')).status_code, 405)
        self.assertFalse(PaymentEvent.objects.exists())
        self.assert_effects(False)


class SignedWebhookConcurrencyTests(StripeFixtures, TransactionTestCase):
    def test_signed_duplicate_during_concurrent_fulfillment_uses_two_postgres_connections(self):
        barrier = Barrier(2)
        event = self.event()
        body = json.dumps(event)
        signature = stripe.WebhookSignature.generate_signature_header(body, 'whsec_f14_synthetic')

        def deliver(_):
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_backend_pid()')
                    pid = cursor.fetchone()[0]
                barrier.wait(timeout=10)
                response = f14.Client(enforce_csrf_checks=True).post(
                    reverse('order_app:webhook_stripe'), data=body, content_type='application/json',
                    HTTP_STRIPE_SIGNATURE=signature)
                return pid, response.status_code
            finally:
                connection.close()

        with patch('applications.order.views.get_secret', return_value='whsec_f14_synthetic'), patch(
                'applications.order.payment_service.send_order_to_user') as mail:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(deliver, (1, 2)))
        self.assertEqual(len({pid for pid, status in results}), 2)
        self.assertEqual([status for pid, status in results], [200, 200])
        self.assertEqual(PaymentEvent.objects.filter(external_event_id=event['id']).count(), 1)
        self.assertEqual(mail.call_count, 1)
        self.assert_effects(True)
