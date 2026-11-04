"""F-05B payment integrity checks on the isolated PostgreSQL cluster."""
import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from unittest.mock import Mock, patch
from uuid import uuid4

from django.db import close_old_connections, connection
from django.test import Client, RequestFactory, TestCase, TransactionTestCase
from django.urls import reverse

from applications.cart.models import Cart, CartItem
from applications.cart.views import AddCartStoreView
from applications.order.checkout_service import prepare_order
from applications.order.models import (Order, OrderItem, PaymentAttempt,
                                       PaymentEvent, PaymentNotification)
from applications.order.payment_service import process_verified_payment
from applications.order.paypal import Paypal, parse_capture
from applications.order.stripe import Stripe
from applications.points.models import PointsHistory, PointsSetting, UserPoint
from applications.product.models import Product
from applications.user.models import Country, User


def synthetic_paypal_secrets(merchant='merchant-synthetic'):
    fixture = {
        'PAYPAL_SANDBOX_CLIENT_ID': 'client-synthetic',
        'PAYPAL_SANDBOX_CLIENT_SECRET': 'secret-synthetic',
        'PAYPAL_SANDBOX_MERCHANT_ID': merchant,
    }
    return patch('applications.order.paypal.get_secret', side_effect=fixture.__getitem__)


def make_user(email):
    buyer = User.objects.create_user('Synthetic', 'Buyer', email, 'Password123',
                                     validation_code='ABC123')
    buyer.is_active = True
    buyer.save(update_fields=['is_active'])
    return buyer


def make_product(stock=3, active=True):
    return Product.objects.create(
        name='Sample soap', description='<p>Sample</p>', price=Decimal('10.00'),
        stock=True, amount_stock=stock, active=active)


def address():
    return {'name': 'Synthetic', 'last_name': 'Buyer', 'country': 'Puerto Rico',
            'state': None, 'city': 'San Juan', 'address_1': 'Fictional Street',
            'address_2': '', 'postal_code': '00901'}


def prepared(buyer, item, *, quantity=1, points=0, provider='Stripe'):
    cart = Cart.objects.create(id_user=buyer, points_to_redeem=points)
    CartItem.objects.create(id_cart=cart, product=item, amount=quantity,
                            subtotal=item.price * quantity)
    return prepare_order(buyer, address(), provider)


def pay(attempt, event_id=None, **changes):
    values = {'provider': attempt.provider, 'external_order_id': f'ext-{attempt.pk}',
              'transaction_id': f'txn-{attempt.pk}'[:50],
              'amount': attempt.expected_total, 'currency': 'USD',
              'external_event_id': event_id or (f'evt-{uuid4()}' if attempt.provider == 'Stripe' else None),
              'merchant_id': 'merchant-synthetic' if attempt.provider == 'Paypal' else None}
    values.update(changes)
    return process_verified_payment(attempt.pk, **values)


