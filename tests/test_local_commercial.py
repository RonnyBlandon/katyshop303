"""Commercial regression on fresh isolated PostgreSQL, with synthetic providers."""

from decimal import Decimal
from unittest.mock import MagicMock, patch
from uuid import uuid4

from django.conf import settings
from django.core import mail
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase, override_settings

from applications.cart.models import Cart, CartItem
from applications.order.checkout_service import prepare_order
from applications.order.models import Order, PaymentNotification
from applications.order.payment_service import _notification
from applications.order.views import _require_local_test_attempt
from applications.points.models import PointsHistory, PointsSetting, UserPoint
from applications.user.models import Country
from katyshop303.local_commercial import TEST_EMAIL, TEST_ADMIN_EMAIL
from tests.test_payments import address, make_product, make_user, pay


if settings.SETTINGS_MODULE != 'katyshop303.settings.postgres_test' or connection.vendor != 'postgresql':
    raise RuntimeError('Commercial regression requires the isolated PostgreSQL runner.')


class LocalCommercialRegressionTests(TestCase):
    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create(redemption_rate=35, earning_points_rate=1)
        self.buyer = make_user(TEST_EMAIL)
        self.product = make_product(stock=5)
        self.balance = UserPoint.objects.create(id_user=self.buyer, points=100)
        self.cart = Cart.objects.create(id_user=self.buyer, points_to_redeem=35)
        CartItem.objects.create(id_cart=self.cart, product=self.product, amount=2, subtotal=Decimal('20.00'))
        self.key = uuid4()

    def local_order(self):
        with override_settings(SETTINGS_MODULE='katyshop303.settings.dev', LOCAL_PAYPAL_SANDBOX_ENABLED=True), patch(
                'katyshop303.local_commercial.require_local_commercial_database'):
            return prepare_order(self.buyer, address(), 'Paypal', self.key)

    def test_local_checkout_rejects_stripe_or_disabled_gate_before_writes(self):
        for buyer, provider, enabled in ((self.buyer, 'Stripe', True),
                                         (self.buyer, 'Paypal', False)):
            with self.subTest(provider=provider, enabled=enabled), override_settings(
                    SETTINGS_MODULE='katyshop303.settings.dev', LOCAL_PAYPAL_SANDBOX_ENABLED=enabled), patch(
                    'katyshop303.local_commercial.require_local_commercial_database') as identity:
                with self.assertRaises(ValidationError):
                    prepare_order(buyer, address(), provider, self.key)
                identity.assert_not_called()
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(self.cart.cart_items.count(), 1)

    def test_local_checkout_accepts_other_active_buyer_without_smtp_authorization(self):
        buyer = make_user('other@example.invalid')
        cart = Cart.objects.create(id_user=buyer)
        CartItem.objects.create(id_cart=cart, product=self.product, amount=1, subtotal=Decimal('10.00'))
        with override_settings(SETTINGS_MODULE='katyshop303.settings.dev',
                               LOCAL_PAYPAL_SANDBOX_ENABLED=True, LOCAL_TEST_SMTP_ENABLED=False), patch(
                'katyshop303.local_commercial.require_local_commercial_database'):
            order = prepare_order(buyer, address(), 'Paypal', self.key)
            _require_local_test_attempt(order.payment_attempt)
        self.assertEqual(order.id_user, buyer)
        self.assertEqual(order.payment_attempt.provider, 'Paypal')

    def test_local_checkout_replay_preserves_one_order_address_and_attempt(self):
        first = self.local_order()
        second = self.local_order()
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(first.order_address.count(), 1)
        self.assertEqual(first.payment_attempts.count(), 1)
        self.assertEqual((first.subtotal, first.discount, first.total),
                         (Decimal('20.00'), Decimal('1.00'), Decimal('19.00')))

    def test_paid_capture_and_duplicate_award_stock_points_cart_and_notification_once(self):
        order = self.local_order()
        attempt = order.payment_attempt
        attempt.merchant_id = 'merchant-synthetic'
        attempt.save(update_fields=['merchant_id'])
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(pay(attempt, 'synthetic-capture'), 'paid')
        self.assertEqual(pay(attempt, 'synthetic-capture'), 'duplicate')
        self.assertEqual(pay(attempt), 'duplicate')
        self.product.refresh_from_db(); self.balance.refresh_from_db(); order.refresh_from_db()
        self.assertEqual(self.product.amount_stock, 3)
        self.assertEqual(self.balance.points, 84)  # 100 - 35 + 19
        self.assertEqual(order.status, 'On hold')
        self.assertEqual(PointsHistory.objects.filter(id_order=order).count(), 2)
        self.assertEqual(self.cart.cart_items.count(), 0)
        self.assertEqual(PaymentNotification.objects.get(order=order).attempts, 1)
        # The stock threshold also schedules one unclassified admin alert in
        # locmem; the protected SMTP backend rejects that separate alert.
        self.assertEqual(len(mail.outbox), 3)
        order_messages = [message for message in mail.outbox
                          if getattr(message, 'local_test_source_email', None) == TEST_EMAIL]
        self.assertEqual(len(order_messages), 2)

    def test_cancelled_and_pending_payment_preserve_inventory_points_and_cart(self):
        order = self.local_order()
        attempt = order.payment_attempt
        self.assertEqual(pay(attempt, outcome='pending'), 'pending')
        self.assertEqual(pay(attempt, 'synthetic-cancel', outcome='cancelled'), 'cancelled')
        self.assertEqual(pay(attempt, 'synthetic-cancel', outcome='cancelled'), 'duplicate')
        self.product.refresh_from_db(); self.balance.refresh_from_db(); order.refresh_from_db()
        self.assertEqual((self.product.amount_stock, self.balance.points), (5, 100))
        self.assertEqual(order.status, 'Pending')
        self.assertEqual(self.cart.cart_items.get().amount, 2)
        self.assertFalse(PointsHistory.objects.filter(id_order=order).exists())
        self.assertFalse(PaymentNotification.objects.filter(order=order).exists())

    def test_historical_order_without_checkout_identity_cannot_start_local_payment(self):
        order = self.local_order()
        order.checkout_key = None
        order.save(update_fields=['checkout_key'])
        with override_settings(SETTINGS_MODULE='katyshop303.settings.dev', LOCAL_PAYPAL_SANDBOX_ENABLED=True), patch(
                'katyshop303.local_commercial.require_local_commercial_database') as identity:
            with self.assertRaises(ValueError):
                _require_local_test_attempt(order.payment_attempt)
            identity.assert_not_called()

    def test_foreign_order_notification_fails_before_any_smtp_including_admin_copy(self):
        order = self.local_order()
        foreign = make_user('other@example.invalid')
        order.id_user = foreign
        order.save(update_fields=['id_user'])
        notice = PaymentNotification.objects.create(order=order)
        with override_settings(LOCAL_TEST_SMTP_ENABLED=True, MAILERS={
                'default': {'BACKEND': 'katyshop303.local_mail.EmailBackend', 'OPTIONS': {
                    'host':'smtp.gmail.com', 'port':587, 'use_tls':True, 'username':TEST_EMAIL,
                    'password':'synthetic'}}}), patch('smtplib.SMTP', side_effect=AssertionError('SMTP forbidden')):
            _notification(order.pk)
        notice.refresh_from_db()
        self.assertEqual(notice.status, 'Failed')
        self.assertEqual(notice.last_error, 'SMTPException')

    def protected_smtp(self):
        return override_settings(LOCAL_TEST_SMTP_ENABLED=True, MAILERS={
            'default': {'BACKEND': 'katyshop303.local_mail.EmailBackend', 'OPTIONS': {
                'host': 'smtp.gmail.com', 'port': 587, 'use_tls': True,
                'username': TEST_ADMIN_EMAIL, 'password': 'synthetic'}}})

    def test_paid_new_order_sends_customer_and_configured_admin_once(self):
        order = self.local_order()
        attempt = order.payment_attempt
        attempt.merchant_id = 'merchant-synthetic'
        attempt.save(update_fields=['merchant_id'])
        smtp = MagicMock()
        with self.protected_smtp(), patch('smtplib.SMTP', return_value=smtp), patch(
                'katyshop303.local_mail.require_local_commercial_database'), patch(
                'applications.order.functions.get_secret', return_value=TEST_ADMIN_EMAIL), patch(
                'katyshop303.settings.base.get_secret', return_value=TEST_ADMIN_EMAIL):
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(pay(attempt, 'synthetic-new-paid'), 'paid')
            self.assertEqual(pay(attempt, 'synthetic-new-paid'), 'duplicate')
            _notification(order.pk)
        self.assertEqual([call.args[1] for call in smtp.sendmail.call_args_list],
                         [[TEST_EMAIL], [TEST_ADMIN_EMAIL]])
        notice = PaymentNotification.objects.get(order=order)
        self.assertEqual((notice.status, notice.attempts), ('Sent', 1))

    def test_failed_partial_notification_is_not_replayed_by_callbacks_or_duplicate_payment(self):
        order = self.local_order()
        attempt = order.payment_attempt
        attempt.merchant_id = 'merchant-synthetic'
        attempt.save(update_fields=['merchant_id'])
        smtp = MagicMock()
        # A mismatching configured administrator preserves failure instead of
        # redirecting it. Only the customer's message is accepted.
        with self.protected_smtp(), patch('smtplib.SMTP', return_value=smtp), patch(
                'katyshop303.local_mail.require_local_commercial_database'), patch(
                'applications.order.functions.get_secret', return_value='other@example.invalid'):
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(pay(attempt, 'synthetic-partial'), 'paid')
            self.assertEqual(pay(attempt, 'synthetic-partial'), 'duplicate')
            _notification(order.pk)
        self.assertEqual(smtp.sendmail.call_count, 1)
        self.assertEqual(smtp.sendmail.call_args.args[1], [TEST_EMAIL])
        notice = PaymentNotification.objects.get(order=order)
        self.assertEqual((notice.status, notice.attempts), ('Failed', 1))
        order.refresh_from_db()
        self.assertEqual(order.status, 'On hold')

    def test_admin_policy_rejects_historical_missing_and_foreign_orders(self):
        from django.core.mail import EmailMessage
        from smtplib import SMTPException
        order = self.local_order()
        message = EmailMessage('synthetic', 'synthetic', TEST_ADMIN_EMAIL, [TEST_ADMIN_EMAIL])
        message.local_test_source_email = TEST_EMAIL
        message.local_test_kind = 'order_admin'
        message.local_test_order_id = order.pk
        with self.protected_smtp(), patch('smtplib.SMTP', side_effect=AssertionError('SMTP forbidden')), patch(
                'katyshop303.local_mail.require_local_commercial_database'), patch(
                'katyshop303.settings.base.get_secret', return_value=TEST_ADMIN_EMAIL):
            order.checkout_key = None
            order.save(update_fields=['checkout_key'])
            with self.assertRaises(SMTPException):
                message.send()
            order.checkout_key = self.key
            order.id_user = make_user('historical@example.invalid')
            order.save(update_fields=['checkout_key', 'id_user'])
            with self.assertRaises(SMTPException):
                message.send()
            message.local_test_order_id = None
            with self.assertRaises(SMTPException):
                message.send()

    def test_admin_mail_rejects_cross_role_cc_bcc_headers_and_wrong_original_admin(self):
        from django.core.mail import EmailMessage
        from smtplib import SMTPException
        order = self.local_order()
        for extra in ({'cc': [TEST_EMAIL]}, {'bcc': ['historical@example.invalid']},
                      {'headers': {'Resent-To': TEST_ADMIN_EMAIL}}, {'to': [TEST_EMAIL]}):
            kwargs = dict(subject='synthetic', body='synthetic', from_email=TEST_ADMIN_EMAIL,
                          to=[TEST_ADMIN_EMAIL]); kwargs.update(extra)
            message = EmailMessage(**kwargs)
            message.local_test_source_email = TEST_EMAIL
            message.local_test_kind = 'order_admin'
            message.local_test_order_id = order.pk
            with self.protected_smtp(), patch('smtplib.SMTP', side_effect=AssertionError('SMTP forbidden')):
                with self.assertRaises(SMTPException):
                    message.send()
        message = EmailMessage('synthetic', 'synthetic', TEST_ADMIN_EMAIL, [TEST_ADMIN_EMAIL])
        message.local_test_source_email = TEST_EMAIL
        message.local_test_kind = 'order_admin'
        message.local_test_order_id = order.pk
        with self.protected_smtp(), patch('smtplib.SMTP', side_effect=AssertionError('SMTP forbidden')), patch(
                'katyshop303.local_mail.require_local_commercial_database'), patch(
                'katyshop303.settings.base.get_secret', return_value='other@example.invalid'):
            with self.assertRaises(SMTPException):
                message.send()
