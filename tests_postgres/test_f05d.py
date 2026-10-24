"""F-05D identity and financial traceability on isolated PostgreSQL."""

from decimal import Decimal
from unittest.mock import Mock, patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.contrib import admin
from django.test import TestCase
from django.urls import reverse

from applications.cart.models import Cart, CartItem
from applications.order.checkout_service import prepare_order
from applications.order.models import Order, PaymentAttempt, PaymentEvent
from applications.order.payment_service import process_verified_payment, renew_attempt
from applications.order.paypal import Paypal, parse_capture
from applications.points.models import PointsSetting, UserPoint
from applications.product.models import Product
from applications.user.models import Country
from tests_postgres.test_f05b import address, make_product, make_user, pay


class CheckoutSnapshotTests(TestCase):
    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create(redemption_rate=35)
        self.buyer = make_user('f05d-checkout@example.invalid')
        UserPoint.objects.create(id_user=self.buyer, points=100)
        self.product = make_product(stock=5)
        self.cart = Cart.objects.create(id_user=self.buyer, points_to_redeem=35)
        self.item = CartItem.objects.create(id_cart=self.cart, product=self.product,
                                            amount=1, subtotal=Decimal('10.00'))
        self.key = uuid4()
        self.order = prepare_order(self.buyer, address(), 'Stripe', self.key)

    def test_identical_retry_reuses_order_and_attempt(self):
        repeated = prepare_order(self.buyer, address(), 'Stripe', self.key)
        self.assertEqual(repeated.pk, self.order.pk)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(PaymentAttempt.objects.count(), 1)

    def test_changed_address_or_method_rejected(self):
        changed = {**address(), 'address_1': 'Different fictional street'}
        for shipment, method in ((changed, 'Stripe'), (address(), 'Paypal')):
            with self.subTest(method=method, shipment=shipment), self.assertRaisesRegex(
                    ValidationError, 'Checkout details changed'):
                prepare_order(self.buyer, shipment, method, self.key)
        self.assertEqual(Order.objects.count(), 1)

    def test_changed_quantity_product_price_or_discount_rejected(self):
        cases = [
            (self.item, 'amount', 2),
            (self.item, 'product', make_product(stock=5)),
            (self.product, 'price', Decimal('12.00')),
            (self.cart, 'points_to_redeem', 0),
            (self.cart, 'discount', Decimal('0.00')),
        ]
        for obj, field, changed in cases:
            original = getattr(obj, field)
            setattr(obj, field, changed)
            obj.save(update_fields=[field])
            with self.subTest(field=field), self.assertRaises(ValidationError):
                prepare_order(self.buyer, address(), 'Stripe', self.key)
            setattr(obj, field, original)
            obj.save(update_fields=[field])
        self.assertEqual(Order.objects.count(), 1)

    def test_foreign_buyer_key_rejected(self):
        other = make_user('f05d-other@example.invalid')
        with self.assertRaisesRegex(ValidationError, 'another buyer'):
            prepare_order(other, address(), 'Stripe', self.key)

    def test_paid_response_replay_with_cleared_cart_is_safe(self):
        self.assertEqual(pay(self.order.payment_attempt, 'evt-f05d-paid'), 'paid')
        replay = prepare_order(self.buyer, address(), 'Stripe', self.key)
        self.assertEqual(replay.pk, self.order.pk)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(Product.objects.get(pk=self.product.pk).amount_stock, 4)

    def test_post_detects_cart_change_after_get(self):
        self.client.force_login(self.buyer)
        self.client.get(reverse('order_app:checkout'))
        key = self.client.session['checkout_key']
        self.item.amount = 2
        self.item.save(update_fields=['amount'])
        payload = {**address(), 'state': '', 'payment_method': 'Stripe',
                   'terms_and_conditions': 'True', 'checkout_key': key}
        with patch('applications.order.views._start_payment') as start:
            response = self.client.post(reverse('order_app:checkout'), payload)
        self.assertEqual(response.status_code, 200)
        start.assert_not_called()


