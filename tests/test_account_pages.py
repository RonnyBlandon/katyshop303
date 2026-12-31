"""Buyer account regressions on the disposable PostgreSQL 18.7 database."""
from decimal import Decimal
from unittest.mock import patch

from django.core import mail
from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from applications.order.models import (Order, OrderAddress, OrderItem, PaymentAttempt,
                                       PaymentEvent, ShippingCompany, Tracking)
from applications.points.models import PointsHistory, UserPoint
from applications.user.models import Address, Country, State, User


class BuyerAccountTests(TestCase):
    @classmethod
    def setUpClass(cls):
        if connection.vendor != 'postgresql':
            raise RuntimeError('F-11 requires the isolated PostgreSQL 18.7 runner.')
        super().setUpClass()

    def setUp(self):
        guard = patch('socket.socket.connect', side_effect=AssertionError('External network forbidden'))
        guard.start()
        self.addCleanup(guard.stop)
        captcha = patch('applications.user.captcha.ShopReCaptchaField.validate', return_value=None)
        captcha.start()
        self.addCleanup(captcha.stop)
        self.owner = self.buyer('owner-f11@example.invalid')
        self.other = self.buyer('other-f11@example.invalid')
        self.pr = Country.objects.create(name='Puerto Rico')
        self.us = Country.objects.create(name='United States')
        self.state = State.objects.create(name='Test State', country=self.us)
        self.balance = UserPoint.objects.create(id_user=self.owner, points=140)
        self.client.force_login(self.owner)

    def buyer(self, email):
        user = User.objects.create_user('Synthetic', 'Buyer', email, 'Password123', validation_code='ABC123')
        user.is_active = True
        user.save(update_fields=['is_active'])
        return user

    def url(self, name, *args):
        return reverse('user_app:' + name, args=args)

    def order(self, owner=None, status='Pending', payment='Pending'):
        order = Order.objects.create(created=timezone.now(), status=status, id_user=owner or self.owner,
                                     subtotal=Decimal('15.00'), discount=Decimal('1.00'),
                                     total=Decimal('14.00'), payment_method='Paypal')
        if payment:
            PaymentAttempt.objects.create(order=order, provider='Paypal', expected_total=order.total,
                                          status=payment, external_order_id='INTERNAL-' + str(order.pk),
                                          review_reason='PRIVATE REVIEW REASON', merchant_id='PRIVATE MERCHANT')
        return order

    def profile_data(self, **extra):
        return {'name': 'Updated', 'last_name': 'Buyer', 'phone_number': '+1 555 0100',
                'g-recaptcha-response': 'synthetic', **extra}

    def address_data(self, **extra):
        return {'country': self.pr.name, 'state': '', 'city': 'Synthetic City',
                'address_1': 'Synthetic Street', 'address_2': '', 'postal_code': '00901', **extra}

    def address(self, owner=None, street='Original street'):
        return Address.objects.create(id_user=owner or self.owner, country=self.us, state=self.state,
                                      city='Old City', address_1=street, postal_code='10000')

    def test_anonymous_account_pages_and_posts_require_login(self):
        guest = Client()
        order = self.order()
        urls = [self.url(name) for name in ('user_profile', 'user_address', 'user_orders', 'user_points')]
        urls.append(self.url('order_details', order.pk))
        for url in urls:
            for method in ('get', 'post'):
                with self.subTest(url=url, method=method):
                    response = getattr(guest, method)(url)
                    self.assertEqual(response.status_code, 302)
                    self.assertTrue(response['Location'].startswith(self.url('user_login')))

    def test_profile_shows_own_data_and_active_navigation(self):
        response = self.client.get(self.url('user_profile'), {'id_user': self.other.pk})
        self.assertContains(response, self.owner.email)
        self.assertNotContains(response, self.other.email)
        self.assertContains(response, 'Your profile')
        self.assertContains(response, 'id="id_name"')
        self.assertContains(response, 'for="id_name"')
        self.assertContains(response, 'autocomplete="given-name"')
        self.assertContains(response, 'aria-current="page"')
        self.assertContains(response, 'method="post" action="' + self.url('user_logout') + '"')

    def test_profile_updates_only_authenticated_buyer(self):
        response = self.client.post(self.url('user_profile'), self.profile_data(
            id_user=self.other.pk, email='altered@example.invalid', is_staff='1'))
        self.assertRedirects(response, self.url('user_profile'))
        self.owner.refresh_from_db()
        self.other.refresh_from_db()
        self.assertEqual(self.owner.name, 'Updated')
        self.assertEqual(self.owner.email, 'owner-f11@example.invalid')
        self.assertFalse(self.owner.is_staff)
        self.assertEqual(self.other.name, 'Synthetic')
        self.assertTrue(self.owner.check_password('Password123'))
        self.assertEqual(len(mail.outbox), 0)

    def test_profile_missing_required_fields_does_not_crash_or_save(self):
        response = self.client.post(self.url('user_profile'), {'g-recaptcha-response': 'synthetic'})
        self.assertContains(response, 'Please review your information')
        self.assertFormError(response.context['form'], 'name', 'This field is required.')
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.name, 'Synthetic')

    def test_profile_invalid_phone_shows_associated_error(self):
        response = self.client.post(self.url('user_profile'), self.profile_data(phone_number='letters'))
        self.assertContains(response, 'aria-invalid="true"')
        self.assertContains(response, 'The phone number cannot contain characters.')
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.name, 'Synthetic')

    def test_profile_preserves_password_validation_and_existing_change_flow(self):
        response = self.client.post(self.url('user_profile'), self.profile_data(new_password='NewPassword456'))
        self.assertContains(response, 'You must add the current password.')
        self.assertContains(response, 'ks-account-password" open')
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password('Password123'))
        with patch('applications.user.views.notification_admin_by_mail') as notice:
            response = self.client.post(self.url('user_profile'), self.profile_data(
                current_password='Password123', new_password='NewPassword456', repeat_password='NewPassword456'))
        self.assertEqual(response.status_code, 302)
        notice.assert_called_once()
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password('NewPassword456'))
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_csrf_enforced_for_profile_address_and_logout(self):
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.owner)
        for name, data in [('user_profile', self.profile_data()), ('user_address', self.address_data()),
                           ('user_logout', {})]:
            with self.subTest(name=name):
                url = self.url(name)
                self.assertEqual(browser.post(url, data).status_code, 403)
                if name != 'user_logout':
                    browser.get(url)
                    response = browser.post(url, data, HTTP_X_CSRFTOKEN=browser.cookies['csrftoken'].value)
                    self.assertEqual(response.status_code, 302)
        self.assertIn('_auth_user_id', browser.session)
        response = browser.post(self.url('user_logout'), HTTP_X_CSRFTOKEN=browser.cookies['csrftoken'].value)
        self.assertEqual(response.status_code, 302)
        self.assertNotIn('_auth_user_id', browser.session)

    def test_get_logout_does_not_mutate_session(self):
        self.assertEqual(self.client.get(self.url('user_logout')).status_code, 405)
        self.assertIn('_auth_user_id', self.client.session)

    def test_empty_address_and_create_only_for_owner(self):
        foreign = self.address(self.other, 'PRIVATE FOREIGN STREET')
        response = self.client.get(self.url('user_address'), {'pk': foreign.pk})
        self.assertContains(response, 'No saved address yet')
        self.assertNotContains(response, foreign.address_1)
        self.assertRedirects(self.client.post(self.url('user_address'), self.address_data(
            id_user=self.other.pk, pk=foreign.pk)), self.url('user_address'))
        address = Address.objects.get(id_user=self.owner)
        self.assertEqual(address.city, 'Synthetic City')
        self.assertIsNone(address.state_id)
        foreign.refresh_from_db()
        self.assertEqual(foreign.address_1, 'PRIVATE FOREIGN STREET')

    def test_existing_address_initials_and_multiple_rows_preserved(self):
        first = self.address()
        second = self.address(street='Second saved street')
        response = self.client.get(self.url('user_address'))
        self.assertEqual(response.context['form'].initial['state'], self.state.name)
        self.assertContains(response, second.address_1)
        self.assertRedirects(self.client.post(self.url('user_address'), self.address_data()), self.url('user_address'))
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.address_1, 'Synthetic Street')
        self.assertIsNone(first.state_id)
        self.assertEqual(second.address_1, 'Second saved street')
        self.assertEqual(second.state_id, self.state.pk)

    def test_address_validation_country_state_postcode_and_required_fields(self):
        for data, field in [(self.address_data(country='Missing'), 'country'),
                            (self.address_data(country=self.us.name), 'state'),
                            (self.address_data(postal_code='bad'), 'postal_code'),
                            (self.address_data(city=''), 'city')]:
            with self.subTest(field=field):
                response = self.client.post(self.url('user_address'), data)
                self.assertTrue(response.context['form'].errors.get(field))
                self.assertContains(response, 'Please review your information')
        self.assertFalse(Address.objects.filter(id_user=self.owner).exists())
        self.assertRedirects(self.client.post(self.url('user_address'), self.address_data(
            country=self.us.name, state=self.state.name)), self.url('user_address'))
        self.assertEqual(Address.objects.get(id_user=self.owner).state_id, self.state.pk)

    def test_state_from_another_country_is_rejected(self):
        elsewhere = Country.objects.create(name='Elsewhere')
        state = State.objects.create(name='Elsewhere State', country=elsewhere)
        response = self.client.post(self.url('user_address'), self.address_data(country=self.us.name, state=state.name))
        self.assertIn('state', response.context['form'].errors)
        self.assertFalse(Address.objects.filter(id_user=self.owner).exists())

    def test_address_model_lengths_are_validated_before_saving(self):
        for field, length in [('city', 30), ('address_1', 60), ('address_2', 60), ('postal_code', 10)]:
            with self.subTest(field=field):
                response = self.client.post(self.url('user_address'), self.address_data(**{field: '1' * (length + 1)}))
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context['form'].errors)
        self.assertFalse(Address.objects.filter(id_user=self.owner).exists())

    def test_account_edits_preserve_historical_order_address(self):
        order = self.order()
        snapshot = OrderAddress.objects.create(id_order=order, name='Original recipient', country=self.pr,
                                              city='Original city', address_1='Historical street', postal_code='00901')
        self.address()
        self.client.post(self.url('user_address'), self.address_data())
        snapshot.refresh_from_db()
        self.assertEqual(snapshot.address_1, 'Historical street')
        self.assertEqual(snapshot.name, 'Original recipient')

    def test_empty_order_history_and_pagination_exclude_foreign_orders(self):
        foreign = self.order(self.other)
        response = self.client.get(self.url('user_orders'))
        self.assertContains(response, 'Your order history starts here')
        self.assertNotContains(response, self.url('order_details', foreign.pk))
        orders = [self.order() for _ in range(23)]
        response = self.client.get(self.url('user_orders'))
        self.assertEqual(response.context['paginator'].count, 23)
        self.assertEqual(len(response.context['order_list']), 20)
        self.assertContains(response, 'Page 1 of 2')
        response = self.client.get(self.url('user_orders'), {'page': 2})
        self.assertEqual(len(response.context['order_list']), 3)
        self.assertEqual(response.context['order_list'][0].pk, orders[2].pk)

    def test_order_ownership_missing_and_malformed_identifiers(self):
        own, foreign = self.order(), self.order(self.other)
        self.assertEqual(self.client.get(self.url('order_details', own.pk)).status_code, 200)
        for value in (foreign.pk, 999999, 'invalid', '-1'):
            response = self.client.get(self.url('user_orders') + str(value) + '/')
            self.assertEqual(response.status_code, 404)
            self.assertNotContains(response, 'PRIVATE MERCHANT', status_code=404)

    def test_order_and_payment_states_are_distinct(self):
        cases = [('Pending', 'Pending', 'Payment pending'), ('Pending', 'Failed', 'Payment failed'),
                 ('Pending', 'Cancelled', 'Payment cancelled'), ('Pending', 'Expired', 'Payment expired'),
                 ('On hold', 'Paid', 'Payment completed'), ('Shipped', 'Paid', 'Payment completed'),
                 ('Review', 'Review', 'Payment requires review'), ('Refunded', 'Paid', 'Refunded'),
                 ('Cancelled', None, 'Payment information unavailable'),
                 ('Failed', None, 'Payment failed'), ('On hold', None, 'Payment information unavailable')]
        for status, payment, label in cases:
            with self.subTest(status=status, payment=payment):
                order = self.order(status=status, payment=payment)
                response = self.client.get(self.url('order_details', order.pk))
                self.assertContains(response, label)
                self.assertContains(response, '14.00')
                self.assertContains(response, 'USD')
                self.assertEqual(response.context['order'].status, status)
                if status == 'On hold':
                    self.assertContains(response, 'This order has not been marked as shipped.')
                if status == 'Shipped':
                    self.assertNotContains(response, 'Delivered')
                if payment == 'Review':
                    self.assertNotContains(response, 'Resume payment')
                if status == 'Pending' and payment in ('Pending', 'Failed', 'Cancelled', 'Expired'):
                    self.assertContains(response, 'Resume payment')

    def test_paid_older_attempt_and_review_event_are_not_hidden_by_latest_attempt(self):
        order = self.order(status='On hold', payment='Paid')
        paid = order.payment_attempt
        PaymentAttempt.objects.create(order=order, provider='Paypal', expected_total=order.total, status='Failed')
        response = self.client.get(self.url('order_details', order.pk))
        self.assertContains(response, 'Payment completed')
        self.assertNotContains(response, 'Resume payment')
        PaymentEvent.objects.create(attempt=paid, provider='Paypal', result='review',
                                    review_reason='PRIVATE CAPTURE CONFLICT')
        response = self.client.get(self.url('order_details', order.pk))
        self.assertContains(response, 'Payment requires review')
        self.assertNotContains(response, 'PRIVATE CAPTURE CONFLICT')

    def test_legacy_transaction_evidence_and_unknown_payment_status(self):
        order = self.order(status='On hold', payment=None)
        order.transaction_id = 'PRIVATE LEGACY TRANSACTION'
        order.save(update_fields=['transaction_id'])
        response = self.client.get(self.url('order_details', order.pk))
        self.assertContains(response, 'Payment completed')
        self.assertNotContains(response, order.transaction_id)
        unknown = self.order(payment='Unknown')
        self.assertContains(self.client.get(self.url('order_details', unknown.pk)), 'Payment information unavailable')

    def test_order_items_snapshot_discount_and_absent_related_records(self):
        order = self.order(status='On hold', payment='Paid')
        OrderItem.objects.create(id_order=order, product=None, product_name='Historical deleted product',
                                 amount=2, unit_price=Decimal('7.50'), subtotal=Decimal('15.00'))
        response = self.client.get(self.url('order_details', order.pk))
        for text in ('Historical deleted product', '7.50', '15.00', '1.00', '14.00',
                     'No address information', 'No tracking information', 'Quantity: 2'):
            self.assertContains(response, text)
        for text in ('PRIVATE REVIEW REASON', 'PRIVATE MERCHANT', 'INTERNAL-'):
            self.assertNotContains(response, text)
        self.assertEqual(order.payment_attempt.status, 'Paid')

    def test_all_tracking_records_visible_even_without_link_and_unsafe_links_hidden(self):
        order = self.order(status='Shipped', payment='Paid')
        carrier = ShippingCompany.objects.create(name='Synthetic carrier')
        for number, link in [('TRACK-1', ''), ('TRACK-2', 'https://example.invalid/tracking/2'),
                             ('TRACK-3', 'javascript:alert(1)'), ('TRACK-4', '//example.invalid/path'),
                             ('TRACK-5', 'https://user:password@example.invalid/path')]:
            Tracking.objects.create(id_order=order, shipping_company=carrier, tracking=number,
                                    shipping_date=timezone.localdate(), tracking_link=link)
        response = self.client.get(self.url('order_details', order.pk))
        for number in ('TRACK-1', 'TRACK-2', 'TRACK-3', 'TRACK-4', 'TRACK-5'):
            self.assertContains(response, number)
        self.assertContains(response, 'href="https://example.invalid/tracking/2"')
        self.assertContains(response, 'rel="noopener noreferrer"')
        for bad in ('javascript:', 'href="//example.invalid', 'user:password'):
            self.assertNotContains(response, bad)

    def test_history_query_count_does_not_grow_with_page_size(self):
        self.order()
        with CaptureQueriesContext(connection) as small:
            self.client.get(self.url('user_orders'))
        for _ in range(19):
            self.order()
        with CaptureQueriesContext(connection) as large:
            self.client.get(self.url('user_orders'))
        self.assertEqual(len(small), len(large))
        self.assertEqual(sum('FROM "order_order"' in q['sql'] for q in large), 2)

    def test_detail_queries_do_not_grow_with_items_addresses_or_tracking(self):
        order = self.order()
        carrier = ShippingCompany.objects.create(name='Carrier')
        def add_related(number):
            OrderItem.objects.create(id_order=order, product_name='Item ' + str(number), amount=1,
                                     unit_price=Decimal('1.00'), subtotal=Decimal('1.00'))
            OrderAddress.objects.create(id_order=order, name='Synthetic', country=self.us, state=self.state,
                                        city='City', address_1='Street', postal_code='10000')
            Tracking.objects.create(id_order=order, shipping_company=carrier, tracking=str(number),
                                    shipping_date=timezone.localdate())
        add_related(1)
        with CaptureQueriesContext(connection) as small:
            self.client.get(self.url('order_details', order.pk))
        for number in range(2, 8):
            add_related(number)
        with CaptureQueriesContext(connection) as large:
            self.client.get(self.url('order_details', order.pk))
        self.assertEqual(len(small), len(large))

    def test_points_empty_pagination_and_foreign_data_are_private(self):
        self.assertContains(self.client.get(self.url('user_points')), 'No points activity yet')
        foreign_balance = UserPoint.objects.create(id_user=self.other, points=999)
        PointsHistory.objects.create(user_points=foreign_balance, points=999, event='PRIVATE EVENT', date=timezone.now())
        own, foreign = self.order(), self.order(self.other)
        for i in range(22):
            PointsHistory.objects.create(user_points=self.balance, points=1, event='Points earned',
                                         id_order=own if i else foreign, date=timezone.now())
        response = self.client.get(self.url('user_points'))
        self.assertContains(response, '140')
        self.assertContains(response, 'Page 1 of 2')
        self.assertNotContains(response, 'PRIVATE EVENT')
        response = self.client.get(self.url('user_points'), {'page': 2})
        self.assertContains(response, self.url('order_details', own.pk))
        self.assertNotContains(response, self.url('order_details', foreign.pk))

    def test_spanish_and_english_account_and_payment_labels(self):
        order = self.order(status='On hold', payment='Paid')
        self.client.cookies['django_language'] = 'es'
        for name, expected in [('user_profile', 'Tu perfil'), ('user_address', 'Tus direcciones'),
                               ('user_orders', 'Tus pedidos'), ('user_points', 'Tus puntos')]:
            self.assertContains(self.client.get(self.url(name)), expected)
        response = self.client.get(self.url('order_details', order.pk))
        self.assertContains(response, 'Pago completado')
        self.assertContains(response, 'En espera de procesamiento')
        self.client.cookies['django_language'] = 'en'
        self.assertContains(self.client.get(self.url('order_details', order.pk)), 'Payment completed')