class PaymentServiceTests(TestCase):
    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create(redemption_rate=35, earning_points_rate=1)
        self.buyer = make_user('payment@example.invalid')
        self.item = make_product()
        self.balance = UserPoint.objects.create(id_user=self.buyer, points=100)
        self.order = prepared(self.buyer, self.item, points=35)
        self.attempt = self.order.payment_attempt
        self.assertEqual(self.order.points_to_redeem, 35)
        self.assertEqual(self.order.points_to_earn, 9)

    def test_exact_paid_capture_changes_stock_points_and_cart_once(self):
        self.assertEqual(pay(self.attempt, 'evt-first'), 'paid')
        self.assertEqual(pay(self.attempt, 'evt-first'), 'duplicate')
        self.assertEqual(pay(self.attempt, 'evt-second'), 'duplicate')
        self.item.refresh_from_db()
        self.balance.refresh_from_db()
        self.order.refresh_from_db()
        self.attempt.refresh_from_db()
        self.assertEqual(self.item.amount_stock, 2)
        self.assertEqual(self.balance.points, 74)
        self.assertEqual(self.order.status, 'On hold')
        self.assertEqual(self.attempt.status, 'Paid')
        self.assertEqual(PointsHistory.objects.filter(id_order=self.order).count(), 2)
        self.assertEqual(PaymentEvent.objects.filter(attempt=self.attempt).count(), 2)
        self.assertEqual(CartItem.objects.filter(id_cart__id_user=self.buyer).count(), 0)

    def test_two_orders_same_user_are_not_confused(self):
        other_item = make_product()
        existing_cart = Cart.objects.get(id_user=self.buyer)
        existing_cart.cart_items.all().delete()
        CartItem.objects.create(id_cart=existing_cart, product=other_item, amount=1,
                                subtotal=other_item.price)
        other_order = prepare_order(self.buyer, address(), 'Stripe')
        self.assertEqual(pay(self.attempt), 'paid')
        other_order.refresh_from_db()
        self.assertEqual(other_order.status, 'Pending')
        self.assertEqual(other_item.amount_stock, 3)

    def test_two_pending_orders_cannot_redeem_the_same_points(self):
        self.balance.points = 50
        self.balance.save(update_fields=['points'])
        second = prepare_order(self.buyer, address(), 'Stripe')
        self.assertEqual(pay(self.attempt), 'paid')
        self.assertEqual(pay(second.payment_attempt), 'review')
        self.assertEqual(UserPoint.objects.get(pk=self.balance.pk).points, 24)
        self.assertEqual(Product.objects.get(pk=self.item.pk).amount_stock, 2)
        self.assertEqual(PointsHistory.objects.filter(id_order=second).count(), 0)

    def test_mismatched_amount_or_currency_is_preserved_for_review(self):
        self.assertEqual(pay(self.attempt, amount=Decimal('8.00')), 'review')
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.status, 'Review')
        self.assertTrue(self.attempt.transaction_id)
        self.assertEqual(pay(self.attempt), 'review')
        self.item.refresh_from_db()
        self.assertEqual(self.item.amount_stock, 3)
        self.balance.refresh_from_db()
        self.assertEqual(self.balance.points, 100)
        self.assertEqual(PointsHistory.objects.count(), 0)

    def test_currency_mismatch_is_review(self):
        self.assertEqual(pay(self.attempt, currency='EUR'), 'review')
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, 'Review')

    def test_failed_event_then_late_paid_event(self):
        self.assertEqual(pay(self.attempt, 'evt-failed', outcome='failed',
                             transaction_id=''), 'failed')
        self.assertEqual(pay(self.attempt, 'evt-success'), 'paid')
        self.assertEqual(pay(self.attempt, 'evt-late', outcome='failed',
                             transaction_id=''), 'duplicate')
        self.assertEqual(Product.objects.get(pk=self.item.pk).amount_stock, 2)

    def test_missing_product_reference_or_inactive_product_requires_review(self):
        order_item = self.order.order_items.get()
        order_item.product = None
        order_item.save(update_fields=['product'])
        self.assertEqual(pay(self.attempt), 'review')
        self.assertEqual(Product.objects.get(pk=self.item.pk).amount_stock, 3)

    def test_inactive_product_after_checkout_requires_review(self):
        self.item.active = False
        self.item.save(update_fields=['active'])
        self.assertEqual(pay(self.attempt), 'review')
        self.assertEqual(Product.objects.get(pk=self.item.pk).amount_stock, 3)

    def test_points_shortfall_requires_review(self):
        self.balance.points = 0
        self.balance.save(update_fields=['points'])
        self.assertEqual(pay(self.attempt), 'review')
        self.assertEqual(Product.objects.get(pk=self.item.pk).amount_stock, 3)
        self.assertEqual(PointsHistory.objects.count(), 0)

    def test_failure_after_stock_write_rolls_back_and_event_can_retry(self):
        with patch('applications.order.payment_service.PointsHistory.objects.create',
                   side_effect=RuntimeError('Synthetic database failure')):
            with self.assertRaises(RuntimeError):
                pay(self.attempt, 'evt-retry')
        self.assertEqual(Product.objects.get(pk=self.item.pk).amount_stock, 3)
        self.assertEqual(UserPoint.objects.get(pk=self.balance.pk).points, 100)
        self.assertFalse(PaymentEvent.objects.filter(external_event_id='evt-retry').exists())
        self.assertEqual(pay(self.attempt, 'evt-retry'), 'paid')
        self.assertEqual(Product.objects.get(pk=self.item.pk).amount_stock, 2)

    def test_failure_after_points_movement_rolls_back_and_can_retry(self):
        original_create = PointsHistory.objects.create
        calls = 0

        def fail_second_movement(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError('Synthetic second movement failure')
            return original_create(*args, **kwargs)

        with patch('applications.order.payment_service.PointsHistory.objects.create',
                   side_effect=fail_second_movement):
            with self.assertRaises(RuntimeError):
                pay(self.attempt, 'evt-points-retry')
        self.assertEqual(Product.objects.get(pk=self.item.pk).amount_stock, 3)
        self.assertEqual(UserPoint.objects.get(pk=self.balance.pk).points, 100)
        self.assertEqual(PointsHistory.objects.filter(id_order=self.order).count(), 0)
        self.assertFalse(PaymentEvent.objects.filter(external_event_id='evt-points-retry').exists())
        self.assertEqual(pay(self.attempt, 'evt-points-retry'), 'paid')
        self.assertEqual(PointsHistory.objects.filter(id_order=self.order).count(), 2)

    def test_product_deleted_after_checkout_retains_payment_for_review(self):
        self.item.delete()
        self.assertIsNone(self.order.order_items.get().product_id)
        self.assertEqual(pay(self.attempt), 'review')
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, 'Review')

    def test_external_capture_already_linked_to_another_attempt_is_review(self):
        other = make_user('other-capture@example.invalid')
        second = prepared(other, make_product()).payment_attempt
        self.assertEqual(pay(self.attempt), 'paid')
        self.attempt.refresh_from_db()
        self.assertEqual(pay(second, transaction_id=self.attempt.transaction_id), 'review')
        self.assertEqual(Order.objects.get(pk=second.order_id).status, 'Review')
        self.assertEqual(Product.objects.get(pk=second.order.order_items.get().product_id).amount_stock, 3)

    def test_email_failure_does_not_undo_payment(self):
        with patch('applications.order.payment_service.send_order_to_user',
                   side_effect=RuntimeError('Synthetic mail failure')):
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(pay(self.attempt), 'paid')
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, 'On hold')
        self.assertEqual(PaymentNotification.objects.get(order=self.order).status, 'Failed')
        self.assertEqual(PaymentNotification.objects.get(order=self.order).attempts, 1)
        self.assertEqual(pay(self.attempt), 'duplicate')
        self.assertEqual(PaymentNotification.objects.get(order=self.order).attempts, 1)

    def test_historical_null_product_is_not_guessed_by_name(self):
        historic = Order.objects.create(
            created=self.order.created, status='Pending', id_user=self.buyer,
            subtotal=Decimal('10.00'), total=Decimal('10.00'),
            payment_method='Stripe')
        OrderItem.objects.create(id_order=historic, product_name=self.item.name,
                                 amount=1, unit_price=Decimal('10.00'),
                                 subtotal=Decimal('10.00'))
        attempt = PaymentAttempt.objects.create(order=historic, provider='Stripe',
                                                expected_total=historic.total)
        self.assertEqual(pay(attempt), 'review')
        self.assertIsNone(historic.order_items.get().product_id)
        self.assertEqual(self.item.amount_stock, 3)