class PaypalInvoiceTests(TestCase):
    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create()
        self.buyer = make_user('f05d-paypal@example.invalid')
        self.product = make_product(stock=5)
        cart = Cart.objects.create(id_user=self.buyer)
        CartItem.objects.create(id_cart=cart, product=self.product, amount=1,
                                subtotal=Decimal('10.00'))
        self.order = prepare_order(self.buyer, address(), 'Paypal')

    def test_invoice_unique_per_attempt_stable_on_retry_and_old_identity_preserved(self):
        first = self.order.payment_attempt
        response = Mock(status_code=201)
        response.json.return_value = {
            'id': 'PAYPAL-SYNTHETIC', 'status': 'CREATED',
            'purchase_units': [{'amount': {'currency_code': 'USD', 'value': '10.00'},
                                'payee': {'merchant_id': 'merchant-synthetic'}}],
            'links': [{'rel': 'approve', 'href':
                       'https://www.sandbox.paypal.com/checkoutnow?token=synthetic'}]}
        with patch.dict('os.environ', {'KATYSHOP303_PAYPAL_SANDBOX_MERCHANT_ID': 'merchant-synthetic'}), \
             patch.object(Paypal, '_token', return_value='synthetic'), \
             patch('applications.order.paypal.requests.post', return_value=response) as post:
            provider = Paypal()
            provider.create_order(self.order, first, 'https://example.invalid/return',
                                  'https://example.invalid/cancel')
            invoice = post.call_args.kwargs['json']['purchase_units'][0]['invoice_id']
            provider.create_order(self.order, first, 'https://example.invalid/return',
                                  'https://example.invalid/cancel')
            self.assertEqual(post.call_args.kwargs['json']['purchase_units'][0]['invoice_id'], invoice)
            self.assertEqual(post.call_args.kwargs['headers']['PayPal-Request-Id'],
                             f'k303-create-{first.pk}')
            first.refresh_from_db()
            self.assertEqual(first.paypal_invoice_id, invoice)
            self.assertLessEqual(len(invoice), 127)
            first.status = 'Cancelled'
            first.external_order_id = 'PAYPAL-OLD'
            first.save(update_fields=['status', 'external_order_id'])
            second = renew_attempt(first.pk)
            provider.create_order(self.order, second, 'https://example.invalid/return',
                                  'https://example.invalid/cancel')
            second_invoice = post.call_args.kwargs['json']['purchase_units'][0]['invoice_id']
            self.assertNotEqual(second_invoice, invoice)
            self.assertEqual(first.external_order_id, 'PAYPAL-OLD')
            self.assertEqual(second_invoice, f'K303-{self.order.pk}-{second.pk.hex}')

    def test_new_and_legacy_capture_identity_validation(self):
        attempt = self.order.payment_attempt
        attempt.external_order_id = 'PAYPAL-OLD'
        attempt.save(update_fields=['external_order_id'])
        data = {'id': 'PAYPAL-OLD', 'status': 'CREATED', 'purchase_units': [{
            'reference_id': str(self.order.pk), 'custom_id': str(attempt.pk),
            'invoice_id': f'K303-{self.order.pk}'}]}
        self.assertEqual(parse_capture(data, attempt)['outcome'], 'pending')
        attempt.paypal_invoice_id = f'K303-{self.order.pk}-{attempt.pk.hex}'
        attempt.save(update_fields=['paypal_invoice_id'])
        with self.assertRaisesRegex(ValueError, 'another local order'):
            parse_capture(data, attempt)
        data['purchase_units'][0]['invoice_id'] = attempt.paypal_invoice_id
        self.assertEqual(parse_capture(data, attempt)['outcome'], 'pending')

    def test_resume_validates_new_invoice_and_rejects_legacy_value(self):
        attempt = self.order.payment_attempt
        attempt.external_order_id = 'PAYPAL-NEW'
        attempt.merchant_id = 'merchant-synthetic'
        attempt.paypal_invoice_id = f'K303-{self.order.pk}-{attempt.pk.hex}'
        attempt.save(update_fields=['external_order_id', 'merchant_id', 'paypal_invoice_id'])
        data = {'id': 'PAYPAL-NEW', 'status': 'CREATED', 'purchase_units': [{
            'reference_id': str(self.order.pk), 'custom_id': str(attempt.pk),
            'invoice_id': attempt.paypal_invoice_id,
            'amount': {'currency_code': 'USD', 'value': str(self.order.total)},
            'payee': {'merchant_id': 'merchant-synthetic'}}],
            'links': [{'rel': 'approve', 'href':
                       'https://www.sandbox.paypal.com/checkoutnow?token=synthetic'}]}
        with patch.dict('os.environ', {'KATYSHOP303_PAYPAL_SANDBOX_MERCHANT_ID': 'merchant-synthetic'}), \
             patch.object(Paypal, '_token', return_value='synthetic'), \
             patch('applications.order.paypal.requests.get') as provider_get:
            provider_get.return_value.json.return_value = data
            provider = Paypal()
            self.assertEqual(provider.resume_order(attempt)[0], 'CREATED')
            data['purchase_units'][0]['invoice_id'] = f'K303-{self.order.pk}'
            with self.assertRaisesRegex(ValueError, 'snapshot'):
                provider.resume_order(attempt)


