"""F-06 local PostgreSQL and SDK checks; never contacts payment providers."""

import hashlib
import hmac
import json
import time
from decimal import Decimal
from unittest.mock import Mock, patch

import requests
import psycopg
from django.db import connection
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from applications.order.models import Order, PaymentAttempt, PaymentEvent
from applications.order.payment_service import process_verified_payment
from applications.order.paypal import Paypal, parse_capture
from applications.order.stripe import Stripe
from applications.points.models import PointsHistory, PointsSetting, UserPoint
from applications.product.models import Product
from applications.user.models import Country, User
from applications.user.forms import UserLoginForm
from django_recaptcha.fields import ReCaptchaField
from tests_postgres.test_f05b import (make_product, make_user, pay, prepared,
                                      synthetic_paypal_secrets)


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
                'KATYSHOP303_SANDBOX_PROVIDER_CALLS': ''}), \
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
        with synthetic_paypal_secrets(), \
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
        with synthetic_paypal_secrets(), \
             patch.object(Paypal, '_token', return_value='synthetic'), \
             patch('applications.order.paypal.requests.post', return_value=conflict) as post, \
             patch('applications.order.paypal.requests.get', return_value=state) as get:
            result = Paypal().capture_order(self.attempt)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(get.call_count, 1)
        self.assertEqual(parse_capture(result, self.attempt)['transaction_id'], 'CAPTURE-F06')


