"""Persisted payment status and local Test rehearsal, with synthetic providers only."""

import hashlib
import hmac
import json
import os
import time
from unittest.mock import MagicMock, patch
from uuid import uuid4

import requests
from django.db import connection
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse

from applications.order.models import Order, PaymentAttempt, PaymentEvent, PaymentNotification, PaymentOperation
from applications.order.views import _start_payment
from applications.points.models import PointsHistory, PointsSetting, UserPoint
from applications.user.models import Country
from katyshop303.local_commercial import TEST_EMAIL, TEST_ADMIN_EMAIL
from tests_postgres.test_f05b import make_user, make_product, prepared


class PaymentConfirmationTests(TestCase):
    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create(redemption_rate=35, earning_points_rate=1)
        self.buyer = make_user(TEST_EMAIL)
        self.product = make_product(stock=20)
        UserPoint.objects.create(id_user=self.buyer, points=100)
        self.order = prepared(self.buyer, self.product, points=35)
        self.order.checkout_key = uuid4()
        self.order.save(update_fields=['checkout_key'])
        self.attempt = self.order.payment_attempt
        self.attempt.external_order_id = 'cs_test_confirmation'
        self.attempt.save(update_fields=['external_order_id'])
        self.client.force_login(self.buyer)
        self.status_url = reverse('order_app:payment_status', args=[self.attempt.pk])
        self.result_url = reverse('order_app:payment_result', args=[self.attempt.pk])

    def no_writes(self, execute, sql, params, many, context):
        self.assertNotRegex(sql.lstrip().upper(), r'^(INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|TRUNCATE)\b')
        return execute(sql, params, many, context)

    def event(self, **changes):
        session = {'id': self.attempt.external_order_id, 'livemode': False,
                   'mode': 'payment', 'payment_status': 'paid', 'amount_total': 900,
                   'currency': 'usd', 'payment_intent': 'pi_test_confirmation',
                   'client_reference_id': str(self.order.pk),
                   'metadata': {'order_id': str(self.order.pk), 'attempt_id': str(self.attempt.pk)}}
        session.update(changes)
        return {'id': 'evt_test_confirmation', 'livemode': False,
                'type': 'checkout.session.completed', 'data': {'object': session}}

    def deliver(self, event):
        body = json.dumps(event)
        timestamp = int(time.time())
        signature = hmac.new(b'whsec_confirmation_synthetic', f'{timestamp}.{body}'.encode(),
                             hashlib.sha256).hexdigest()
        with patch('applications.order.views.get_secret', return_value='whsec_confirmation_synthetic'):
            return self.client.post(reverse('order_app:webhook_stripe'), body, content_type='application/json',
                                    HTTP_STRIPE_SIGNATURE=f't={timestamp},v1={signature}')

    def test_status_is_owner_only_get_no_cache_and_never_calls_provider_or_writes(self):
        with patch('applications.order.views.Stripe') as stripe, patch('applications.order.views.Paypal') as paypal:
            with connection.execute_wrapper(self.no_writes):
                for _ in range(3):
                    response = self.client.get(self.status_url)
                    self.assertEqual(response.json()['state'], 'pending')
                    self.assertIn('no-store', response['Cache-Control'])
                    self.assertNotIn('cs_test_confirmation', response.content.decode())
            stripe.assert_not_called()
            paypal.assert_not_called()
        self.assertEqual(self.client.post(self.status_url).status_code, 405)
        self.client.force_login(make_user('foreign-confirmation@example.invalid'))
        self.assertEqual(self.client.get(self.status_url).status_code, 404)
        self.assertEqual(self.client.get(self.result_url).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(self.status_url).status_code, 302)

    def test_persisted_states_render_distinctly_in_both_languages(self):
        for status, order_status, state, es, en in (
                ('Pending', 'Pending', 'pending', 'Estamos confirmando tu pago', 'We are confirming your payment'),
                ('Paid', 'On hold', 'confirmed', '¡Compra confirmada!', 'Purchase confirmed'),
                ('Failed', 'Pending', 'failed', 'Pago fallido', 'Payment failed'),
                ('Cancelled', 'Pending', 'cancelled', 'Operación cancelada', 'Operation cancelled'),
                ('Review', 'Review', 'review', 'Pedido en revisión', 'Order needs review'),
                ('Expired', 'Pending', 'expired', 'Intento vencido', 'Payment attempt expired'),
                ('Paid', 'Refunded', 'refunded', 'Pedido reembolsado', 'Order refunded')):
            PaymentAttempt.objects.filter(pk=self.attempt.pk).update(status=status)
            Order.objects.filter(pk=self.order.pk).update(status=order_status)
            self.assertEqual(self.client.get(self.status_url).json()['state'], state)
            for language, title in (('es', es), ('en', en)):
                with self.subTest(state=state, language=language):
                    response = self.client.get(self.result_url, HTTP_ACCEPT_LANGUAGE=language)
                    self.assertContains(response, title)
                    self.assertContains(response, 'Stripe')
                    if state != 'confirmed':
                        self.assertNotContains(response, 'Total paid')
                        self.assertNotContains(response, 'Total pagado')

    def test_waiting_page_has_accessible_shared_animation_and_safe_recovery(self):
        response = self.client.get(self.result_url, HTTP_ACCEPT_LANGUAGE='es')
        for text in ('ks-paypal-spinner', 'role="status"', 'aria-live="polite"',
                     'js/payment-wait.js', self.status_url, 'No actualicés la página',
                     'Consultar nuevamente el estado', 'data-slow-message', 'data-error-message'):
            self.assertContains(response, text)
        self.assertNotContains(response, 'paypal-processing')
        self.assertNotContains(response, 'name="restart"')

    def test_reload_after_signed_confirmation_uses_same_order_without_other_effects(self):
        self.assertEqual(self.client.get(self.status_url).json()['state'], 'pending')
        self.assertEqual(self.deliver(self.event()).status_code, 200)
        for _ in range(3):
            self.assertEqual(self.client.get(self.status_url).json()['state'], 'confirmed')
            self.assertContains(self.client.get(self.result_url), 'Purchase confirmed')
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(PaymentAttempt.objects.count(), 1)
        self.assertEqual(PaymentEvent.objects.count(), 1)
        self.assertEqual(PointsHistory.objects.count(), 2)
        self.product.refresh_from_db()
        self.assertEqual(self.product.amount_stock, 19)

    def test_browser_success_and_cancel_never_fulfill_or_contact_stripe(self):
        url = reverse('order_app:retry_payment', args=[self.attempt.pk]) + '?cancel=1'
        with patch('applications.order.views.Stripe') as provider, connection.execute_wrapper(self.no_writes):
            self.assertContains(self.client.get(self.result_url), 'Payment verification in progress')
            self.assertContains(self.client.get(url), 'You left Stripe Checkout')
            provider.assert_not_called()
        self.assertFalse(PaymentEvent.objects.exists())
        self.assertFalse(PaymentNotification.objects.exists())
        self.assertFalse(PointsHistory.objects.exists())

    def test_repeat_restart_post_does_not_open_a_new_pending_payment(self):
        url = reverse('order_app:retry_payment', args=[self.attempt.pk])
        with patch('applications.order.views.Stripe') as provider:
            for _ in range(2):
                self.assertEqual(self.client.post(url, {'restart': '1'}).status_code, 302)
            provider.assert_not_called()
        self.assertEqual(PaymentAttempt.objects.count(), 1)
        self.assertNotContains(self.client.get(url), 'name="restart"')

    def test_old_attempt_is_not_reported_as_pending_after_replacement(self):
        PaymentAttempt.objects.create(order=self.order, provider='Stripe', expected_total=self.order.total)
        self.assertEqual(self.client.get(self.status_url).json()['state'], 'superseded')

    def test_stripe_start_uses_attempt_specific_return_and_same_stored_session(self):
        PaymentAttempt.objects.filter(pk=self.attempt.pk).update(external_order_id=None)
        self.attempt.refresh_from_db()
        request = RequestFactory().post('/checkout/')
        request.user = self.buyer
        from django.utils import timezone
        from datetime import timedelta
        with patch('applications.order.views.Stripe') as provider:
            provider.return_value.create_order.return_value = (
                'cs_test_confirmation', 'https://checkout.stripe.com/c/pay/test',
                timezone.now() + timedelta(hours=1))
            _start_payment(request, self.attempt)
            args = provider.return_value.create_order.call_args.args
            self.assertEqual(args[2], 'http://testserver' + self.result_url)
            self.assertIn('?cancel=1', args[3])
            self.attempt.refresh_from_db()
            _start_payment(request, self.attempt)
            provider.return_value.create_order.assert_called_once()

    def test_local_stripe_signature_and_session_mode_and_historical_order_guards(self):
        with override_settings(SETTINGS_MODULE='katyshop303.settings.dev', LOCAL_STRIPE_TEST_ENABLED=True), patch.dict(
                os.environ, {'KATYSHOP303_DEV_STRIPE_TEST': '1'}), patch(
                'katyshop303.local_commercial.require_local_commercial_database'):
            for mode in (True, None, 0, 'false'):
                self.assertEqual(self.deliver(self.event(livemode=mode)).status_code, 400)
            self.order.checkout_key = None
            self.order.save(update_fields=['checkout_key'])
            self.assertEqual(self.deliver(self.event()).status_code, 400)
        self.assertFalse(PaymentEvent.objects.exists())

    def test_local_stripe_confirmed_new_order_sends_both_protected_envelopes_once(self):
        smtp = MagicMock()
        mailers = {'default': {'BACKEND': 'katyshop303.local_mail.EmailBackend', 'OPTIONS': {
            'host': 'smtp.gmail.com', 'port': 587, 'use_tls': True,
            'username': TEST_ADMIN_EMAIL, 'password': 'synthetic'}}}
        with override_settings(SETTINGS_MODULE='katyshop303.settings.dev', LOCAL_STRIPE_TEST_ENABLED=True,
                               LOCAL_TEST_SMTP_ENABLED=True, MAILERS=mailers), patch.dict(
                os.environ, {'KATYSHOP303_DEV_STRIPE_TEST': '1'}), patch(
                'katyshop303.local_commercial.require_local_commercial_database'), patch(
                'katyshop303.local_mail.require_local_commercial_database'), patch(
                'applications.order.functions.get_secret', return_value=TEST_ADMIN_EMAIL), patch(
                'katyshop303.settings.base.get_secret', return_value=TEST_ADMIN_EMAIL), patch(
                'smtplib.SMTP', return_value=smtp):
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.deliver(self.event()).status_code, 200)
            self.assertEqual(self.deliver(self.event()).status_code, 200)
        self.assertEqual([call.args[1] for call in smtp.sendmail.call_args_list], [[TEST_EMAIL], [TEST_ADMIN_EMAIL]])
        self.assertEqual(PaymentNotification.objects.get(order=self.order).attempts, 1)
        self.assertEqual(PointsHistory.objects.count(), 2)

    def test_paypal_fetch_post_is_csrf_protected_and_lost_capture_cannot_be_repeated(self):
        self.order.payment_method = 'Paypal'
        self.order.save(update_fields=['payment_method'])
        self.attempt.provider = 'Paypal'
        self.attempt.external_order_id = 'PAYPAL-SYNTHETIC'
        self.attempt.merchant_id = 'merchant-synthetic'
        self.attempt.save(update_fields=['provider', 'external_order_id', 'merchant_id'])
        url = reverse('order_app:capture_paypal_payment', args=[self.attempt.pk])
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.buyer)
        response = protected.get(url + '?token=PAYPAL-SYNTHETIC')
        self.assertContains(response, 'js/payment-wait.js')
        self.assertEqual(protected.post(url, {'token': self.attempt.external_order_id},
                                       HTTP_ACCEPT='application/json').status_code, 403)
        with patch('applications.order.views.Paypal') as provider:
            provider.return_value.resume_order.return_value = ('APPROVED', None)
            provider.return_value.capture_order.side_effect = requests.Timeout('synthetic')
            for _ in range(2):
                response = protected.post(url, {'token': self.attempt.external_order_id,
                                                'csrfmiddlewaretoken': protected.cookies['csrftoken'].value},
                                          HTTP_ACCEPT='application/json')
                self.assertEqual(response.json()['state'], 'pending')
            provider.return_value.capture_order.assert_called_once()
        self.assertEqual(PaymentOperation.objects.filter(action='paypal_capture_started').count(), 1)
        self.assertFalse(PointsHistory.objects.exists())

