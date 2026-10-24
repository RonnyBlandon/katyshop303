"""F-05A checks on the exclusive PostgreSQL test database."""
import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import close_old_connections, connection
from django.test import Client, RequestFactory, TestCase, TransactionTestCase
from django.urls import reverse

from applications.cart.integrity import merge_guest_cart
from applications.cart.models import Cart, CartItem
from applications.cart.views import AddCartStoreView
from applications.order.checkout_service import prepare_order
from applications.order.models import Order, OrderItem
from applications.points.models import PointsSetting, UserPoint
from applications.points.views import PointsView
from applications.product.models import Product
from applications.user.models import Country, User


def user(email='buyer@example.invalid'):
    customer = User.objects.create_user('Buyer', 'Test', email, 'Password123',
                                        validation_code='ABC123')
    customer.is_active = True
    customer.save(update_fields=['is_active'])
    return customer


def product(name='Soap', price='12.34', stock=3, active=True):
    return Product.objects.create(name=name, description='<p>Fictional</p>',
                                  price=Decimal(price), stock=True,
                                  amount_stock=stock, active=active)


class CartAndCheckoutTests(TestCase):
    def setUp(self):
        self.user = user()
        self.product = product()
        self.cart = Cart.objects.create(id_user=self.user)
        self.country = Country.objects.create(name='Puerto Rico')
        self.settings = PointsSetting.objects.create(redemption_rate=35, earning_points_rate=1)
        self.balance = UserPoint.objects.create(id_user=self.user, points=1000)
        self.address = {'name': 'Buyer', 'last_name': 'Test', 'country': 'Puerto Rico',
                        'state': None, 'city': 'San Juan', 'address_1': 'Fictional Street',
                        'address_2': '', 'postal_code': '00901'}

    def add(self, quantity='1', product_id=None):
        return self.client.post(reverse('cart_app:add_cart_product',
                                args=[product_id or self.product.pk]),
                                {'quantity-product': quantity})

    def test_get_mutations_rejected_and_csrf_enforced(self):
        self.client.force_login(self.user)
        names = [('cart_app:add_cart_product', [self.product.pk]),
                 ('cart_app:add_cart_store', [self.product.pk]),
                 ('cart_app:add_cart', [self.product.pk]),
                 ('cart_app:subtract_cart', [self.product.pk]),
                 ('cart_app:delete_cart', [self.product.pk]),
                 ('cart_app:delete_mini_cart', [self.product.pk]),
                 ('points_app:redeem_points', [35]),
                 ('points_app:remove_discount_cart', []),
                 ('points_app:remove_discount_checkout', [])]
        for name, args in names:
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 405)
        self.assertEqual(self.cart.cart_items.count(), 0)
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.user)
        self.assertEqual(protected.post(reverse('cart_app:add_cart',
                                               args=[self.product.pk])).status_code, 403)
        self.assertEqual(protected.post(reverse('points_app:redeem_points',
                                               args=[35])).status_code, 403)

    def test_quantities_stock_and_missing_or_inactive_products(self):
        self.client.force_login(self.user)
        for quantity in ('0', '-1', '4', '1.5', 'bad'):
            with self.subTest(quantity=quantity):
                self.assertIn(self.add(quantity).status_code, (302, 400))
                self.assertEqual(self.cart.cart_items.count(), 0)
        self.assertEqual(self.add('1', product_id=999999).status_code, 302)
        inactive = product('Inactive', active=False)
        self.assertEqual(self.add('1', product_id=inactive.pk).status_code, 302)
        self.assertEqual(self.cart.cart_items.count(), 0)
        self.add('2')
        self.assertEqual(self.cart.cart_items.get().amount, 2)
        self.add('2')
        self.assertEqual(self.cart.cart_items.get().amount, 2)

    def test_guest_cookie_is_repriced_and_invalid_entries_discarded(self):
        self.client.cookies['cart'] = json.dumps({'subtotal': '-9999',
            'cart_items': {str(self.product.pk): {'amount': 999, 'accumulated': '-999'},
                           '999999': {'amount': 1}, 'bad': {'amount': -3}}})
        response = self.client.get(reverse('cart_app:cart'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '37.02')
        self.assertNotContains(response, '-9999')
        self.assertEqual(self.client.post(reverse('cart_app:add_cart',
                          args=[self.product.pk])).status_code, 400)

    def test_guest_merge_combines_and_caps_existing_cart(self):
        CartItem.objects.create(id_cart=self.cart, product=self.product, amount=2,
                                subtotal=Decimal('24.68'))
        merged = merge_guest_cart(self.user, json.dumps({'cart_items': {
            str(self.product.pk): {'amount': 2, 'accumulated': '0'}}}))
        self.assertEqual(merged.cart_items.get().amount, 3)
        self.assertEqual(merged.subtotal, Decimal('37.02'))
        self.assertEqual(merged.cart_items.count(), 1)

    def test_duplicate_cart_rows_rejected_at_checkout(self):
        for _ in range(2):
            CartItem.objects.create(id_cart=self.cart, product=self.product, amount=1,
                                    subtotal=Decimal('12.34'))
        with self.assertRaisesMessage(ValidationError, 'duplicate'):
            prepare_order(self.user, self.address, 'Paypal')
        self.assertEqual(Order.objects.count(), 0)

    def test_reprices_and_preserves_product_identity_with_equal_names(self):
        second = product(name='Soap', price='7.12')
        CartItem.objects.create(id_cart=self.cart, product=self.product, amount=1,
                                subtotal=Decimal('0.01'))
        CartItem.objects.create(id_cart=self.cart, product=second, amount=1,
                                subtotal=Decimal('0.01'))
        self.product.price = Decimal('14.20')
        self.product.save(update_fields=['price'])
        order = prepare_order(self.user, self.address, 'Paypal')
        self.assertEqual(order.subtotal, Decimal('21.32'))
        self.assertEqual(order.total, Decimal('21.32'))
        self.assertEqual(set(order.order_items.values_list('product_id', flat=True)),
                         {self.product.pk, second.pk})
        self.assertEqual(sorted(order.order_items.values_list('unit_price', flat=True)),
                         [Decimal('7.12'), Decimal('14.20')])
        old = OrderItem.objects.create(id_order=order, product_name='Historic',
                                       amount=1, unit_price=Decimal('1.00'),
                                       subtotal=Decimal('1.00'))
        self.assertIsNone(old.product_id)

    def test_stock_change_and_atomic_rollback(self):
        CartItem.objects.create(id_cart=self.cart, product=self.product, amount=2,
                                subtotal=Decimal('24.68'))
        self.product.amount_stock = 1
        self.product.save(update_fields=['amount_stock'])
        with self.assertRaises(ValidationError):
            prepare_order(self.user, self.address, 'Paypal')
        self.assertEqual(Order.objects.count(), 0)
        self.product.amount_stock = 3
        self.product.save(update_fields=['amount_stock'])
        with patch('applications.order.checkout_service.OrderItem.objects.bulk_create',
                   side_effect=RuntimeError('Synthetic insertion failure')):
            with self.assertRaises(RuntimeError):
                prepare_order(self.user, self.address, 'Paypal')
        self.assertEqual(Order.objects.count(), 0)

    def test_points_caps_and_decimal_snapshot(self):
        CartItem.objects.create(id_cart=self.cart, product=self.product, amount=1,
                                subtotal=Decimal('12.34'))
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(reverse('points_app:redeem_points',
                         args=[1001])).status_code, 400)
        self.assertEqual(self.client.post(reverse('points_app:redeem_points',
                         args=[1000])).status_code, 200)
        self.cart.refresh_from_db()
        self.assertEqual(self.cart.discount, Decimal('7.34'))
        self.assertEqual(self.cart.total, Decimal('5.00'))
        self.assertLessEqual(self.cart.points_to_redeem, self.balance.points)
        order = prepare_order(self.user, self.address, 'Stripe')
        self.assertEqual(order.discount, Decimal('7.34'))
        self.assertEqual(order.total, Decimal('5.00'))
        self.balance.refresh_from_db()
        self.assertEqual(self.balance.points, 1000)

    def test_invalid_rate_and_missing_balance(self):
        CartItem.objects.create(id_cart=self.cart, product=self.product, amount=1,
                                subtotal=Decimal('12.34'))
        self.client.force_login(self.user)
        self.settings.redemption_rate = 0
        self.settings.save(update_fields=['redemption_rate'])
        self.assertEqual(self.client.post(reverse('points_app:redeem_points',
                         args=[35])).status_code, 400)
        self.balance.delete()
        self.assertEqual(self.client.post(reverse('points_app:redeem_points',
                         args=[35])).status_code, 400)

    def test_duplicate_points_settings_are_rejected(self):
        CartItem.objects.create(id_cart=self.cart, product=self.product, amount=1,
                                subtotal=Decimal('12.34'))
        PointsSetting.objects.create(redemption_rate=70)
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(reverse('points_app:redeem_points',
                         args=[35])).status_code, 400)

    def test_untrusted_redirect_is_rejected(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('cart_app:add_cart_store',
                                    args=[self.product.pk]),
                                    {'next': 'https://example.invalid/phishing'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], reverse('cart_app:cart'))

    def test_no_provider_call_on_invalid_checkout_and_uncertain_provider_retains_order(self):
        self.client.force_login(self.user)
        self.client.get(reverse('order_app:checkout'))
        data = dict(self.address, state='', payment_method='Paypal',
                    terms_and_conditions='True',
                    checkout_key=self.client.session['checkout_key'])
        with patch('applications.order.views.Paypal.create_order') as provider:
            response = self.client.post(reverse('order_app:checkout'), data)
            self.assertEqual(response.status_code, 200)
            provider.assert_not_called()
        CartItem.objects.create(id_cart=self.cart, product=self.product, amount=1,
                                subtotal=Decimal('12.34'))
        with patch('applications.order.views.Paypal.create_order', return_value=None):
            response = self.client.post(reverse('order_app:checkout'), data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(Order.objects.get().status, 'Pending')
        self.assertEqual(Order.objects.get().payment_attempt.status, 'Pending')
        self.assertEqual(Order.objects.get().order_items.count(), 1)


class CartConcurrencyTests(TransactionTestCase):
    def test_two_postgres_connections_serialize_last_unit(self):
        customer = user('concurrent@example.invalid')
        item = product(stock=1)
        Cart.objects.create(id_user=customer)
        barrier = Barrier(2)

        def attempt():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_backend_pid()')
                    pid = cursor.fetchone()[0]
                request = RequestFactory().post('/add-cart/', {})
                request.user = customer
                barrier.wait(timeout=10)
                response = AddCartStoreView(request, item.pk, 'cart')
                return pid, response.status_code
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: attempt(), range(2)))
        self.assertEqual(len({pid for pid, _ in results}), 2)
        self.assertEqual(sorted(status for _, status in results), [200, 400])
        self.assertEqual(CartItem.objects.get().amount, 1)

    def test_concurrent_redemptions_leave_one_consistent_discount(self):
        customer = user('points-concurrent@example.invalid')
        item = product(price='20.00')
        cart = Cart.objects.create(id_user=customer)
        CartItem.objects.create(id_cart=cart, product=item, amount=1,
                                subtotal=Decimal('20.00'))
        PointsSetting.objects.create(redemption_rate=35)
        UserPoint.objects.create(id_user=customer, points=100)
        barrier = Barrier(2)

        def redeem(points):
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_backend_pid()')
                    pid = cursor.fetchone()[0]
                request = RequestFactory().post('/redeem-points/', {})
                request.user = customer
                barrier.wait(timeout=10)
                response = PointsView.as_view()(request, points=points)
                return pid, response.status_code
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(redeem, (35, 70)))
        self.assertEqual(len({pid for pid, _ in results}), 2)
        self.assertEqual([status for _, status in results], [200, 200])
        cart.refresh_from_db()
        self.assertIn((cart.discount, cart.points_to_redeem),
                      [(Decimal('1.00'), 35), (Decimal('2.00'), 70)])
        self.assertEqual(cart.total, cart.subtotal - cart.discount)
