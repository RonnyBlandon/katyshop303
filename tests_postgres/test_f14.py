"""F-14 synthetic Stripe contracts; exclusively isolated PostgreSQL, no provider."""

import hashlib
import hmac
import json
import time
from datetime import timedelta
from unittest.mock import Mock, patch

import stripe
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from applications.order.models import PaymentAttempt, PaymentEvent, PaymentNotification, PaymentOperation
from applications.order.forms import CheckoutForm
from applications.order.payment_service import renew_attempt
from applications.order.stripe import Stripe
from applications.points.models import PointsHistory, PointsSetting, UserPoint
from applications.product.models import Product
from applications.user.models import Country
from applications.user.forms import UserLoginForm
from django_recaptcha.fields import ReCaptchaField
from tests_postgres.test_f05b import make_user, make_product, prepared


class StripeTestModeTests(TestCase):
    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create(redemption_rate=35, earning_points_rate=1)
        self.buyer = make_user('f14@example.invalid')
        self.product = make_product(stock=3)
        UserPoint.objects.create(id_user=self.buyer, points=100)
        self.order = prepared(self.buyer, self.product, points=35)
        self.attempt = self.order.payment_attempt
        self.sdk = Mock()
        self.response = {
            'id': 'cs_test_f14', 'url': 'https://checkout.stripe.com/c/pay/cs_test_f14',
            'object': 'checkout.session', 'mode': 'payment',
            'client_reference_id': str(self.order.pk),
            'metadata': {'order_id': str(self.order.pk), 'attempt_id': str(self.attempt.pk)},
            'amount_total': 900, 'currency': 'usd', 'livemode': False,
            'expires_at': int(time.time()) + 3600,
        }
        self.sdk.v1.checkout.sessions.create.return_value = self.response
        self.sdk.v1.coupons.create.return_value = {'id': 'coupon_f14'}
        for name, value in (
                ('applications.order.stripe.get_secret', 'sk_test_f14_synthetic'),
                ('applications.order.stripe.stripe.StripeClient', self.sdk)):
            fixture = patch(name, return_value=value)
            fixture.start()
            self.addCleanup(fixture.stop)
        self.client = Client(enforce_csrf_checks=True)

    def create_session(self):
        return Stripe().create_order(self.order, self.attempt,
                                     'http://127.0.0.1:8000/user-orders/',
                                     'http://127.0.0.1:8000/payment-retry/?cancel=1')

    def event(self, event_id='evt_f14', kind='completed', **changes):
        session = {
            'id': 'cs_test_f14', 'mode': 'payment', 'payment_status': 'paid',
            'client_reference_id': str(self.order.pk),
            'metadata': {'order_id': str(self.order.pk), 'attempt_id': str(self.attempt.pk)},
            'amount_total': 900, 'currency': 'usd', 'payment_intent': 'pi_f14',
        }
        session.update(changes)
        return {'id': event_id, 'livemode': False,
                'type': 'checkout.session.' + kind, 'data': {'object': session}}

    def deliver(self, event, *, signing_secret='whsec_f14_synthetic', timestamp=None):
        body = json.dumps(event, separators=(',', ':'))
        timestamp = int(time.time()) if timestamp is None else timestamp
        digest = hmac.new(signing_secret.encode(), f'{timestamp}.{body}'.encode(),
                          hashlib.sha256).hexdigest()
        with patch('applications.order.views.get_secret', return_value='whsec_f14_synthetic'):
            return self.client.post(reverse('order_app:webhook_stripe'), data=body,
                                    content_type='application/json',
                                    HTTP_STRIPE_SIGNATURE=f't={timestamp},v1={digest}')

    def assert_effects(self, paid):
        self.product.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(self.product.amount_stock, 2 if paid else 3)
        self.assertEqual(UserPoint.objects.get(id_user=self.buyer).points, 74 if paid else 100)
        self.assertEqual(PointsHistory.objects.filter(id_order=self.order).count(), 2 if paid else 0)
        self.assertEqual(PaymentNotification.objects.filter(order=self.order).count(), int(paid))

    def test_session_and_coupon_have_stable_distinct_keys_and_snapshot(self):
        first = self.create_session()
        self.assertEqual(first[0], 'cs_test_f14')
        self.create_session()
        self.assertEqual(self.sdk.v1.coupons.create.call_count, 1)
        params, options = self.sdk.v1.checkout.sessions.create.call_args
        self.assertEqual(options['options']['idempotency_key'], f'katyshop303-session-{self.attempt.pk}')
        self.assertEqual(params[0]['metadata'], {'order_id': str(self.order.pk), 'attempt_id': str(self.attempt.pk)})
        self.assertEqual(params[0]['line_items'][0]['price_data']['unit_amount'], 1000)
        self.assertEqual(params[0]['cancel_url'], 'http://127.0.0.1:8000/payment-retry/?cancel=1')
        self.assertNotIn('customer', params[0])
        self.assert_effects(False)

    def test_session_rejects_live_and_missing_livemode(self):
        for value in (True, None, 0, 'false'):
            with self.subTest(value=value):
                self.response['livemode'] = value
                with self.assertRaisesRegex(ValueError, 'environment'):
                    self.create_session()

    @override_settings(SETTINGS_MODULE='katyshop303.settings.prod', STRIPE_ENVIRONMENT='live')
    def test_live_selection_cannot_use_test_key(self):
        with self.assertRaisesRegex(ValueError, 'does not match'):
            Stripe()

    def test_signed_unknown_event_is_acknowledged_without_effects(self):
        event = self.event()
        event['type'] = 'payment_intent.created'
        self.assertEqual(self.deliver(event).status_code, 200)
        self.assertFalse(PaymentEvent.objects.exists())
        self.assert_effects(False)

    def test_missing_capture_identity_is_rejected(self):
        self.assertEqual(self.deliver(self.event(payment_intent=None)).status_code, 400)
        self.assert_effects(False)

    def test_invalid_async_success_records_idempotent_review_evidence(self):
        event = self.event(kind='async_payment_succeeded', payment_status='unpaid')
        for _ in range(2):
            self.assertEqual(self.deliver(event).status_code, 200)
        self.assertEqual(PaymentEvent.objects.filter(external_event_id='evt_f14', result='review').count(), 1)
        self.assert_effects(False)

    def test_session_rejects_wrong_amount_currency_and_expiration(self):
        for field, value in (('amount_total', 1000), ('currency', 'eur'),
                             ('expires_at', int(time.time()) - 1)):
            with self.subTest(field=field):
                original = self.response[field]
                self.response[field] = value
                with self.assertRaises(ValueError):
                    self.create_session()
                self.response[field] = original

    def test_attempt_snapshot_mismatch_fails_before_provider(self):
        self.attempt.currency = 'EUR'
        with self.assertRaisesRegex(ValueError, 'snapshot'):
            self.create_session()
        self.sdk.v1.checkout.sessions.create.assert_not_called()
        self.sdk.v1.coupons.create.assert_not_called()

    def test_network_uncertainty_records_safe_operation_and_reuses_idempotency(self):
        self.sdk.v1.checkout.sessions.create.side_effect = stripe.APIConnectionError('sensitive-token-body')
        with self.assertRaises(stripe.APIConnectionError):
            self.create_session()
        operation = PaymentOperation.objects.filter(attempt=self.attempt, action='stripe_create_uncertain').get()
        self.assertIn(f'katyshop303-session-{self.attempt.pk}', operation.note)
        self.assertNotIn('sensitive-token-body', operation.note)
        self.sdk.v1.checkout.sessions.create.side_effect = None
        self.create_session()
        keys = [call.kwargs['options']['idempotency_key'] for call in self.sdk.v1.checkout.sessions.create.call_args_list]
        self.assertEqual(len(set(keys)), 1)
        self.assert_effects(False)

    def test_old_unresolved_attempt_requires_reconciliation_before_provider(self):
        PaymentAttempt.objects.filter(pk=self.attempt.pk).update(created_at=timezone.now() - timedelta(hours=25))
        self.attempt.refresh_from_db()
        with self.assertRaisesRegex(ValueError, 'reconciliation'):
            self.create_session()
        self.sdk.v1.checkout.sessions.create.assert_not_called()

    def test_invalid_response_preserves_session_identity_in_operations(self):
        self.response['amount_total'] = 1
        with self.assertRaises(ValueError):
            self.create_session()
        self.assertTrue(PaymentOperation.objects.filter(attempt=self.attempt,
                        action='stripe_session_received', note__contains='cs_test_f14').exists())
        self.assert_effects(False)

    def test_signed_duplicate_and_second_paid_event_fulfill_only_once(self):
        with patch('applications.order.payment_service.send_order_to_user') as mail, self.captureOnCommitCallbacks(execute=True):
            for event in (self.event(), self.event(), self.event('evt_second')):
                self.assertEqual(self.deliver(event).status_code, 200)
        self.assertEqual(mail.call_count, 1)
        self.assertEqual(PaymentEvent.objects.filter(attempt=self.attempt).count(), 2)
        self.assert_effects(True)
        self.assertEqual(PaymentNotification.objects.get(order=self.order).status, 'Sent')

    def test_wrong_secret_stale_signature_and_live_envelope_are_rejected(self):
        self.assertEqual(self.deliver(self.event(), signing_secret='whsec_other').status_code, 400)
        self.assertEqual(self.deliver(self.event(), timestamp=int(time.time()) - 600).status_code, 400)
        for value in (True, None, 0, 'false'):
            event = self.event()
            event['livemode'] = value
            self.assertEqual(self.deliver(event).status_code, 400)
        self.assertFalse(PaymentEvent.objects.exists())
        self.assert_effects(False)

    def test_bad_order_attempt_and_session_are_rejected(self):
        self.attempt.external_order_id = 'cs_test_f14'
        self.attempt.save(update_fields=['external_order_id'])
        for changes in ({'id': 'cs_other'}, {'client_reference_id': '999999'},
                        {'metadata': {'order_id': str(self.order.pk), 'attempt_id': 'invalid'}},
                        {'mode': 'subscription'}):
            with self.subTest(changes=changes):
                self.assertEqual(self.deliver(self.event(**changes)).status_code, 400)
        self.assert_effects(False)

    def test_wrong_amount_and_currency_require_review_without_fulfillment(self):
        self.assertEqual(self.deliver(self.event(currency='eur')).status_code, 200)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'Review')
        event = PaymentEvent.objects.get(external_event_id='evt_f14')
        self.assertEqual((event.transaction_id, event.amount, event.currency), ('pi_f14', '9', 'eur'))
        self.assertTrue(event.review_reason)
        self.assert_effects(False)

    def test_malformed_signed_payload_rejected_without_server_error(self):
        for data in ([], {'object': []}, {'object': {'metadata': []}}):
            event = self.event()
            event['data'] = data
            self.assertEqual(self.deliver(event).status_code, 400)
        self.assert_effects(False)

    def test_lost_creation_response_is_recovered_by_signed_webhook(self):
        self.sdk.v1.checkout.sessions.create.side_effect = stripe.APIConnectionError('synthetic loss')
        with self.assertRaises(stripe.APIConnectionError):
            self.create_session()
        self.attempt.refresh_from_db()
        self.assertIsNone(self.attempt.external_order_id)
        self.assertEqual(self.deliver(self.event()).status_code, 200)
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.external_order_id, 'cs_test_f14')
        self.assertEqual(self.attempt.transaction_id, 'pi_f14')
        self.assert_effects(True)

    def test_pending_async_paid_and_late_expiration_or_failure(self):
        self.assertEqual(self.deliver(self.event(payment_status='unpaid')).status_code, 200)
        self.assert_effects(False)
        self.assertEqual(self.deliver(self.event('evt_async', 'async_payment_succeeded')).status_code, 200)
        for kind in ('expired', 'async_payment_failed'):
            self.assertEqual(self.deliver(self.event('evt_' + kind, kind, payment_status='unpaid')).status_code, 200)
        self.assert_effects(True)
        self.assertEqual(self.order.status, 'On hold')

    def test_expired_or_failed_before_paid_is_recorded_without_effects(self):
        for kind, status in (('expired', 'Expired'), ('async_payment_failed', 'Failed')):
            self.assertEqual(self.deliver(self.event('evt_' + kind, kind, payment_status='unpaid')).status_code, 200)
            self.attempt.refresh_from_db()
            self.assertEqual(self.attempt.status, status)
            self.assert_effects(False)

    def test_late_paid_old_attempt_then_new_capture_requires_review(self):
        self.attempt.external_order_id = 'cs_test_f14'
        self.attempt.save(update_fields=['external_order_id'])
        new = renew_attempt(self.attempt.pk, restart=True)
        self.assertEqual(self.deliver(self.event()).status_code, 200)
        self.attempt = new
        self.assertEqual(self.deliver(self.event('evt_additional', id='cs_test_new', payment_intent='pi_new')).status_code, 200)
        new.refresh_from_db()
        self.assertEqual(new.status, 'Review')
        self.assertEqual(new.transaction_id, 'pi_new')
        self.assert_effects(True)

    def test_cancel_return_get_does_not_change_payment(self):
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.get(reverse('order_app:retry_payment', args=[self.attempt.pk]) + '?cancel=1').status_code, 200)
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.status, 'Pending')
        self.assert_effects(False)

    @override_settings(SETTINGS_MODULE='katyshop303.settings.postgres_sandbox')
    def test_sandbox_webhook_remains_disabled_without_call_authorization(self):
        with patch.dict('os.environ', {'KATYSHOP303_SANDBOX_PROVIDER_CALLS': ''}):
            self.assertEqual(self.deliver(self.event()).status_code, 503)
        self.assert_effects(False)

    @override_settings(SETTINGS_MODULE='katyshop303.settings.postgres_stripe_test', PAYPAL_ENVIRONMENT='')
    def test_dedicated_stripe_mode_requires_its_own_call_flag(self):
        with patch.dict('os.environ', {'KATYSHOP303_STRIPE_TEST_PROVIDER_CALLS': '',
                                      'KATYSHOP303_SANDBOX_PROVIDER_CALLS': '1'}):
            with self.assertRaisesRegex(ValueError, 'explicit local enable flag'):
                Stripe()
            self.assertEqual(self.deliver(self.event()).status_code, 503)
            self.assertEqual(list(CheckoutForm().fields['payment_method'].choices), [])
        with patch.dict('os.environ', {'KATYSHOP303_STRIPE_TEST_PROVIDER_CALLS': '1'}), patch(
                'applications.order.forms.get_secret', return_value='sk_test_fixture'):
            self.assertEqual([key for key, label in CheckoutForm().fields['payment_method'].choices], ['Stripe'])
            self.create_session()
        self.assert_effects(False)

    @override_settings(SETTINGS_MODULE='katyshop303.settings.postgres_stripe_test',
                       SANDBOX_LOCAL_CAPTCHA=True, ALLOWED_HOSTS=['127.0.0.1'])
    def test_dedicated_stripe_login_bypass_is_explicit_and_loopback_only(self):
        request = RequestFactory().get('/user-login/', HTTP_HOST='127.0.0.1:8000')
        self.assertEqual(UserLoginForm(request=request).fields['captcha'].initial, 'f06b-local-only')
        request.META['REMOTE_ADDR'] = '192.0.2.1'
        self.assertIsInstance(UserLoginForm(request=request).fields['captcha'], ReCaptchaField)
        request.META['REMOTE_ADDR'] = '127.0.0.1'
        with override_settings(SANDBOX_LOCAL_CAPTCHA=False):
            self.assertIsInstance(UserLoginForm(request=request).fields['captcha'], ReCaptchaField)
