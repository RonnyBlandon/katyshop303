"""cart and checkout presentation on disposable PostgreSQL."""
import json
import os
from decimal import Decimal
from unittest.mock import patch

from django.conf import settings
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from applications.cart.models import Cart, CartItem
from applications.order.models import Order, PaymentAttempt
from applications.points.models import PointsSetting, UserPoint
from applications.product.models import Product, ProductImage
from applications.user.models import Country, User


class CartCheckoutPresentationTests(TestCase):
    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create(redemption_rate=35, earning_points_rate=1)
        self.buyer = User.objects.create_user(
            'Synthetic', 'Buyer', 'f10@example.invalid', 'Password123',
            validation_code='ABC123')
        self.buyer.is_active = True
        self.buyer.save(update_fields=['is_active'])
        UserPoint.objects.create(id_user=self.buyer, points=140)
        self.product = Product.objects.create(
            name='Synthetic soap', description='<p>Sample</p>',
            price=Decimal('15.00'), stock=True, amount_stock=3, active=True)
        self.cart = Cart.objects.create(id_user=self.buyer)
        self.cart_url = reverse('cart_app:cart')
        self.checkout_url = reverse('order_app:checkout')

    def add_item(self, count=1):
        return CartItem.objects.create(id_cart=self.cart, product=self.product,
                                       amount=count, subtotal=self.product.price * count)

    def login(self):
        self.client.force_login(self.buyer)

    def test_empty_authenticated_and_guest_cart(self):
        self.assertContains(self.client.get(self.cart_url), 'Your cart is empty')
        self.login()
        self.assertContains(self.client.get(self.cart_url), 'Your cart is empty')
        self.assertContains(self.client.get(self.checkout_url), 'Your cart is empty')

    def test_authenticated_cart_image_totals_and_stock(self):
        self.add_item(2)
        self.login()
        response = self.client.get(self.cart_url)
        self.assertContains(response, 'empty-product.svg')
        self.assertContains(response, 'Synthetic soap')
        self.assertContains(response, '$30.00')
        self.assertContains(response, 'max="3"')
        self.assertContains(response, reverse('order_app:checkout'))
        ProductImage.objects.create(product=self.product, image='product_images/f10-fake.png')
        self.assertContains(self.client.get(self.cart_url), 'f10-fake.png')
        self.product.amount_stock = 1
        self.product.save(update_fields=['amount_stock'])
        invalid = self.client.get(self.cart_url)
        self.assertContains(invalid, 'Quantity exceeds available stock.')
        self.assertContains(invalid, 'Review unavailable items before checkout.')
        self.assertNotContains(invalid, 'href="' + self.checkout_url + '"')
        self.product.active = False
        self.product.save(update_fields=['active'])
        self.assertContains(self.client.get(self.cart_url), 'Product is unavailable.')

    def test_guest_cart_uses_server_prices_and_can_remove(self):
        guest = Client()
        guest.cookies['cart'] = json.dumps({'cart_items': {
            str(self.product.pk): {'amount': 2, 'subtotal': '0.01'}}})
        self.assertContains(guest.get(self.cart_url), '$30.00')
        self.assertEqual(guest.get(reverse('cart_app:delete_cart', args=[self.product.pk])).status_code, 405)
        response = guest.post(reverse('cart_app:delete_cart', args=[self.product.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(json.loads(response.cookies['cart'].value)['cart_items'], {})

    def test_guest_cart_discards_unavailable_items(self):
        guest = Client()
        guest.cookies['cart'] = json.dumps({'cart_items': {
            str(self.product.pk): {'amount': 1}}})
        self.product.active = False
        self.product.save(update_fields=['active'])
        self.assertContains(guest.get(self.cart_url), 'Your cart is empty')

    def test_quantity_errors_and_csrf(self):
        self.add_item(3)
        self.login()
        increase = reverse('cart_app:add_cart', args=[self.product.pk])
        response = self.client.post(increase)
        self.assertEqual(response.status_code, 400)
        self.assertIn('Quantity exceeds available stock.', response.json()['error'])
        self.assertEqual(CartItem.objects.get(id_cart=self.cart).amount, 3)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.buyer)
        self.assertEqual(csrf_client.post(increase).status_code, 403)
        self.assertEqual(self.client.get(increase).status_code, 405)

    def test_points_are_repriced_by_server_and_can_be_removed(self):
        self.add_item(2)
        self.login()
        response = self.client.post(reverse('points_app:redeem_points', args=[70]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['discount'], '2.00')
        self.assertEqual(response.json()['total'], '28.00')
        self.assertContains(self.client.get(self.checkout_url), '$28.00')
        self.assertContains(self.client.get(self.checkout_url), '70')
        self.assertEqual(self.client.post(reverse('points_app:redeem_points', args=[200])).status_code, 400)
        self.assertEqual(self.client.post(reverse('points_app:redeem_points', args=[0])).status_code, 400)
        response = self.client.post(reverse('points_app:remove_discount_checkout'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['total'], '30.00')
        self.cart.refresh_from_db()
        self.assertEqual(self.cart.points_to_redeem, 0)
        self.assertContains(self.client.get(self.checkout_url), '$30.00')

    def test_checkout_labels_errors_terms_and_methods(self):
        self.add_item()
        self.login()
        page = self.client.get(self.checkout_url)
        self.assertContains(page, 'for="id_name"')
        self.assertContains(page, 'for="select-country"')
        self.assertContains(page, 'for="id_terms_and_conditions"')
        self.assertContains(page, 'name="payment_method"', count=1)
        key = self.client.session['checkout_key']
        invalid = self.client.post(self.checkout_url, {
            'checkout_key': key, 'name': '', 'last_name': '',
            'payment_method': 'Paypal'})
        self.assertEqual(invalid.status_code, 200)
        self.assertContains(invalid, 'aria-invalid="true"')
        self.assertContains(invalid, 'This field is required.')
        self.assertFalse(Order.objects.exists())

    def test_checkout_requires_terms_and_csrf(self):
        self.add_item()
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.buyer)
        page = browser.get(self.checkout_url)
        self.assertEqual(page.status_code, 200)
        data = {'checkout_key': browser.session['checkout_key'],
                'name': 'Synthetic', 'last_name': 'Buyer',
                'country': 'Puerto Rico', 'state': '', 'city': 'San Juan',
                'address_1': 'Fictional Street', 'postal_code': '00901',
                'payment_method': 'Paypal'}
        self.assertEqual(browser.post(self.checkout_url, data).status_code, 403)
        response = browser.post(self.checkout_url, data,
                                HTTP_X_CSRFTOKEN=browser.cookies['csrftoken'].value)
        self.assertEqual(response.status_code, 200)
        self.assertIn('terms_and_conditions', response.context['form'].errors)
        self.assertFalse(Order.objects.exists())
        data['terms_and_conditions'] = 'on'
        with patch('applications.order.views._start_payment', return_value='/synthetic-payment/'):
            corrected = browser.post(self.checkout_url, data,
                                     HTTP_X_CSRFTOKEN=browser.cookies['csrftoken'].value)
        self.assertEqual(corrected.status_code, 302)
        self.assertEqual(corrected['Location'], '/synthetic-payment/')

    def checkout_with_simulated_provider(self, method):
        self.add_item()
        self.login()
        self.client.get(self.checkout_url)
        data = {'checkout_key': self.client.session['checkout_key'],
                'name': 'Synthetic', 'last_name': 'Buyer',
                'country': 'Puerto Rico', 'state': '', 'city': 'San Juan',
                'address_1': 'Fictional Street', 'address_2': '',
                'postal_code': '00901', 'additional_info': '',
                'payment_method': method, 'terms_and_conditions': 'on'}
        with patch('applications.order.views._start_payment', return_value='/synthetic-payment/') as start:
            response = self.client.post(self.checkout_url, data)
        self.assertEqual(response.status_code, 302,
                         response.context['form'].errors if response.context else None)
        self.assertEqual(response['Location'], '/synthetic-payment/')
        self.assertEqual(start.call_count, 1)
        self.assertTrue(PaymentAttempt.objects.filter(provider=method).exists())

    def test_checkout_simulated_paypal_preserves_provider(self):
        self.checkout_with_simulated_provider('Paypal')


    def test_spanish_cart_and_checkout(self):
        self.add_item()
        self.login()
        cart = self.client.get(self.cart_url, HTTP_ACCEPT_LANGUAGE='es')
        self.assertContains(cart, '<html lang="es">')
        self.assertContains(cart, 'Tu carrito')
        checkout = self.client.get(self.checkout_url, HTTP_ACCEPT_LANGUAGE='es')
        self.assertContains(checkout, '<html lang="es">')
        self.assertContains(checkout, 'Finalizar compra')
        self.assertContains(checkout, 'Elige un país')