class ConflictingCaptureTests(TestCase):
    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create()
        self.buyer = make_user('f05d-conflict@example.invalid')
        self.product = make_product(stock=3)
        cart = Cart.objects.create(id_user=self.buyer)
        CartItem.objects.create(id_cart=cart, product=self.product, amount=1,
                                subtotal=Decimal('10.00'))
        self.order = prepare_order(self.buyer, address(), 'Stripe')
        self.attempt = self.order.payment_attempt

    def test_second_capture_keeps_original_and_records_evidence_once(self):
        self.assertEqual(pay(self.attempt, 'evt-original'), 'paid')
        self.attempt.refresh_from_db()
        original = self.attempt.transaction_id
        values = {'provider': 'Stripe', 'external_order_id': self.attempt.external_order_id,
                  'transaction_id': 'txn-second-synthetic', 'amount': Decimal('11.00'),
                  'currency': 'EUR', 'external_event_id': 'evt-second', 'outcome': 'paid'}
        self.assertEqual(process_verified_payment(self.attempt.pk, **values), 'review')
        self.assertEqual(process_verified_payment(self.attempt.pk, **values), 'duplicate')
        self.attempt.refresh_from_db()
        self.order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(self.attempt.transaction_id, original)
        self.assertEqual(self.order.transaction_id, original)
        self.assertEqual(self.attempt.status, 'Paid')
        self.assertEqual(self.order.status, 'On hold')
        self.assertEqual(self.product.amount_stock, 2)
        event = PaymentEvent.objects.get(external_event_id='evt-second')
        self.assertEqual((event.provider, event.attempt_id, event.transaction_id,
                          event.amount, event.currency),
                         ('Stripe', self.attempt.pk, 'txn-second-synthetic', '11.00', 'EUR'))
        self.assertTrue(event.review_reason)
        inline = admin.site._registry[PaymentAttempt].inlines[0]
        self.assertIn('transaction_id', inline.readonly_fields)
        self.assertIn('review_reason', inline.readonly_fields)

    def test_paypal_without_event_id_is_deduplicated_by_capture_id(self):
        self.attempt.provider = 'Paypal'
        self.attempt.merchant_id = 'merchant-synthetic'
        self.attempt.save(update_fields=['provider', 'merchant_id'])
        self.order.payment_method = 'Paypal'
        self.order.save(update_fields=['payment_method'])
        self.assertEqual(pay(self.attempt), 'paid')
        self.attempt.refresh_from_db()
        values = {'provider': 'Paypal', 'external_order_id': self.attempt.external_order_id,
                  'transaction_id': 'CAPTURE-SECOND', 'amount': Decimal('10.00'),
                  'currency': 'USD', 'merchant_id': 'merchant-synthetic'}
        self.assertEqual(process_verified_payment(self.attempt.pk, **values), 'review')
        self.assertEqual(process_verified_payment(self.attempt.pk, **values), 'duplicate')
        self.assertEqual(PaymentEvent.objects.filter(attempt=self.attempt,
                                                     transaction_id='CAPTURE-SECOND').count(), 1)
