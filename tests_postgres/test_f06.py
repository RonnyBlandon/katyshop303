"""F-06 local PostgreSQL and SDK checks; never contacts payment providers."""

import hashlib
import hmac
import json
import time
from decimal import Decimal
from unittest.mock import Mock, patch

import requests
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from applications.order.models import Order, PaymentAttempt, PaymentEvent
from applications.order.payment_service import process_verified_payment
from applications.order.paypal import Paypal, parse_capture
from applications.order.stripe import Stripe
from applications.points.models import PointsSetting, UserPoint
from applications.product.models import Product
from applications.user.models import Country, User
from applications.user.forms import UserLoginForm
from django_recaptcha.fields import ReCaptchaField
from tests_postgres.test_f05b import make_product, make_user, pay, prepared


class LocalLoginCaptchaTests(SimpleTestCase):
    def setUp(self):
        self.request = RequestFactory().get('/user-login/', HTTP_HOST='127.0.0.1:8000')

    @override_settings(SETTINGS_MODULE='katyshop303.settings.postgres_sandbox',
                       SANDBOX_LOCAL_CAPTCHA=True, ALLOWED_HOSTS=['127.0.0.1'])
    def test_local_sandbox_uses_synthetic_login_field(self):
        self.assertEqual(UserLoginForm(request=self.request).fields['captcha'].initial,
                         'f06b-local-only')

    @override_settings(SETTINGS_MODULE='katyshop303.settings.prod',
                       SANDBOX_LOCAL_CAPTCHA=True, ALLOWED_HOSTS=['127.0.0.1'])
    def test_production_cannot_enable_local_login_field(self):
        self.assertIsInstance(UserLoginForm(request=self.request).fields['captcha'],
                              ReCaptchaField)

    @override_settings(SETTINGS_MODULE='katyshop303.settings.postgres_sandbox',
                       SANDBOX_LOCAL_CAPTCHA=True, ALLOWED_HOSTS=['127.0.0.1'])
    def test_remote_request_keeps_recaptcha(self):
        self.request.META['REMOTE_ADDR'] = '192.0.2.1'
        self.assertIsInstance(UserLoginForm(request=self.request).fields['captcha'],
                              ReCaptchaField)


class LateOutcomeTests(TestCase):
    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create()
        self.buyer = make_user('f06-late@example.invalid')
        self.product = make_product(stock=3)
        self.order = prepared(self.buyer, self.product)
        self.attempt = self.order.payment_attempt
        self.assertEqual(pay(self.attempt, 'evt-f06-original'), 'paid')
        self.attempt.refresh_from_db()

    def test_nonpaid_results_with_different_transaction_are_not_second_captures(self):
        original = self.attempt.transaction_id
        for outcome in ('failed', 'cancelled', 'expired', 'pending'):
            values = dict(provider='Stripe', external_order_id=self.attempt.external_order_id,
                          transaction_id='pi-other-' + outcome,
                          amount=Decimal('12.00'), currency='EUR',
                          external_event_id='evt-f06-' + outcome, outcome=outcome)
            with self.subTest(outcome=outcome):
                self.assertEqual(process_verified_payment(self.attempt.pk, **values), 'duplicate')
                self.assertEqual(process_verified_payment(self.attempt.pk, **values), 'duplicate')
                event = PaymentEvent.objects.get(external_event_id=values['external_event_id'])
                self.assertEqual(event.result, outcome)
                self.assertEqual(event.transaction_id, values['transaction_id'])
                self.assertEqual(event.amount, '12.00')
                self.assertEqual(event.currency, 'EUR')
                self.assertTrue(event.review_reason)
        self.attempt.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(self.attempt.transaction_id, original)
        self.assertEqual(self.attempt.status, 'Paid')
        self.assertEqual(self.order.status, 'On hold')
        self.assertEqual(Product.objects.get(pk=self.product.pk).amount_stock, 2)
        self.assertFalse(PaymentEvent.objects.filter(attempt=self.attempt, result='review').exists())
        self.assertEqual(PaymentEvent.objects.filter(attempt=self.attempt).count(), 5)

    def test_paypal_nonpaid_without_event_id_is_recorded_once(self):
        # This is a service-level late response from an already paid attempt.
        self.attempt.provider = 'Paypal'
        self.attempt.save(update_fields=['provider'])
        self.order.payment_method = 'Paypal'
        self.order.save(update_fields=['payment_method'])
        values = dict(provider='Paypal', external_order_id=self.attempt.external_order_id,
                      transaction_id='CAPTURE-NOT-COMPLETED', amount=None,
                      currency='USD', outcome='pending')
        self.assertEqual(process_verified_payment(self.attempt.pk, **values), 'duplicate')
        self.assertEqual(process_verified_payment(self.attempt.pk, **values), 'duplicate')
        self.assertEqual(PaymentEvent.objects.filter(attempt=self.attempt,
                                                     transaction_id='CAPTURE-NOT-COMPLETED').count(), 1)