class ProviderContractTests(TestCase):
    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create()
        self.buyer = make_user('provider@example.invalid')
        self.item = make_product()
        self.order = prepared(self.buyer, self.item)
        self.attempt = self.order.payment_attempt

    def stripe_event(self, event_id='evt_synthetic', *, session_id=None,
                     amount=1000, currency='usd', status='paid',
                     event_type='checkout.session.completed', order_id=None):
        return {'id': event_id, 'livemode': False, 'type': event_type, 'data': {'object': {
            'id': session_id or f'cs_{self.attempt.pk}',
            'mode': 'payment', 'payment_status': status,
            'client_reference_id': str(order_id or self.order.pk),
            'metadata': {'order_id': str(order_id or self.order.pk),
                         'attempt_id': str(self.attempt.pk)},
            'amount_total': amount, 'currency': currency,
            'payment_intent': f'pi_{self.attempt.pk}',
        }}}

    def webhook(self, event):
        with patch('applications.order.views.get_secret', return_value='whsec_synthetic'), \
             patch('applications.order.views.stripe.Webhook.construct_event', return_value=event), \
             patch('applications.order.payment_service.send_order_to_user'):
            return self.client.post(reverse('order_app:webhook_stripe'),
                                    data=json.dumps(event), content_type='application/json',
                                    HTTP_STRIPE_SIGNATURE='t=1,v1=synthetic')

    def test_stripe_signature_rejected_before_effects(self):
        with patch('applications.order.views.get_secret', return_value='whsec_synthetic'), \
             patch('applications.order.views.stripe.Webhook.construct_event',
                   side_effect=ValueError('bad signature')):
            response = self.client.post(reverse('order_app:webhook_stripe'),
                                        data='{}', content_type='application/json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.item.amount_stock, 3)

    def test_stripe_unpaid_then_async_paid_and_late_failure(self):
        self.assertEqual(self.webhook(self.stripe_event('evt_unpaid', status='unpaid')).status_code, 200)
        self.assertEqual(Product.objects.get(pk=self.item.pk).amount_stock, 3)
        self.assertEqual(self.webhook(self.stripe_event('evt_async', event_type='checkout.session.async_payment_succeeded')).status_code, 200)
        self.assertEqual(self.webhook(self.stripe_event('evt_late', status='unpaid', event_type='checkout.session.async_payment_failed')).status_code, 200)
        self.assertEqual(Product.objects.get(pk=self.item.pk).amount_stock, 2)

    def test_stripe_wrong_order_event_is_rejected(self):
        self.assertEqual(self.webhook(self.stripe_event(order_id=999999)).status_code, 400)
        self.assertEqual(Product.objects.get(pk=self.item.pk).amount_stock, 3)

    def test_stripe_wrong_currency_and_amount_go_to_review(self):
        self.assertEqual(self.webhook(self.stripe_event(amount=900)).status_code, 200)
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, 'Review')
        self.assertEqual(Product.objects.get(pk=self.item.pk).amount_stock, 3)

    def test_stripe_duplicate_webhook_does_not_repeat_effects(self):
        event = self.stripe_event('evt_duplicate')
        self.assertEqual(self.webhook(event).status_code, 200)
        self.assertEqual(self.webhook(event).status_code, 200)
        self.assertEqual(Product.objects.get(pk=self.item.pk).amount_stock, 2)
        self.assertEqual(PaymentEvent.objects.filter(external_event_id='evt_duplicate').count(), 1)

    def test_paypal_completed_order_without_capture_is_rejected(self):
        self.attempt.external_order_id = 'PAYPAL-NO-CAPTURE'
        self.attempt.save(update_fields=['external_order_id'])
        data = {'id': 'PAYPAL-NO-CAPTURE', 'status': 'COMPLETED', 'purchase_units': [{
            'reference_id': str(self.order.pk), 'custom_id': str(self.attempt.pk),
            'invoice_id': f'K303-{self.order.pk}', 'payee': {'merchant_id': 'synthetic'}}]}
        with self.assertRaisesRegex(ValueError, 'no capture evidence'):
            parse_capture(data, self.attempt)

    def test_stripe_create_uses_sdk_16_and_stable_key(self):
        mock_client = Mock()
        mock_client.v1.checkout.sessions.create.return_value = {
            'id': 'cs_synthetic', 'url': 'https://checkout.stripe.com/pay/cs_synthetic',
            'object': 'checkout.session', 'mode': 'payment',
            'client_reference_id': str(self.order.pk),
            'metadata': {'order_id': str(self.order.pk), 'attempt_id': str(self.attempt.pk)},
            'amount_total': 1000, 'currency': 'usd', 'expires_at': 4102444800,
            'livemode': False}
        with patch('applications.order.stripe.get_secret', return_value='sk_test_synthetic'), \
             patch('applications.order.stripe.stripe.StripeClient', return_value=mock_client):
            result = Stripe().create_order(self.order, self.attempt, 'https://example.invalid/return')
        self.assertEqual(result[0], 'cs_synthetic')
        params, kwargs = mock_client.v1.checkout.sessions.create.call_args
        self.assertEqual(params[0]['client_reference_id'], str(self.order.pk))
        self.assertEqual(params[0]['metadata']['attempt_id'], str(self.attempt.pk))
        self.assertEqual(kwargs['options']['idempotency_key'], f'katyshop303-session-{self.attempt.pk}')

    def test_paypal_orders_v2_capture_shape_and_merchant(self):
        self.attempt.provider = 'Paypal'
        self.attempt.merchant_id = 'merchant-synthetic'
        self.attempt.external_order_id = 'PAYPAL-ORDER-1'
        self.attempt.save(update_fields=['provider', 'merchant_id', 'external_order_id'])
        self.order.payment_method = 'Paypal'
        self.order.save(update_fields=['payment_method'])
        data = {'id': 'PAYPAL-ORDER-1', 'status': 'COMPLETED',
                'purchase_units': [{'reference_id': str(self.order.pk),
                                    'custom_id': str(self.attempt.pk),
                                    'invoice_id': f'K303-{self.order.pk}',
                                    'payee': {'merchant_id': 'merchant-synthetic'},
                                    'payments': {'captures': [{
                                        'id': 'CAPTURE-1', 'status': 'COMPLETED',
                                        'amount': {'currency_code': 'USD', 'value': '10.00'}
                                    }]}}]}
        parsed = parse_capture(data, self.attempt)
        self.assertEqual(parsed['outcome'], 'paid')
        self.assertEqual(parsed['currency'], 'USD')
        self.assertEqual(process_verified_payment(
            self.attempt.pk, provider='Paypal', external_order_id='PAYPAL-ORDER-1',
            transaction_id=parsed['transaction_id'], amount=parsed['amount'],
            currency=parsed['currency'], merchant_id=parsed['merchant_id']), 'paid')
        self.assertEqual(Product.objects.get(pk=self.item.pk).amount_stock, 2)
        self.assertEqual(process_verified_payment(
            self.attempt.pk, provider='Paypal', external_order_id='PAYPAL-ORDER-1',
            transaction_id=parsed['transaction_id'], amount=parsed['amount'],
            currency=parsed['currency'], merchant_id=parsed['merchant_id']), 'duplicate')

    def test_paypal_create_contract_uses_stable_request_id_and_snapshot(self):
        self.attempt.provider = 'Paypal'
        self.attempt.save(update_fields=['provider'])
        self.order.payment_method = 'Paypal'
        self.order.save(update_fields=['payment_method'])
        response = Mock(status_code=201)
        response.json.return_value = {
            'id': 'PAYPAL-CREATE-1', 'status': 'CREATED',
            'purchase_units': [{'amount': {'currency_code': 'USD', 'value': '10.00'},
                                'payee': {'merchant_id': 'merchant-synthetic'}}],
            'links': [{'rel': 'payer-action',
                       'href': 'https://www.sandbox.paypal.com/checkoutnow?token=PAYPAL-CREATE-1'}]}
        with synthetic_paypal_secrets(), \
             patch.object(Paypal, '_token', return_value='token-synthetic'), \
             patch('applications.order.paypal.requests.post', return_value=response) as post:
            external_id, url = Paypal().create_order(
                self.order, self.attempt, 'https://example.invalid/return',
                'https://example.invalid/cancel')
        self.assertEqual(external_id, 'PAYPAL-CREATE-1')
        self.assertEqual(url, response.json.return_value['links'][0]['href'])
        self.assertEqual(post.call_args.kwargs['headers']['PayPal-Request-Id'],
                         f'k303-create-{self.attempt.pk}')
        unit = post.call_args.kwargs['json']['purchase_units'][0]
        self.assertEqual(unit['custom_id'], str(self.attempt.pk))
        self.assertEqual(unit['amount']['value'], str(self.order.total))

    def test_paypal_wrong_merchant_requires_review(self):
        self.attempt.provider = 'Paypal'
        self.attempt.merchant_id = 'merchant-synthetic'
        self.attempt.external_order_id = 'PAYPAL-ORDER-2'
        self.attempt.save(update_fields=['provider', 'merchant_id', 'external_order_id'])
        self.order.payment_method = 'Paypal'
        self.order.save(update_fields=['payment_method'])
        self.assertEqual(process_verified_payment(
            self.attempt.pk, provider='Paypal', external_order_id='PAYPAL-ORDER-2',
            transaction_id='CAPTURE-2', amount=Decimal('10.00'), currency='USD',
            merchant_id='other-merchant'), 'review')
        self.assertEqual(Product.objects.get(pk=self.item.pk).amount_stock, 3)

    def test_paypal_get_token_does_not_capture_and_post_requires_csrf(self):
        self.attempt.provider = 'Paypal'
        self.attempt.external_order_id = 'PAYPAL-ORDER-3'
        self.attempt.save(update_fields=['provider', 'external_order_id'])
        self.order.payment_method = 'Paypal'
        self.order.save(update_fields=['payment_method'])
        url = reverse('order_app:capture_paypal_payment', args=[self.attempt.pk])
        self.client.force_login(self.buyer)
        with patch('applications.order.views.Paypal.capture_order') as capture:
            self.assertEqual(self.client.get(url + '?token=PAYPAL-ORDER-3').status_code, 200)
            capture.assert_not_called()
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.buyer)
        self.assertEqual(protected.post(url, {'token': 'PAYPAL-ORDER-3'}).status_code, 403)

    def test_paypal_post_capture_is_not_repeated_after_confirmation(self):
        self.attempt.provider = 'Paypal'
        self.attempt.external_order_id = 'PAYPAL-ORDER-4'
        self.attempt.merchant_id = 'merchant-synthetic'
        self.attempt.save(update_fields=['provider', 'external_order_id', 'merchant_id'])
        self.order.payment_method = 'Paypal'
        self.order.save(update_fields=['payment_method'])
        response_data = {'id': 'PAYPAL-ORDER-4', 'status': 'COMPLETED',
                         'purchase_units': [{'reference_id': str(self.order.pk),
                                             'custom_id': str(self.attempt.pk),
                                             'invoice_id': f'K303-{self.order.pk}',
                                             'payee': {'merchant_id': 'merchant-synthetic'},
                                             'payments': {'captures': [{
                                                 'id': 'CAPTURE-4', 'status': 'COMPLETED',
                                                 'amount': {'currency_code': 'USD',
                                                            'value': '10.00'}}]}}]}
        url = reverse('order_app:capture_paypal_payment', args=[self.attempt.pk])
        self.client.force_login(self.buyer)
        with synthetic_paypal_secrets(), \
             patch('applications.order.views.Paypal.resume_order', return_value=('APPROVED', None)), \
             patch('applications.order.views.Paypal.capture_order', return_value=response_data) as capture:
            self.assertEqual(self.client.post(url, {'token': 'PAYPAL-ORDER-4'}).status_code, 302)
            self.assertEqual(self.client.post(url, {'token': 'PAYPAL-ORDER-4'}).status_code, 302)
        capture.assert_called_once()
        self.assertEqual(Product.objects.get(pk=self.item.pk).amount_stock, 2)


