"""Integration checks that require the exclusive PostgreSQL 18.6 cluster."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth.tokens import default_token_generator
from django.contrib.staticfiles import finders
from django.db import DataError, IntegrityError, connections, transaction
from django.forms import modelform_factory
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from applications.cart.models import Cart, CartItem
from applications.order.models import Order, OrderItem
from applications.points.models import PointsHistory, PointsSetting, UserPoint
from applications.product.admin import ProductAdmin
from applications.product.models import Category, Product, ProductImage
from applications.user.models import User
from applications.user.views import ChangePasswordView


def make_user(email, *, staff=False):
    user = User.objects.create_user('Synthetic', 'Customer', email,
                                    'OriginalPassword123', validation_code='ABC123')
    user.is_active = True
    user.is_staff = staff
    user.is_superuser = staff
    user.save(update_fields=['is_active', 'is_staff', 'is_superuser'])
    return user


class CatalogAndIntegrityTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name='Soap')
        self.product = Product.objects.create(
            name='Lavender Soap', description='<p>Sample</p>',
            price=Decimal('12.34'), stock=True, active=True,
        )
        self.product.category.add(self.category)

    def test_pg_trgm_search_and_no_match(self):
        search = Product.objects.search_product_trgm
        self.assertIn(self.product, search('Lavender Soap'))
        self.assertIn(self.product, search('Lavendar Soap'))
        self.assertIsNone(search('no-such-synthetic-item'))
        self.assertIsNone(search(''))
        self.assertIsNone(search(None))
        self.assertIsNone(search("'; DROP TABLE product_product; --"))

    def test_models_relations_dates_money_and_existing_constraints(self):
        user = make_user('integrity@example.invalid')
        self.assertNotEqual(user.password, 'OriginalPassword123')
        self.assertTrue(user.check_password('OriginalPassword123'))
        self.assertIsNotNone(user.created)
        self.assertIsNotNone(user.modified)
        image = ProductImage.objects.create(
            product=self.product, image='product_images/synthetic-placeholder.png',
        )
        self.assertEqual(self.product.product_image.get(), image)
        order = Order.objects.create(
            created=timezone.now(), status='On hold', id_user=user,
            subtotal=Decimal('24.68'), discount=Decimal('0.00'),
            total=Decimal('24.68'),
        )
        item = OrderItem.objects.create(
            id_order=order, product_name=self.product.name, amount=2,
            unit_price=Decimal('12.34'), subtotal=Decimal('24.68'),
        )
        points = UserPoint.objects.create(id_user=user, points=7)
        history = PointsHistory.objects.create(
            user_points=points, id_order=order, points=7,
            event='Synthetic purchase', date=timezone.now(),
        )
        cart = Cart.objects.create(id_user=user)
        cart_item = CartItem.objects.create(
            id_cart=cart, product=self.product, amount=1,
            subtotal=Decimal('12.34'),
        )
        self.assertEqual(Order.objects.get(pk=order.pk).order_items.get(), item)
        self.assertEqual(user.user_points.points_history.get(), history)
        self.assertEqual(cart.cart_items.get(), cart_item)
        self.assertEqual(Product.objects.get(pk=self.product.pk).price, Decimal('12.34'))
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_user('integrity@example.invalid')
        with self.assertRaises(IntegrityError), transaction.atomic():
            UserPoint.objects.create(id_user=user, points=8)
        with self.assertRaises(DataError), transaction.atomic():
            Product.objects.create(
                name='Price overflow', description='<p>Fixture</p>',
                price=Decimal('123456.78'), stock=True, active=True,
            )

    def test_legacy_missing_integrity_restrictions_are_reproducible(self):
        user = make_user('legacy@example.invalid')
        self.product.amount_stock = -1
        self.product.save(update_fields=['amount_stock'])
        cart = Cart.objects.create(id_user=user)
        for _ in range(2):
            CartItem.objects.create(
                id_cart=cart, product=self.product,
                amount=1, subtotal=Decimal('12.34'),
            )
        self.product.refresh_from_db()
        self.assertEqual(self.product.amount_stock, -1)
        self.assertEqual(cart.cart_items.count(), 2)


class EditorAndAdminTests(TestCase):
    legacy_html = (
        '<p class="legacy" style="color:red">Old <strong>bold</strong> '
        '<em>italic</em></p><h2>Heading</h2><ul><li>One</li></ul>'
        '<table><tr><td>Cell</td></tr></table>'
        '<a href="https://example.invalid">Link</a>'
        '<img src="https://example.invalid/image.png" alt="Synthetic">'
    )

    def test_legacy_html_round_trip_and_sanitized_edit(self):
        product = Product.objects.create(
            name='Legacy', description=self.legacy_html,
            price=Decimal('4.25'), stock=True, active=True,
        )
        product.refresh_from_db()
        self.assertEqual(product.description, self.legacy_html)
        form_class = modelform_factory(Product, fields=['name', 'description'])
        unchanged = form_class(
            {'name': 'Renamed', 'description': self.legacy_html}, instance=product,
        )
        self.assertTrue(unchanged.is_valid(), unchanged.errors)
        self.assertNotIn('description', unchanged.changed_data)
        ProductAdmin(Product, admin.site).save_model(
            None, unchanged.instance, unchanged, True,
        )
        product.refresh_from_db()
        self.assertEqual(product.description, self.legacy_html)

        preview = form_class({
            'name': 'Renamed',
            'description': self.legacy_html + '<script>alert(1)</script>',
        }, instance=product)
        self.assertTrue(preview.is_valid(), preview.errors)
        sanitized = preview.instance.description
        for retained in ('<strong>', '<em>', '<h2>', '<ul>', '<table>', '<a ', '<img '):
            self.assertIn(retained, sanitized)
        for removed in ('class=', 'style=', '<script'):
            self.assertNotIn(removed, sanitized)

        dangerous = (
            '<p style="color:red" onclick="alert(1)">Safe <strong>bold</strong></p>'
            '<script>alert(1)</script><a href="javascript:alert(1)">Bad</a>'
        )
        edited = form_class(
            {'name': 'Renamed', 'description': dangerous}, instance=product,
        )
        self.assertTrue(edited.is_valid(), edited.errors)
        edited.save()
        product.refresh_from_db()
        self.assertIn('<strong>bold</strong>', product.description)
        for forbidden in ('<script', 'onclick=', 'javascript:', 'style='):
            self.assertNotIn(forbidden, product.description)

    def test_admin_product_create_edit_and_static_assets(self):
        PointsSetting.objects.create()
        admin_user = make_user('admin@example.invalid', staff=True)
        category = Category.objects.create(name='Synthetic')
        self.client.force_login(admin_user)
        add_url = reverse('admin:product_product_add')
        response = self.client.get(add_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'type="importmap"', count=1)
        self.assertContains(response, 'django_prose_editor/editor.js')
        for path in (
            'admin/css/base.css', 'django_prose_editor/editor.js',
            'django_prose_editor/configurable.js',
            'django_prose_editor/editor.css',
            'django_prose_editor/material-icons.css',
            'django_prose_editor/overrides.css',
        ):
            self.assertIsNotNone(finders.find(path), path)
        data = {
            'name': 'Admin sample', 'description': '<p>Safe <strong>text</strong></p>',
            'price': '9.99', 'stock': 'on', 'active': 'on',
            'category': [str(category.pk)],
            'product_image-TOTAL_FORMS': '0',
            'product_image-INITIAL_FORMS': '0',
            'product_image-MIN_NUM_FORMS': '0',
            'product_image-MAX_NUM_FORMS': '1000',
            '_save': 'Save',
        }
        response = self.client.post(add_url, data)
        self.assertEqual(response.status_code, 302)
        product = Product.objects.get(name='Admin sample')
        self.assertEqual(product.price, Decimal('9.99'))
        self.assertIn(category, product.category.all())
        image = ProductImage.objects.create(
            product=product, image='product_images/synthetic-admin.png',
        )
        change_url = reverse('admin:product_product_change', args=[product.pk])
        response = self.client.get(change_url)
        self.assertEqual(response.status_code, 200)
        data.update({
            'name': 'Admin renamed',
            'description': '<p>Changed <em>description</em><script>x</script></p>',
            'product_image-TOTAL_FORMS': '1',
            'product_image-INITIAL_FORMS': '1',
            'product_image-0-id': str(image.pk),
            'product_image-0-product': str(product.pk),
            'product_image-0-image': 'product_images/synthetic-admin.png',
        })
        response = self.client.post(change_url, data)
        self.assertEqual(response.status_code, 302)
        product.refresh_from_db()
        self.assertEqual(product.name, 'Admin renamed')
        self.assertIn('<em>description</em>', product.description)
        self.assertNotIn('<script', product.description)
        self.assertEqual(product.product_image.get().pk, image.pk)


class ConcurrentPasswordResetTests(TransactionTestCase):
    def test_one_token_cannot_change_two_passwords_concurrently(self):
        user = make_user('concurrent@example.invalid')
        token = default_token_generator.make_token(user)
        url = reverse('user_app:user_change_password', kwargs={
            'uidb64': urlsafe_base64_encode(force_bytes(user.pk)),
            'token': token,
        })
        barrier = Barrier(2)
        original = ChangePasswordView.get_token_user
        notifications = []

        def synchronize_after_real_precheck(view, lock=False):
            result = original(view, lock=lock)
            if not lock and result is not None:
                barrier.wait(timeout=15)
            return result

        def submit(new_password):
            connections.close_all()
            with connections['default'].cursor() as cursor:
                cursor.execute('SELECT pg_backend_pid()')
                backend = cursor.fetchone()[0]
            response = Client().post(url, {
                'new_password': new_password,
                'repeat_password': new_password,
            })
            connections.close_all()
            return backend, response.status_code

        with patch.object(ChangePasswordView, 'get_token_user', synchronize_after_real_precheck), \
             patch('applications.user.views.notification_admin_by_mail',
                   side_effect=lambda *args: notifications.append(args)):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(submit, password) for password in
                           ('FirstPassword123', 'SecondPassword456')]
                results = [future.result(timeout=30) for future in futures]

        self.assertEqual({status for _, status in results}, {302})
        self.assertEqual(len({backend for backend, _ in results}), 2)
        self.assertEqual(len(notifications), 1)
        user.refresh_from_db()
        self.assertEqual(sum(user.check_password(value) for value in
                             ('FirstPassword123', 'SecondPassword456')), 1)
        self.assertFalse(default_token_generator.check_token(user, token))
