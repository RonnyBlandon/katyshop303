"""F-05C lifecycle, checkout identity and operator recovery on isolated PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.contrib import admin
from django.db import close_old_connections, connection
from django.test import RequestFactory, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from applications.cart.models import Cart, CartItem
from applications.order.checkout_service import prepare_order
from applications.order.models import (Order, PaymentAttempt, PaymentEvent,
                                       PaymentNotification, PaymentOperation)
from applications.order.payment_service import (process_verified_payment, renew_attempt)
from applications.order.paypal import Paypal
from applications.order.stripe import Stripe
from applications.points.models import PointsHistory, PointsSetting, UserPoint
from applications.product.models import Product
from applications.user.models import Country, User
from tests_postgres.test_f05b import (address, make_product, make_user, pay,
                                      prepared, synthetic_paypal_secrets)


class PaymentLifecycleTests(TestCase):
    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create(redemption_rate=35, earning_points_rate=1)
        self.buyer = make_user('lifecycle@example.invalid')
        self.product = make_product(stock=3)
        self.points = UserPoint.objects.create(id_user=self.buyer, points=100)
        self.order = prepared(self.buyer, self.product, points=35)
        self.first = self.order.payment_attempt

    def test_expired_stripe_retry_late_old_payment_and_second_capture(self):
        self.first.external_order_id = 'cs_expired_old'
        self.first.checkout_url = 'https://checkout.stripe.com/pay/old'
        self.first.save(update_fields=['external_order_id', 'checkout_url'])
        self.assertEqual(process_verified_payment(
            self.first.pk, provider='Stripe', external_order_id='cs_expired_old',
            external_event_id='evt_expired_old', outcome='expired'), 'expired')
        second = renew_attempt(self.first.pk)
        self.assertNotEqual(second.pk, self.first.pk)
        self.first.refresh_from_db()
        self.assertEqual(self.first.external_order_id, 'cs_expired_old')
        self.assertEqual(self.first.checkout_url, 'https://checkout.stripe.com/pay/old')
        self.assertIsNone(second.external_order_id)
        self.assertEqual(pay(self.first, 'evt_late_old',
                             external_order_id='cs_expired_old'), 'paid')
        self.assertEqual(pay(second, 'evt_second_charge'), 'review')
        second.refresh_from_db()
        self.assertEqual(second.status, 'Review')
        self.assertTrue(second.transaction_id)
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, 'On hold')
        self.assertEqual(Product.objects.get(pk=self.product.pk).amount_stock, 2)
        self.assertEqual(UserPoint.objects.get(pk=self.points.pk).points, 74)
        self.assertEqual(PointsHistory.objects.filter(id_order=self.order).count(), 2)
        self.assertEqual(PaymentEvent.objects.filter(attempt__order=self.order).count(), 3)

    def test_buyer_restart_keeps_old_identity_and_old_failure_cannot_fail_new(self):
        self.first.external_order_id = 'cs_cancelled_old'
        self.first.checkout_url = 'https://checkout.stripe.com/pay/old'
        self.first.save(update_fields=['external_order_id', 'checkout_url'])
        second = renew_attempt(self.first.pk, restart=True)
        self.first.refresh_from_db()
        self.assertEqual(self.first.status, 'Cancelled')
        self.assertEqual(self.first.external_order_id, 'cs_cancelled_old')
        self.assertEqual(pay(self.first, 'evt_old_failed', outcome='failed',
                             transaction_id='', external_order_id='cs_cancelled_old'), 'failed')
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, 'Pending')
        self.assertEqual(pay(second), 'paid')
        self.assertEqual(Product.objects.get(pk=self.product.pk).amount_stock, 2)

    def test_interrupted_creation_without_external_id_reuses_operation(self):
        self.assertEqual(renew_attempt(self.first.pk).pk, self.first.pk)
        self.assertEqual(renew_attempt(self.first.pk, restart=True).pk, self.first.pk)
        self.assertEqual(self.order.payment_attempts.count(), 1)

    def test_paypal_retry_preserves_prior_order_and_capture_identifiers(self):
        self.first.provider = 'Paypal'
        self.first.external_order_id = 'PAYPAL-OLD'
        self.first.merchant_id = 'merchant-synthetic'
        self.first.status = 'Cancelled'
        self.first.save(update_fields=['provider', 'external_order_id', 'merchant_id', 'status'])
        self.order.payment_method = 'Paypal'
        self.order.save(update_fields=['payment_method'])
        second = renew_attempt(self.first.pk)
        second.merchant_id = 'merchant-synthetic'
        second.save(update_fields=['merchant_id'])
        self.assertEqual(pay(second), 'paid')
        self.assertEqual(pay(self.first, external_order_id='PAYPAL-OLD'), 'review')
        self.first.refresh_from_db()
        self.assertEqual(self.first.external_order_id, 'PAYPAL-OLD')
        self.assertTrue(self.first.transaction_id)
        self.assertEqual(Product.objects.get(pk=self.product.pk).amount_stock, 2)

    def test_paypal_uncertain_capture_is_reconciled_from_order_read(self):
        self.first.provider = 'Paypal'
        self.first.external_order_id = 'PAYPAL-UNCERTAIN'
        self.first.merchant_id = 'merchant-synthetic'
        self.first.checkout_url = 'https://www.sandbox.paypal.com/checkoutnow?token=PAYPAL-UNCERTAIN'
        self.first.save(update_fields=['provider', 'external_order_id',
                                       'merchant_id', 'checkout_url'])
        self.order.payment_method = 'Paypal'
        self.order.save(update_fields=['payment_method'])
        data = {'id': 'PAYPAL-UNCERTAIN', 'status': 'COMPLETED', 'purchase_units': [{
            'reference_id': str(self.order.pk), 'custom_id': str(self.first.pk),
            'invoice_id': f'K303-{self.order.pk}',
            'payee': {'merchant_id': 'merchant-synthetic'},
            'payments': {'captures': [{
                'id': 'CAPTURE-UNCERTAIN', 'status': 'COMPLETED',
                'amount': {'currency_code': 'USD', 'value': str(self.order.total)}}]}}]}
        self.client.force_login(self.buyer)
        url = reverse('order_app:retry_payment', args=[self.first.pk])
        with synthetic_paypal_secrets(), \
             patch.object(Paypal, 'resume_order', return_value=('COMPLETED', data)) as read:
            self.assertEqual(self.client.post(url).status_code, 302)
            self.assertEqual(self.client.post(url).status_code, 302)
            read.assert_called_once()
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, 'On hold')
        self.assertEqual(Product.objects.get(pk=self.product.pk).amount_stock, 2)
        self.assertEqual(PaymentAttempt.objects.get(pk=self.first.pk).transaction_id,
                         'CAPTURE-UNCERTAIN')


class CheckoutIdentityTests(TestCase):
    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create()
        self.buyer = make_user('checkout-key@example.invalid')
        self.product = make_product(stock=4)
        self.cart = Cart.objects.create(id_user=self.buyer)
        CartItem.objects.create(id_cart=self.cart, product=self.product, amount=1,
                                subtotal=Decimal('10.00'))
        self.client.force_login(self.buyer)

    def _post(self, key):
        payload = {**address(), 'state': '', 'payment_method': 'Stripe',
                   'terms_and_conditions': 'True', 'checkout_key': key}
        with patch('applications.order.views._start_payment',
                   return_value='https://checkout.stripe.com/pay/synthetic'):
            return self.client.post(reverse('order_app:checkout'), payload)

    def test_double_submit_lost_response_and_changed_cart_new_order(self):
        self.assertEqual(self.client.get(reverse('order_app:checkout')).status_code, 200)
        key = self.client.session['checkout_key']
        self.assertEqual(self._post(key).status_code, 302)
        self.assertEqual(self._post(key).status_code, 302)
        self.assertEqual(Order.objects.filter(id_user=self.buyer).count(), 1)
        item = self.cart.cart_items.get()
        item.amount = 2
        item.subtotal = Decimal('20.00')
        item.save(update_fields=['amount', 'subtotal'])
        self.assertEqual(self.client.get(reverse('order_app:checkout')).status_code, 200)
        new_key = self.client.session['checkout_key']
        self.assertNotEqual(key, new_key)
        self.assertEqual(self._post(new_key).status_code, 302)
        self.assertEqual(Order.objects.filter(id_user=self.buyer).count(), 2)

    def test_missing_or_foreign_checkout_identity_is_rejected(self):
        self.client.get(reverse('order_app:checkout'))
        self.assertEqual(self._post(str(uuid4())).status_code, 200)
        self.assertEqual(Order.objects.count(), 0)

    def test_paid_order_allows_a_later_distinct_checkout_with_same_cart(self):
        self.client.get(reverse('order_app:checkout'))
        first_key = self.client.session['checkout_key']
        self._post(first_key)
        first = Order.objects.get(checkout_key=first_key)
        first.status = 'On hold'
        first.save(update_fields=['status'])
        self.client.get(reverse('order_app:checkout'))
        second_key = self.client.session['checkout_key']
        self.assertNotEqual(first_key, second_key)
        self._post(second_key)
        self.assertEqual(Order.objects.filter(id_user=self.buyer).count(), 2)

    def test_expired_saved_stripe_url_requires_reconciliation_before_a_new_attempt(self):
        order = prepare_order(self.buyer, address(), 'Stripe')
        attempt = order.payment_attempt
        attempt.external_order_id = 'cs_expired'
        attempt.checkout_url = 'https://checkout.stripe.com/pay/expired'
        attempt.checkout_expires_at = timezone.now() - timedelta(seconds=1)
        attempt.save(update_fields=['external_order_id', 'checkout_url',
                                    'checkout_expires_at'])
        url = reverse('order_app:retry_payment', args=[attempt.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.post(url)
        self.assertEqual(response.status_code, 302)
        self.assertNotIn('checkout.stripe.com', response['Location'])
        with patch('applications.order.views.Stripe') as provider:
            provider.return_value.create_order.return_value = (
                'cs_fresh', 'https://checkout.stripe.com/pay/fresh',
                timezone.now() + timedelta(hours=1))
            response = self.client.post(url, {'restart': '1'})
            provider.return_value.create_order.assert_not_called()
        self.assertEqual(response.status_code, 302)
        self.assertNotIn('checkout.stripe.com', response['Location'])
        self.assertEqual(order.payment_attempts.count(), 1)
        self.assertEqual(PaymentAttempt.objects.get(pk=attempt.pk).external_order_id,
                         'cs_expired')


class ProviderEnvironmentTests(TestCase):
    def test_paypal_sandbox_is_explicit_and_live_forbidden_in_tests(self):
        with synthetic_paypal_secrets('synthetic') as read_secret, \
             patch.dict('os.environ', {
                 'KATYSHOP303_PAYPAL_SANDBOX_MERCHANT_ID': 'ignored-environment'}):
            client = Paypal()
            self.assertEqual(client.base_url, 'https://api-m.sandbox.paypal.com')
            self.assertEqual(client.merchant_id, 'synthetic')
            self.assertEqual([call.args[0] for call in read_secret.call_args_list], [
                'PAYPAL_SANDBOX_CLIENT_ID', 'PAYPAL_SANDBOX_CLIENT_SECRET',
                'PAYPAL_SANDBOX_MERCHANT_ID'])
            with patch('applications.order.paypal.requests.post') as post:
                post.return_value.json.return_value = {'access_token': 'synthetic-token'}
                self.assertEqual(client._token(), 'synthetic-token')
                self.assertEqual(post.call_args.args[0],
                                 'https://api-m.sandbox.paypal.com/v1/oauth2/token')
                self.assertEqual(post.call_args.kwargs['auth'],
                                 ('client-synthetic', 'secret-synthetic'))
            with override_settings(PAYPAL_ENVIRONMENT='live'):
                with self.assertRaisesRegex(ValueError, 'forbidden'):
                    Paypal()
        with patch.dict('os.environ', {'KATYSHOP303_PAYPAL_API_URL': 'https://example.invalid'}):
            with self.assertRaisesRegex(ValueError, 'Custom'):
                Paypal()

    def test_stripe_key_environment_mismatch_and_live_forbidden(self):
        with patch('applications.order.stripe.get_secret', return_value='sk_live_synthetic'):
            with self.assertRaisesRegex(ValueError, 'does not match'):
                Stripe()
        with override_settings(STRIPE_ENVIRONMENT='live'):
            with self.assertRaisesRegex(ValueError, 'forbidden'):
                Stripe()

    def test_incomplete_paypal_config_fails_before_any_request(self):
        with synthetic_paypal_secrets(''):
            with patch('applications.order.paypal.requests.post') as post:
                with self.assertRaisesRegex(ValueError, 'merchant ID'):
                    Paypal()
                post.assert_not_called()

    def test_paypal_resume_checks_current_sandbox_order_before_link_reuse(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create()
        buyer = make_user('resume-paypal@example.invalid')
        order = prepared(buyer, make_product(), provider='Paypal')
        attempt = order.payment_attempt
        attempt.external_order_id = 'PAYPAL-RESUME'
        attempt.merchant_id = 'merchant-synthetic'
        attempt.save(update_fields=['external_order_id', 'merchant_id'])
        data = {'id': 'PAYPAL-RESUME', 'status': 'CREATED', 'purchase_units': [{
            'reference_id': str(order.pk), 'custom_id': str(attempt.pk),
            'invoice_id': f'K303-{order.pk}',
            'amount': {'currency_code': 'USD', 'value': '10.00'},
            'payee': {'merchant_id': 'merchant-synthetic'}}],
            'links': [{'rel': 'payer-action',
                       'href': 'https://www.sandbox.paypal.com/checkoutnow?token=PAYPAL-RESUME'}]}
        with synthetic_paypal_secrets(), \
             patch.object(Paypal, '_token', return_value='synthetic-token'), \
             patch('applications.order.paypal.requests.get') as provider_get:
            provider_get.return_value.json.return_value = data
            status, url = Paypal().resume_order(attempt)
            self.assertEqual(status, 'CREATED')
            self.assertIn('www.sandbox.paypal.com', url)
            self.assertTrue(provider_get.call_args.args[0].startswith(
                'https://api-m.sandbox.paypal.com/'))
            data['purchase_units'][0]['payee']['merchant_id'] = 'other-merchant'
            with self.assertRaisesRegex(ValueError, 'snapshot'):
                Paypal().resume_order(attempt)


class ReconciliationAdminTests(TestCase):
    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create()
        self.buyer = make_user('admin-buyer@example.invalid')
        self.order = prepared(self.buyer, make_product())
        self.attempt = self.order.payment_attempt
        self.operator = User.objects.create_superuser(
            'Operator', 'Synthetic', 'operator@example.invalid', 'Password123',
            validation_code='ABC123')

    def test_review_requires_admin_and_attempt_is_read_only(self):
        pay(self.attempt, amount=Decimal('9.00'))
        url = reverse('admin:order_paymentattempt_changelist')
        self.client.force_login(self.buyer)
        self.assertNotEqual(self.client.get(url).status_code, 200)
        self.client.force_login(self.operator)
        self.assertEqual(self.client.get(url).status_code, 200)
        detail = reverse('admin:order_paymentattempt_change', args=[self.attempt.pk])
        self.assertEqual(self.client.get(detail).status_code, 200)
        self.assertEqual(self.client.post(detail, {'status': 'Paid'}).status_code, 403)
        self.assertEqual(PaymentAttempt.objects.get(pk=self.attempt.pk).status, 'Review')

    def test_admin_note_records_actor_and_cannot_change_financial_state(self):
        self.client.force_login(self.operator)
        response = self.client.post(reverse('admin:order_paymentoperation_add'), {
            'attempt': str(self.attempt.pk), 'action': 'note',
            'note': 'Synthetic external reconciliation pending.', '_save': 'Save'})
        self.assertEqual(response.status_code, 302)
        operation = PaymentOperation.objects.get(action='note')
        self.assertEqual(operation.order_id, self.order.pk)
        self.assertEqual(operation.actor_id, self.operator.pk)
        self.assertEqual(operation.attempt_id, self.attempt.pk)
        self.assertEqual(self.client.post(reverse(
            'admin:order_paymentoperation_change', args=[operation.pk]),
            {'note': 'altered'}).status_code, 403)

    def test_interrupted_sending_requires_recorded_delivery_check(self):
        notification = PaymentNotification.objects.create(
            order=self.order, status='Sending', attempts=1,
            sending_started_at=timezone.now())
        model_admin = admin.site._registry[PaymentNotification]
        request = RequestFactory().post('/admin/order/paymentnotification/')
        request.user = self.operator
        with patch('applications.order.payment_service.send_order_to_user') as send, \
             patch.object(model_admin, 'message_user'):
            with self.captureOnCommitCallbacks(execute=True):
                model_admin.retry_after_verified_absence(
                    request, PaymentNotification.objects.filter(pk=notification.pk))
            send.assert_not_called()
        self.assertEqual(PaymentNotification.objects.get(pk=notification.pk).status, 'Sending')
        PaymentOperation.objects.create(
            order=self.order, attempt=self.attempt, actor=self.operator,
            action='mail_verified_not_delivered', note='Synthetic delivery log checked.')
        with patch('applications.order.payment_service.send_order_to_user') as send:
            with self.captureOnCommitCallbacks(execute=True):
                model_admin.retry_after_verified_absence(
                    request, PaymentNotification.objects.filter(pk=notification.pk))
            send.assert_called_once()
        notification.refresh_from_db()
        self.assertEqual(notification.status, 'Sent')
        self.assertEqual(notification.attempts, 2)
        self.assertEqual(PaymentOperation.objects.filter(
            order=self.order, action='mail_retry_requested').count(), 1)

    def test_pending_unsent_notification_can_be_dispatched_once(self):
        notification = PaymentNotification.objects.create(order=self.order)
        model_admin = admin.site._registry[PaymentNotification]
        request = RequestFactory().post('/admin/order/paymentnotification/')
        request.user = self.operator
        with patch('applications.order.payment_service.send_order_to_user') as send:
            with self.captureOnCommitCallbacks(execute=True):
                model_admin.retry_after_verified_absence(
                    request, PaymentNotification.objects.filter(pk=notification.pk))
            send.assert_called_once()
        self.assertEqual(PaymentNotification.objects.get(pk=notification.pk).status, 'Sent')
        self.assertEqual(PaymentOperation.objects.filter(
            order=self.order, action='mail_initial_dispatch').count(), 1)


class CheckoutConcurrencyTests(TransactionTestCase):
    def test_two_connections_same_checkout_key_create_one_order(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create()
        buyer = make_user('checkout-concurrent@example.invalid')
        product = make_product(stock=4)
        cart = Cart.objects.create(id_user=buyer)
        CartItem.objects.create(id_cart=cart, product=product, amount=1,
                                subtotal=Decimal('10.00'))
        key = uuid4()
        barrier = Barrier(2)

        def submit(_):
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_backend_pid()')
                    pid = cursor.fetchone()[0]
                barrier.wait(timeout=10)
                return pid, prepare_order(buyer, address(), 'Stripe', key).pk
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, (1, 2)))
        self.assertEqual(len({pid for pid, _ in results}), 2)
        self.assertEqual(len({order_id for _, order_id in results}), 1)
        self.assertEqual(Order.objects.filter(checkout_key=key).count(), 1)
        self.assertEqual(PaymentAttempt.objects.filter(order__checkout_key=key).count(), 1)

    def test_two_connections_renew_one_cancelled_attempt_once(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create()
        buyer = make_user('retry-concurrent@example.invalid')
        order = prepared(buyer, make_product())
        first = order.payment_attempt
        first.status = 'Cancelled'
        first.save(update_fields=['status'])
        barrier = Barrier(2)

        def retry(_):
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_backend_pid()')
                    pid = cursor.fetchone()[0]
                barrier.wait(timeout=10)
                return pid, renew_attempt(first.pk).pk
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(retry, (1, 2)))
        self.assertEqual(len({pid for pid, _ in results}), 2)
        self.assertEqual(len({attempt_id for _, attempt_id in results}), 1)
        self.assertEqual(PaymentAttempt.objects.filter(order=order).count(), 2)
