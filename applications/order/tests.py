from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from applications.order.models import Order, OrderItem
from applications.points.models import PointsSetting
from applications.user.models import User


class OrderDetailsAccessTests(TestCase):
    def setUp(self):
        network_guard = patch('socket.socket.connect', side_effect=AssertionError('External network call'))
        network_guard.start()
        self.addCleanup(network_guard.stop)
        PointsSetting.objects.create()
        self.owner = self.make_user('owner@example.invalid')
        self.other = self.make_user('other@example.invalid')
        self.own_order = self.make_order(self.owner, 'Owned product')
        self.foreign_order = self.make_order(self.other, 'Private product')

    def make_user(self, email):
        user = User.objects.create_user('Test', 'Person', email, 'Password123',
                                        validation_code='ABC123')
        user.is_active = True
        user.save(update_fields=['is_active'])
        return user

    def make_order(self, user, product_name):
        order = Order.objects.create(created=timezone.now(), status='On hold', id_user=user,
                                     subtotal=Decimal('10.00'), total=Decimal('10.00'))
        OrderItem.objects.create(id_order=order, product_name=product_name, amount=1,
                                 unit_price=Decimal('10.00'), subtotal=Decimal('10.00'))
        return order

    def order_url(self, order_id):
        return reverse('user_app:order_details', args=[order_id])

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(self.order_url(self.own_order.pk))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith(reverse('user_app:user_login')))
        self.assertNotIn(b'Owned product', response.content)

    def test_owner_can_view_order(self):
        self.client.force_login(self.owner)
        response = self.client.get(self.order_url(self.own_order.pk))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Owned product')

    def test_foreign_order_is_hidden(self):
        self.client.force_login(self.owner)
        response = self.client.get(self.order_url(self.foreign_order.pk))
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b'Private product', response.content)
        self.assertNotIn(self.other.email.encode(), response.content)

    def test_missing_order_is_controlled(self):
        self.client.force_login(self.owner)
        response = self.client.get(self.order_url(999999))
        self.assertEqual(response.status_code, 404)
