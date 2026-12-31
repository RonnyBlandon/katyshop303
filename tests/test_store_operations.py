"""Cross-application regressions found by the F-16 closing audit."""
from decimal import Decimal
from unittest.mock import patch

from django.conf import settings
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db import connection, DataError, transaction
from django.forms import modelform_factory
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import override

from applications.cart.integrity import apply_discount
from applications.cart.models import Cart, CartItem
from applications.order.checkout_service import prepare_order
from applications.order.forms import CheckoutForm
from applications.order.models import Order, ShippingCompany, Tracking
from applications.order.payment_service import process_verified_payment
from applications.points.models import PointsSetting, UserPoint
from applications.product.admin import ProductAdmin
from applications.product.models import Product, Category
from applications.user.models import Country, User


if settings.SETTINGS_MODULE != 'katyshop303.settings.postgres_test' or connection.vendor != 'postgresql':
    raise RuntimeError('F-16 requires the isolated PostgreSQL 18.7 settings and runner.')


class CrossApplicationAuditTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('Synthetic', 'Buyer', 'f16@example.invalid',
                                            'SyntheticPassword123', validation_code='ABC123')
        self.user.is_active = True
        self.user.save(update_fields=['is_active'])
        self.country = Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create(earning_points_rate=1, redemption_rate=35)
        UserPoint.objects.create(id_user=self.user, points=350)
        self.product = Product.objects.create(name='Synthetic product', description='<p>Fixture</p>',
                                             price=Decimal('12.00'), stock=True, amount_stock=10, active=True)
        self.cart = Cart.objects.create(id_user=self.user)
        self.item = CartItem.objects.create(id_cart=self.cart, product=self.product,
                                            amount=2, subtotal=Decimal('24.00'))
        apply_discount(self.cart, requested_points=350)
        self.shipment = dict(name='Synthetic', last_name='Buyer', country=self.country.name,
                             state='', city='Synthetic City', address_1='Synthetic Street',
                             address_2='', postal_code='00901', terms_and_conditions=True,
                             payment_method='Paypal')

    def change_price(self, price):
        form_class = modelform_factory(Product, fields=('price',))
        form = form_class({'price': price}, instance=Product.objects.get(pk=self.product.pk))
        self.assertTrue(form.is_valid(), form.errors)
        ProductAdmin(Product, admin.site).save_model(None, form.instance, form, True)
        self.cart.refresh_from_db()
        self.item.refresh_from_db()

    def test_admin_price_increase_reprices_item_discount_and_checkout_snapshot(self):
        self.change_price('20.00')
        self.assertEqual(self.item.subtotal, Decimal('40.00'))
        self.assertEqual((self.cart.subtotal, self.cart.discount, self.cart.total),
                         (Decimal('40.00'), Decimal('10.00'), Decimal('30.00')))
        order = prepare_order(self.user, self.shipment, 'Paypal')
        self.assertEqual(order.total, self.cart.total)
        self.assertEqual(order.order_items.get().unit_price, Decimal('20.00'))

    def test_admin_price_decrease_recaps_discount_at_minimum_total(self):
        self.change_price('4.00')
        self.assertEqual(self.item.subtotal, Decimal('8.00'))
        self.assertEqual((self.cart.subtotal, self.cart.discount, self.cart.total,
                          self.cart.points_to_redeem),
                         (Decimal('8.00'), Decimal('3.00'), Decimal('5.00'), 105))

    def test_checkout_rejects_full_name_exceeding_persisted_address_capacity(self):
        form = CheckoutForm({**self.shipment, 'name': 'N' * 40, 'last_name': 'L' * 40})
        self.assertFalse(form.is_valid())
        self.assertIn('last_name', form.errors)

    def test_full_name_error_uses_the_selected_language(self):
        for language, fragment in [('en', 'at most 60 characters'), ('es', '60 caracteres (tiene 81)')]:
            with self.subTest(language=language), override(language):
                form = CheckoutForm({**self.shipment, 'name': 'N' * 40, 'last_name': 'L' * 40})
                self.assertFalse(form.is_valid())
                self.assertIn(fragment, str(form.errors['last_name']))

    def test_checkout_post_rejects_oversized_name_without_order_or_provider_call(self):
        self.client.force_login(self.user)
        url = reverse('order_app:checkout')
        response = self.client.get(url)
        with patch('applications.order.views._start_payment') as provider:
            response = self.client.post(url, {**self.shipment,
                'name': 'N' * 41, 'last_name': 'Buyer',
                'checkout_key': response.context['checkout_key']})
        self.assertEqual(response.status_code, 200)
        self.assertIn('name', response.context['form'].errors)
        self.assertFalse(Order.objects.exists())
        provider.assert_not_called()

    def test_service_rejects_long_recipient_before_database_error_and_accepts_boundary(self):
        with self.assertRaises(ValidationError):
            prepare_order(self.user, {**self.shipment, 'name': 'N' * 40, 'last_name': 'L' * 40}, 'Paypal')
        self.assertFalse(Order.objects.exists())
        form = CheckoutForm({**self.shipment, 'name': 'N' * 30, 'last_name': 'L' * 29})
        self.assertTrue(form.is_valid(), form.errors)
        order = prepare_order(self.user, form.cleaned_data, 'Paypal')
        self.assertEqual(len(order.order_address.get().name), 60)

    def tracking(self, order, link=''):
        carrier = ShippingCompany.objects.create(name='Synthetic carrier', tracking_link='https://carrier.invalid/')
        return Tracking.objects.create(id_order=order, shipping_company=carrier, tracking='F16',
                                       shipping_date=timezone.localdate(), tracking_link=link)

    def test_tracking_on_pending_order_does_not_skip_paid_fulfillment(self):
        order = prepare_order(self.user, self.shipment, 'Paypal')
        self.tracking(order)
        order.refresh_from_db()
        self.assertEqual(order.status, 'Pending')
        attempt = order.payment_attempt
        attempt.merchant_id = 'merchant-synthetic'
        attempt.save(update_fields=['merchant_id'])
        result = process_verified_payment(attempt.pk, provider='Paypal', merchant_id='merchant-synthetic',
            external_order_id='cs_test_f16', transaction_id='pi_f16', amount=order.total,
            currency='USD', external_event_id='evt_f16')
        self.assertEqual(result, 'paid')
        self.product.refresh_from_db()
        self.assertEqual(self.product.amount_stock, 8)
        self.user.user_points.refresh_from_db()
        self.assertEqual(self.user.user_points.points, 14)

    def test_explicit_tracking_link_marks_paid_order_shipped(self):
        order = Order.objects.create(created=timezone.now(), status='On hold', id_user=self.user,
                                     subtotal=12, total=12)
        tracking = self.tracking(order, 'https://carrier.invalid/custom/F16')
        order.refresh_from_db()
        self.assertEqual(order.status, 'Shipped')
        self.assertEqual(tracking.tracking_link, 'https://carrier.invalid/custom/F16')

    def test_tracking_does_not_overwrite_refund_or_review(self):
        order = Order.objects.create(created=timezone.now(), status='Refunded', id_user=self.user,
                                     subtotal=12, total=12)
        tracking = self.tracking(order)
        order.refresh_from_db()
        self.assertEqual(order.status, 'Refunded')
        order.status = 'Review'
        order.save(update_fields=['status'])
        tracking.tracking_link = ''
        tracking.save()
        order.refresh_from_db()
        self.assertEqual(order.status, 'Review')

    def test_failed_tracking_insert_keeps_paid_order_on_hold(self):
        order = Order.objects.create(created=timezone.now(), status='On hold', id_user=self.user,
                                     subtotal=12, total=12)
        with self.assertRaises(DataError), transaction.atomic():
            self.tracking(order, 'https://carrier.invalid/' + 'x' * 201)
        order.refresh_from_db()
        self.assertEqual(order.status, 'On hold')
        self.assertFalse(order.order_tracking.exists())

    def admin_price_post(self):
        self.user.is_staff = self.user.is_superuser = True
        self.user.save(update_fields=['is_staff', 'is_superuser'])
        self.client.force_login(self.user)
        category = Category.objects.create(name='Synthetic')
        return self.client.post(reverse('admin:product_product_change', args=[self.product.pk]), {
            'name': self.product.name, 'description': self.product.description, 'price': '20.00',
            'stock': 'on', 'amount_stock': '10', 'active': 'on', 'category': [str(category.pk)],
            'product_image-TOTAL_FORMS': '0', 'product_image-INITIAL_FORMS': '0',
            'product_image-MIN_NUM_FORMS': '0', 'product_image-MAX_NUM_FORMS': '1000',
            '_save': 'Save'})

    def test_admin_http_price_edit_updates_cart_in_same_transaction(self):
        response = self.admin_price_post()
        self.assertEqual(response.status_code, 302)
        self.cart.refresh_from_db()
        self.item.refresh_from_db()
        self.assertEqual(self.item.subtotal, Decimal('40.00'))
        self.assertEqual(self.cart.total, Decimal('30.00'))

    def test_admin_http_repricing_failure_rolls_back_product_and_cart(self):
        from applications.cart.shopping_cart import calculate_cart

        def fail_after_repricing(cart):
            calculate_cart(cart)
            raise RuntimeError('Synthetic repricing interruption')

        with patch('applications.product.admin.calculate_cart', side_effect=fail_after_repricing):
            with self.assertRaisesRegex(RuntimeError, 'Synthetic repricing interruption'):
                self.admin_price_post()
        self.product.refresh_from_db()
        self.cart.refresh_from_db()
        self.item.refresh_from_db()
        self.assertEqual(self.product.price, Decimal('12.00'))
        self.assertEqual(self.item.subtotal, Decimal('24.00'))
        self.assertEqual(self.cart.total, Decimal('14.00'))