class PaymentConcurrencyTests(TransactionTestCase):
    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create()

    def test_first_cart_is_single_row_with_two_connections(self):
        buyer = make_user('firstcart@example.invalid')
        item = make_product(stock=3)
        barrier = Barrier(2)

        def add(_):
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_backend_pid()')
                    pid = cursor.fetchone()[0]
                request = RequestFactory().post('/add-cart/', {})
                request.user = buyer
                barrier.wait(timeout=10)
                response = AddCartStoreView(request, item.pk, 'cart')
                return pid, response.status_code
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(add, (1, 2)))
        self.assertEqual(len({pid for pid, _ in results}), 2)
        self.assertEqual([status for _, status in results], [200, 200])
        self.assertEqual(Cart.objects.filter(id_user=buyer).count(), 1)
        self.assertEqual(CartItem.objects.get().amount, 2)

    def test_two_buyers_last_unit_one_paid_one_review(self):
        item = make_product(stock=1)
        buyer_a = make_user('buyer-a@example.invalid')
        buyer_b = make_user('buyer-b@example.invalid')
        orders = [prepared(buyer, item) for buyer in (buyer_a, buyer_b)]
        attempts = [order.payment_attempt for order in orders]
        barrier = Barrier(2)

        def confirm(attempt):
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_backend_pid()')
                    pid = cursor.fetchone()[0]
                barrier.wait(timeout=10)
                return pid, pay(attempt)
            finally:
                connection.close()

        with patch('applications.order.payment_service.send_order_to_user'):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(confirm, attempts))
        self.assertEqual(len({pid for pid, _ in results}), 2)
        self.assertEqual(sorted(result for _, result in results), ['paid', 'review'])
        self.assertEqual(Product.objects.get(pk=item.pk).amount_stock, 0)
        self.assertEqual(Order.objects.filter(status='On hold').count(), 1)
        self.assertEqual(Order.objects.filter(status='Review').count(), 1)

    def test_same_payment_two_connections_effects_once(self):
        item = make_product(stock=2)
        buyer = make_user('same-payment@example.invalid')
        attempt = prepared(buyer, item).payment_attempt
        barrier = Barrier(2)

        def confirm(_):
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_backend_pid()')
                    pid = cursor.fetchone()[0]
                barrier.wait(timeout=10)
                return pid, pay(attempt, 'evt_shared')
            finally:
                connection.close()

        with patch('applications.order.payment_service.send_order_to_user'):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(confirm, (1, 2)))
        self.assertEqual(len({pid for pid, _ in results}), 2)
        self.assertEqual(sorted(result for _, result in results), ['duplicate', 'paid'])
        self.assertEqual(Product.objects.get(pk=item.pk).amount_stock, 1)
        self.assertEqual(PaymentEvent.objects.filter(external_event_id='evt_shared').count(), 1)