class PaypalReturnTests(TestCase):
    """The browser returns by GET; only a CSRF-protected POST can capture."""

    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create(redemption_rate=35, earning_points_rate=1)
        self.buyer = make_user('paypal-return@example.invalid')
        self.product = make_product(stock=3)
        self.order = prepared(self.buyer, self.product, provider='Paypal')
        self.attempt = self.order.payment_attempt
        self.attempt.external_order_id = 'PAYPAL-RETURN-SYNTHETIC'
        self.attempt.merchant_id = 'merchant-synthetic'
        self.attempt.save(update_fields=['external_order_id', 'merchant_id'])
        self.url = reverse('order_app:capture_paypal_payment', args=[self.attempt.pk])
        self.result_url = reverse('order_app:paypal_payment_result', args=[self.attempt.pk])
        self.client.force_login(self.buyer)
        provider_patch = patch('applications.order.views.Paypal')
        self.provider = provider_patch.start().return_value
        self.addCleanup(provider_patch.stop)
        self.provider.resume_order.return_value = ('APPROVED', None)
        self.provider.capture_order.return_value = self.captured_response()

    def captured_response(self):
        return {'id': self.attempt.external_order_id, 'status': 'COMPLETED',
                'purchase_units': [{
                    'reference_id': str(self.order.pk),
                    'custom_id': str(self.attempt.pk),
                    'invoice_id': f'K303-{self.order.pk}',
                    'payee': {'merchant_id': 'merchant-synthetic'},
                    'payments': {'captures': [{
                        'id': 'CAPTURE-RETURN-SYNTHETIC', 'status': 'COMPLETED',
                        'amount': {'currency_code': 'USD', 'value': '10.00'}}]}}]}

    def post_return(self):
        return self.client.post(self.url, {'token': self.attempt.external_order_id})

    def test_return_auto_submits_once_without_a_manual_button_or_get_capture(self):
        response = self.client.get(self.url + '?token=' + self.attempt.external_order_id)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'js/payment-wait.js')
        self.assertContains(response, 'data-status-url=')
        self.assertNotContains(response, 'form.requestSubmit()')
        self.assertContains(response, 'csrfmiddlewaretoken')
        self.assertNotContains(response, 'Capture approved payment')
        self.provider.resume_order.assert_not_called()
        self.provider.capture_order.assert_not_called()

    def test_processing_page_has_order_context_and_safe_fallback_in_both_languages(self):
        details_url = reverse('user_app:order_details', args=[self.order.pk])
        for language, title, fallback in (
                ('es', 'Estamos confirmando tu pago', 'consulta el estado de tu pedido'),
                ('en', 'We are confirming your payment', 'check your order status')):
            with self.subTest(language=language):
                response = self.client.get(
                    self.url + '?token=' + self.attempt.external_order_id,
                    HTTP_ACCEPT_LANGUAGE=language)
                self.assertContains(response, title)
                self.assertContains(response, fallback)
                self.assertContains(response, details_url)
                self.assertContains(response, '10.00')
                self.assertContains(response, 'USD')
                self.assertContains(response, 'css/paypal-flow.css')
                self.assertNotContains(response, 'Capture approved payment')
        self.provider.resume_order.assert_not_called()
        self.provider.capture_order.assert_not_called()

    def test_result_states_keep_financial_claims_distinct_in_both_languages(self):
        details_url = reverse('user_app:order_details', args=[self.order.pk])
        for language, pending, review in (
                ('es', 'Pago pendiente de verificación', 'Pedido en revisión'),
                ('en', 'Payment verification in progress', 'Order needs review')):
            with self.subTest(language=language):
                response = self.client.get(self.result_url, HTTP_ACCEPT_LANGUAGE=language)
                self.assertContains(response, pending)
                self.assertContains(response, details_url)
                self.assertNotContains(response, 'Continue shopping')
                self.assertNotContains(response, 'Seguir comprando')
                self.assertNotContains(response, 'Total paid')
                self.assertNotContains(response, 'Total pagado')
                self.attempt.status = 'Review'
                self.attempt.save(update_fields=['status'])
                response = self.client.get(self.result_url, HTTP_ACCEPT_LANGUAGE=language)
                self.assertContains(response, review)
                self.assertContains(response, 'role="alert"')
                self.assertNotContains(response, 'Purchase confirmed')
                self.assertNotContains(response, 'Compra confirmada')
                self.attempt.status = 'Pending'
                self.attempt.save(update_fields=['status'])

    def test_confirmed_result_shows_server_amount_and_safe_navigation(self):
        self.post_return()
        for language, title, paid_label, detail_label in (
                ('es', '¡Compra confirmada!', 'Total pagado',
                 'Ver detalles de mi pedido'),
                ('en', 'Purchase confirmed', 'Total paid',
                 'View my order details')):
            with self.subTest(language=language):
                response = self.client.get(self.result_url, HTTP_ACCEPT_LANGUAGE=language)
                self.assertContains(response, title)
                self.assertContains(response, paid_label)
                self.assertContains(response, detail_label)
                self.assertContains(response, f'#{self.order.pk}')
                self.assertContains(response, '10.00')
                self.assertContains(response, 'USD')
                self.assertContains(response, reverse('user_app:order_details',
                                                      args=[self.order.pk]))
                self.assertContains(response, reverse('product_app:store'))
                self.assertNotContains(response, self.attempt.external_order_id)
                self.assertNotContains(response, 'CAPTURE-RETURN-SYNTHETIC')
        self.provider.capture_order.assert_called_once()

    def test_invalid_and_missing_tokens_never_contact_paypal(self):
        for url in (self.url, self.url + '?token=WRONG'):
            self.assertEqual(self.client.get(url).status_code, 400)
        for token in ('', 'WRONG'):
            self.assertEqual(self.client.post(self.url, {'token': token}).status_code, 400)
        self.provider.resume_order.assert_not_called()
        self.provider.capture_order.assert_not_called()

    def test_another_buyer_cannot_process_or_view_the_order(self):
        other = make_user('other-paypal-buyer@example.invalid')
        self.client.force_login(other)
        self.assertEqual(self.client.get(
            self.url + '?token=' + self.attempt.external_order_id).status_code, 404)
        self.assertEqual(self.post_return().status_code, 404)
        self.assertEqual(self.client.get(self.result_url).status_code, 404)
        self.provider.resume_order.assert_not_called()
        self.provider.capture_order.assert_not_called()

    def test_csrf_is_required_for_the_internal_post(self):
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.buyer)
        protected.get(self.url + '?token=' + self.attempt.external_order_id)
        self.assertEqual(protected.post(self.url, {
            'token': self.attempt.external_order_id}).status_code, 403)
        self.provider.resume_order.return_value = ('PAYER_ACTION_REQUIRED', 'synthetic-link')
        csrf = protected.cookies['csrftoken'].value
        self.assertEqual(protected.post(self.url, {
            'token': self.attempt.external_order_id}, HTTP_X_CSRFTOKEN=csrf).status_code, 302)
        self.provider.capture_order.assert_not_called()

    def test_not_approved_stays_pending_without_capture(self):
        self.provider.resume_order.return_value = ('PAYER_ACTION_REQUIRED', 'synthetic-link')
        response = self.post_return()
        self.assertRedirects(response, self.result_url)
        result = self.client.get(self.result_url)
        self.assertEqual(result.context['state'], 'pending')
        self.assertContains(result, 'Payment verification in progress')
        self.provider.capture_order.assert_not_called()
        self.assertEqual(PaymentAttempt.objects.get(pk=self.attempt.pk).status, 'Pending')

    def test_approved_capture_confirms_order_and_commercial_effects_once(self):
        self.assertRedirects(self.post_return(), self.result_url)
        result = self.client.get(self.result_url)
        self.assertEqual(result.context['state'], 'confirmed')
        self.assertContains(result, 'Purchase confirmed')
        self.assertContains(self.client.get(self.result_url, HTTP_ACCEPT_LANGUAGE='es'),
                            'Compra confirmada')
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, 'On hold')
        self.assertEqual(PaymentAttempt.objects.get(pk=self.attempt.pk).transaction_id,
                         'CAPTURE-RETURN-SYNTHETIC')
        self.assertEqual(Product.objects.get(pk=self.product.pk).amount_stock, 2)
        self.assertEqual(UserPoint.objects.get(id_user=self.buyer).points,
                         self.order.points_to_earn)
        self.assertEqual(PointsHistory.objects.filter(id_order=self.order).count(), 1)
        self.assertEqual(PaymentEvent.objects.filter(attempt=self.attempt,
                         result='paid').count(), 1)
        self.provider.capture_order.assert_called_once()

    def test_repeated_return_and_duplicate_post_do_not_recapture(self):
        self.post_return()
        self.assertRedirects(self.client.get(
            self.url + '?token=' + self.attempt.external_order_id), self.result_url)
        self.assertRedirects(self.post_return(), self.result_url)
        self.provider.resume_order.assert_called_once()
        self.provider.capture_order.assert_called_once()
        self.assertEqual(Product.objects.get(pk=self.product.pk).amount_stock, 2)
        self.assertEqual(PointsHistory.objects.filter(id_order=self.order).count(), 1)
        self.assertEqual(PaymentEvent.objects.filter(attempt=self.attempt).count(), 1)

    def test_concurrent_processing_lock_prevents_a_second_provider_request(self):
        config = connection.settings_dict
        with psycopg.connect(host=config['HOST'], port=config['PORT'],
                             dbname=config['NAME'], user=config['USER'],
                             password=config['PASSWORD'], autocommit=True) as blocker:
            blocker.execute('SELECT pg_advisory_lock(hashtextextended(%s, 0))',
                            (str(self.attempt.pk),))
            self.assertRedirects(self.post_return(), self.result_url)
        self.provider.resume_order.assert_not_called()
        self.provider.capture_order.assert_not_called()
        self.assertEqual(PaymentAttempt.objects.get(pk=self.attempt.pk).status, 'Pending')

    def test_already_captured_provider_order_is_processed_without_new_capture(self):
        self.provider.resume_order.return_value = ('COMPLETED', self.captured_response())
        self.assertRedirects(self.post_return(), self.result_url)
        self.assertEqual(self.client.get(self.result_url).context['state'], 'confirmed')
        self.provider.capture_order.assert_not_called()

    def test_retry_of_completed_provider_order_leads_to_specific_confirmation(self):
        self.provider.resume_order.return_value = ('COMPLETED', self.captured_response())
        retry = reverse('order_app:retry_payment', args=[self.attempt.pk])
        self.assertRedirects(self.client.post(retry), self.result_url)
        self.assertEqual(self.client.get(self.result_url).context['state'], 'confirmed')
        self.provider.capture_order.assert_not_called()

    def test_pending_capture_keeps_its_id_until_completion(self):
        pending = self.captured_response()
        pending['purchase_units'][0]['payments']['captures'][0]['status'] = 'PENDING'
        self.provider.capture_order.return_value = pending
        self.assertRedirects(self.post_return(), self.result_url)
        attempt = PaymentAttempt.objects.get(pk=self.attempt.pk)
        self.assertEqual(attempt.status, 'Pending')
        self.assertEqual(attempt.transaction_id, 'CAPTURE-RETURN-SYNTHETIC')
        self.assertEqual(self.client.get(self.result_url).context['state'], 'pending')
        self.assertEqual(Product.objects.get(pk=self.product.pk).amount_stock, 3)
        self.provider.resume_order.return_value = ('COMPLETED', self.captured_response())
        self.assertRedirects(self.post_return(), self.result_url)
        self.assertEqual(self.client.get(self.result_url).context['state'], 'confirmed')
        self.provider.capture_order.assert_called_once()
        self.assertEqual(Product.objects.get(pk=self.product.pk).amount_stock, 2)

    def test_network_failure_leaves_outcome_unconfirmed(self):
        marker = 'client_secret=never-log-this'
        self.provider.resume_order.side_effect = requests.Timeout(marker)
        with self.assertLogs('applications.order.views', level='WARNING') as logged:
            self.assertRedirects(self.post_return(), self.result_url)
        self.assertIn('temporary network failure', logged.output[0])
        self.assertIn('stage=provider_status', logged.output[0])
        self.assertNotIn(marker, '\n'.join(logged.output))
        self.assertEqual(self.client.get(self.result_url).context['state'], 'pending')
        self.assertEqual(PaymentAttempt.objects.get(pk=self.attempt.pk).status, 'Pending')
        self.provider.capture_order.assert_not_called()

    def test_capture_network_failure_keeps_order_identity_for_reconciliation(self):
        self.provider.capture_order.side_effect = requests.Timeout('synthetic network timeout')
        self.assertRedirects(self.post_return(), self.result_url)
        attempt = PaymentAttempt.objects.get(pk=self.attempt.pk)
        self.assertEqual(attempt.external_order_id, 'PAYPAL-RETURN-SYNTHETIC')
        self.assertEqual(attempt.status, 'Pending')
        self.assertEqual(self.client.get(self.result_url).context['state'], 'pending')
        self.provider.capture_order.assert_called_once()

    def test_confirmed_capture_with_local_failure_preserves_id_and_flags_review(self):
        marker = 'oauth_token=never-log-this'
        with self.assertLogs('applications.order.views', level='ERROR') as logged, \
             patch('applications.order.views.process_verified_payment',
                   side_effect=RuntimeError(marker)):
            self.assertRedirects(self.post_return(), self.result_url)
        self.assertIn('internal failure', logged.output[0])
        self.assertIn('stage=local_fulfillment', logged.output[0])
        self.assertNotIn(marker, '\n'.join(logged.output))
        attempt = PaymentAttempt.objects.get(pk=self.attempt.pk)
        self.assertEqual(attempt.status, 'Review')
        self.assertEqual(attempt.transaction_id, 'CAPTURE-RETURN-SYNTHETIC')
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, 'Review')
        self.assertEqual(self.client.get(self.result_url).context['state'], 'review')
        self.assertEqual(Product.objects.get(pk=self.product.pk).amount_stock, 3)
        self.assertFalse(PointsHistory.objects.filter(id_order=self.order).exists())
        self.assertEqual(PaymentEvent.objects.get(attempt=self.attempt).result, 'review')
        self.provider.capture_order.assert_called_once()

    def test_invalid_capture_response_requires_review(self):
        response = self.captured_response()
        response['id'] = 'OTHER-ORDER'
        self.provider.capture_order.return_value = response
        self.assertRedirects(self.post_return(), self.result_url)
        self.assertEqual(self.client.get(self.result_url).context['state'], 'review')
        self.assertEqual(Product.objects.get(pk=self.product.pk).amount_stock, 3)

    def test_provider_http_failure_logs_only_status_and_keeps_pending(self):
        marker = 'paypal_response_with_secret=never-log-this'
        response = requests.Response()
        response.status_code = 503
        response._content = marker.encode()
        self.provider.resume_order.side_effect = requests.HTTPError(marker, response=response)
        with self.assertLogs('applications.order.views', level='WARNING') as logged:
            self.assertRedirects(self.post_return(), self.result_url)
        self.assertIn('provider HTTP failure', logged.output[0])
        self.assertIn('status=503', logged.output[0])
        self.assertNotIn(marker, '\n'.join(logged.output))
        self.assertEqual(self.client.get(self.result_url).context['state'], 'pending')
        self.provider.capture_order.assert_not_called()

    def test_existing_review_does_not_contact_provider(self):
        self.attempt.status = 'Review'
        self.attempt.save(update_fields=['status'])
        self.order.status = 'Review'
        self.order.save(update_fields=['status'])
        self.assertRedirects(self.client.get(
            self.url + '?token=' + self.attempt.external_order_id), self.result_url)
        self.assertRedirects(self.post_return(), self.result_url)
        self.assertEqual(self.client.get(self.result_url).context['state'], 'review')
        self.provider.resume_order.assert_not_called()
        self.provider.capture_order.assert_not_called()