class EventAdminTests(TestCase):
    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create()
        self.buyer = make_user('f06-admin-buyer@example.invalid')
        self.order = prepared(self.buyer, make_product())
        self.attempt = self.order.payment_attempt
        pay(self.attempt, 'evt-f06-paid')
        self.attempt.refresh_from_db()
        process_verified_payment(
            self.attempt.pk, provider='Stripe',
            external_order_id=self.attempt.external_order_id,
            transaction_id='pi-second-f06', amount=Decimal('11.00'),
            currency='EUR', external_event_id='evt-f06-review')
        self.event = PaymentEvent.objects.get(external_event_id='evt-f06-review')

    def test_review_event_can_be_found_but_not_edited(self):
        url = reverse('admin:order_paymentevent_changelist') + '?result__exact=review'
        self.client.force_login(self.buyer)
        self.assertNotEqual(self.client.get(url).status_code, 200)
        operator = User.objects.create_superuser(
            'Operator', 'Synthetic', 'f06-operator@example.invalid', 'Password123',
            validation_code='ABC123')
        self.client.force_login(operator)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'evt-f06-review')
        self.assertContains(response, 'pi-second-f06')
        detail = reverse('admin:order_paymentevent_change', args=[self.event.pk])
        self.assertEqual(self.client.get(detail).status_code, 200)
        self.assertEqual(self.client.post(detail, {'result': 'paid'}).status_code, 403)
        self.assertEqual(PaymentEvent.objects.get(pk=self.event.pk).result, 'review')


