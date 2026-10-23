from decimal import Decimal
from unittest.mock import patch

from django.contrib import admin
from django.forms import modelform_factory
from django.test import TestCase
from django.test import RequestFactory
from django_prose_editor.widgets import AdminProseEditorWidget, ProseEditorWidget

from .models import Product
from .admin import ProductAdmin


class ProductDescriptionCompatibilityTests(TestCase):
    def test_existing_html_remains_in_the_text_column(self):
        html = '<p>Legacy <strong>description</strong></p>'
        product = Product.objects.create(
            name='Synthetic product', description=html,
            price=Decimal('10.00'), stock=True, active=True,
        )
        product.refresh_from_db()
        self.assertEqual(product.description, html)
        self.assertIsNotNone(product.created)
        self.assertIsNotNone(product.modified)

    def test_editor_widget_and_server_side_sanitization(self):
        field = Product._meta.get_field('description')
        self.assertIsInstance(field.formfield().widget, ProseEditorWidget)
        admin_field = ProductAdmin(Product, admin.site).formfield_for_dbfield(
            field, RequestFactory().get('/admin/'),
        )
        self.assertIsInstance(admin_field.widget, AdminProseEditorWidget)
        with patch('socket.socket.connect', side_effect=AssertionError('External network call')):
            product_form = modelform_factory(Product, fields=['description'])({
                'description': '<p>Safe <strong>text</strong><script>alert(1)</script></p>',
            })
            self.assertTrue(product_form.is_valid(), product_form.errors)
        self.assertIn('<strong>text</strong>', product_form.instance.description)
        self.assertNotIn('<script>', product_form.instance.description)

    def test_admin_edit_of_other_field_preserves_legacy_html(self):
        html = '<p>Legacy <span style="color:red">format</span></p>'
        product = Product.objects.create(
            name='Before', description=html, price=Decimal('10.00'),
            stock=True, active=True,
        )
        form_class = modelform_factory(
            Product, fields=['name', 'description', 'price', 'stock', 'active'],
        )
        form = form_class(
            data={'name': 'After', 'description': html, 'price': '10.00',
                  'stock': 'on', 'active': 'on'},
            instance=product,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertNotIn('description', form.changed_data)
        ProductAdmin(Product, admin.site).save_model(None, form.instance, form, True)
        product.refresh_from_db()
        self.assertEqual(product.description, html)