class LocalProviderSdkTests(TestCase):
    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create()
        self.buyer = make_user('f06-sdk@example.invalid')
        self.product = make_product(stock=3)
        self.order = prepared(self.buyer, self.product)
        self.attempt = self.order.payment_attempt

    @override_settings(SETTINGS_MODULE='katyshop303.settings.postgres_sandbox')
    def test_sandbox_clients_fail_closed_without_explicit_call_flag(self):
        with patch.dict('os.environ', {
                'KATYSHOP303_SANDBOX_PROVIDER_CALLS': '',
                'KATYSHOP303_PAYPAL_SANDBOX_MERCHANT_ID': 'merchant-synthetic'}), \
             patch('applications.order.paypal.requests.post') as paypal_post, \
             patch('applications.order.stripe.stripe.StripeClient') as stripe_client:
            with self.assertRaisesRegex(ValueError, 'explicit local enable flag'):
                Paypal()
            with self.assertRaisesRegex(ValueError, 'explicit local enable flag'):
                Stripe()
            paypal_post.assert_not_called()
            stripe_client.assert_not_called()

    def test_real_stripe_sdk_signature_accepts_valid_and_rejects_invalid(self):
        event = {'id': 'evt-f06-hmac', 'livemode': False,
                 'type': 'checkout.session.completed',
                 'data': {'object': {
                     'id': 'cs_test_f06_synthetic', 'mode': 'payment',
                     'payment_status': 'paid',
                     'client_reference_id': str(self.order.pk),
                     'metadata': {'order_id': str(self.order.pk),
                                  'attempt_id': str(self.attempt.pk)},
                     'amount_total': 1000, 'currency': 'usd',
                     'payment_intent': 'pi_f06_synthetic'}}}
        body = json.dumps(event, separators=(',', ':'))
        secret = 'whsec_f06_synthetic_only'
        timestamp = int(time.time())
        digest = hmac.new(secret.encode(), f'{timestamp}.{body}'.encode(),
                          hashlib.sha256).hexdigest()
        signature = f't={timestamp},v1={digest}'
        live_body = json.dumps({**event, 'id': 'evt-f06-live', 'livemode': True},
                               separators=(',', ':'))
        live_digest = hmac.new(secret.encode(), f'{timestamp}.{live_body}'.encode(),
                               hashlib.sha256).hexdigest()
        missing_body = json.dumps({key: value for key, value in event.items()
                                   if key != 'livemode'}, separators=(',', ':'))
        missing_digest = hmac.new(secret.encode(), f'{timestamp}.{missing_body}'.encode(),
                                  hashlib.sha256).hexdigest()
        url = reverse('order_app:webhook_stripe')
        with patch('applications.order.views.get_secret', return_value=secret), \
             patch('applications.order.payment_service.send_order_to_user'):
            invalid = self.client.post(url, data=body, content_type='application/json',
                                       HTTP_STRIPE_SIGNATURE='t=1,v1=invalid')
            live = self.client.post(url, data=live_body, content_type='application/json',
                                    HTTP_STRIPE_SIGNATURE=f't={timestamp},v1={live_digest}')
            missing = self.client.post(url, data=missing_body,
                                       content_type='application/json',
                                       HTTP_STRIPE_SIGNATURE=f't={timestamp},v1={missing_digest}')
            valid = self.client.post(url, data=body, content_type='application/json',
                                     HTTP_STRIPE_SIGNATURE=signature)
            duplicate = self.client.post(url, data=body, content_type='application/json',
                                         HTTP_STRIPE_SIGNATURE=signature)
        self.assertEqual((invalid.status_code, live.status_code, missing.status_code,
                          valid.status_code, duplicate.status_code), (400, 400, 400, 200, 200))
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, 'On hold')
        self.assertEqual(Product.objects.get(pk=self.product.pk).amount_stock, 2)
        self.assertEqual(PaymentEvent.objects.filter(external_event_id='evt-f06-hmac').count(), 1)

    def test_paypal_timeout_retry_keeps_invoice_and_request_identity(self):
        self.attempt.provider = 'Paypal'
        self.attempt.save(update_fields=['provider'])
        self.order.payment_method = 'Paypal'
        self.order.save(update_fields=['payment_method'])
        response = Mock(status_code=201)
        response.json.return_value = {
            'id': 'PAYPAL-F06-SYNTHETIC', 'status': 'CREATED',
            'purchase_units': [{'amount': {'currency_code': 'USD', 'value': '10.00'},
                                'payee': {'merchant_id': 'merchant-synthetic'}}],
            'links': [{'rel': 'approve', 'href':
                       'https://www.sandbox.paypal.com/checkoutnow?token=synthetic'}]}
        with patch.dict('os.environ', {'KATYSHOP303_PAYPAL_SANDBOX_MERCHANT_ID': 'merchant-synthetic'}), \
             patch.object(Paypal, '_token', return_value='synthetic'), \
             patch('applications.order.paypal.requests.post',
                   side_effect=[requests.Timeout('synthetic timeout'), response]) as post:
            provider = Paypal()
            with self.assertRaises(requests.Timeout):
                provider.create_order(self.order, self.attempt, 'https://example.invalid/return',
                                      'https://example.invalid/cancel')
            self.attempt.refresh_from_db()
            persisted = self.attempt.paypal_invoice_id
            provider.create_order(self.order, self.attempt, 'https://example.invalid/return',
                                  'https://example.invalid/cancel')
        first, second = post.call_args_list
        self.assertEqual(first.kwargs['headers']['PayPal-Request-Id'],
                         second.kwargs['headers']['PayPal-Request-Id'])
        self.assertEqual(first.kwargs['json']['purchase_units'][0]['invoice_id'], persisted)
        self.assertEqual(second.kwargs['json']['purchase_units'][0]['invoice_id'], persisted)

    def test_paypal_already_captured_reads_order_without_second_capture(self):
        self.attempt.provider = 'Paypal'
        self.attempt.external_order_id = 'PAYPAL-F06-ORDER'
        self.attempt.merchant_id = 'merchant-synthetic'
        self.attempt.save(update_fields=['provider', 'external_order_id', 'merchant_id'])
        self.order.payment_method = 'Paypal'
        self.order.save(update_fields=['payment_method'])
        conflict = Mock(status_code=422)
        conflict.json.return_value = {'details': [{'issue': 'ORDER_ALREADY_CAPTURED'}]}
        state = Mock(status_code=200)
        state.json.return_value = {'id': 'PAYPAL-F06-ORDER', 'status': 'COMPLETED',
                                   'purchase_units': [{
                                       'reference_id': str(self.order.pk),
                                       'custom_id': str(self.attempt.pk),
                                       'invoice_id': f'K303-{self.order.pk}',
                                       'payee': {'merchant_id': 'merchant-synthetic'},
                                       'payments': {'captures': [{
                                           'id': 'CAPTURE-F06', 'status': 'COMPLETED',
                                           'amount': {'currency_code': 'USD', 'value': '10.00'}}]}}]}
        with patch.dict('os.environ', {'KATYSHOP303_PAYPAL_SANDBOX_MERCHANT_ID': 'merchant-synthetic'}), \
             patch.object(Paypal, '_token', return_value='synthetic'), \
             patch('applications.order.paypal.requests.post', return_value=conflict) as post, \
             patch('applications.order.paypal.requests.get', return_value=state) as get:
            result = Paypal().capture_order(self.attempt)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(get.call_count, 1)
        self.assertEqual(parse_capture(result, self.attempt)['transaction_id'], 'CAPTURE-F06')
