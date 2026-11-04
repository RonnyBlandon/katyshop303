"""Offline Stripe audit: real ORM, SDK signatures and commercial fulfillment."""

import json
import secrets
from copy import deepcopy
from decimal import Decimal
from smtplib import SMTPException
from unittest.mock import patch
from uuid import uuid4

import stripe
from django.core import mail
from django.db.models import Prefetch, prefetch_related_objects
from django.test import TestCase
from django.urls import reverse

from applications.cart.models import Cart
from applications.order.models import OrderItem, PaymentEvent, PaymentNotification, PaymentOperation
from tests_postgres.test_f14b import StripeFixtures


class OfflineStripeAuditTests(StripeFixtures, TestCase):
    def deliver(self, event):
        # Generated locally for each delivery; no configuration/provider key is read.
        secret = 'whsec_' + secrets.token_hex(24)
        body = json.dumps(event, separators=(',', ':'))
        signature = stripe.WebhookSignature.generate_signature_header(body, secret)
        with patch('applications.order.views.get_secret', return_value=secret):
            return self.client.post(reverse('order_app:webhook_stripe'), data=body,
                                    content_type='application/json', HTTP_STRIPE_SIGNATURE=signature)

    def test_creation_checks_echoed_order_attempt_and_object_before_returning_url(self):
        original = deepcopy(self.response)
        for field, value in (
                ('metadata', None), ('metadata', {}),
                ('metadata', {'order_id': str(self.order.pk), 'attempt_id': str(uuid4())}),
                ('metadata', {'order_id': '999999', 'attempt_id': str(self.attempt.pk)}),
                ('client_reference_id', None), ('client_reference_id', '999999'),
                ('mode', 'subscription'), ('object', 'payment_intent')):
            with self.subTest(field=field, value=value):
                self.response.update(original)
                self.response[field] = value
                with self.assertRaisesRegex(ValueError, 'association'):
                    self.create_session()
                self.assert_effects(False)
        self.attempt.refresh_from_db()
        self.assertFalse(self.attempt.external_order_id)

    def test_prefetch_order_cannot_change_idempotent_lines_and_precise_quantity_totals(self):
        first = self.order.order_items.get()
        first.amount = 2
        first.subtotal = Decimal('20.00')
        first.save(update_fields=['amount', 'subtotal'])
        OrderItem.objects.create(id_order=self.order, product=self.product,
                                 product_name='Synthetic cents', amount=3,
                                 unit_price=Decimal('0.29'), subtotal=Decimal('0.87'))
        self.order.subtotal = Decimal('20.87')
        self.order.total = self.attempt.expected_total = Decimal('19.87')
        self.order.save(update_fields=['subtotal', 'total'])
        self.attempt.save(update_fields=['expected_total'])
        self.response['amount_total'] = 1987
        self.create_session()
        call = self.sdk.v1.checkout.sessions.create.call_args
        first_call = deepcopy((call.args, call.kwargs))
        prefetch_related_objects([self.order], Prefetch(
            'order_items', queryset=OrderItem.objects.order_by('-pk')))
        self.create_session()
        call = self.sdk.v1.checkout.sessions.create.call_args
        self.assertEqual(first_call, (call.args, call.kwargs))
        lines = first_call[0][0]['line_items']
        self.assertEqual([(line['price_data']['unit_amount'], line['quantity'])
                          for line in lines], [(1000, 2), (29, 3)])
        self.assertEqual(self.sdk.v1.coupons.create.call_args.args[0]['amount_off'], 100)
        self.assert_effects(False)

    def test_creation_rejection_keeps_pending_snapshot_and_safe_error_journal(self):
        self.sdk.v1.checkout.sessions.create.side_effect = stripe.InvalidRequestError(
            'Synthetic rejection; confidential provider body', 'line_items')
        with self.assertRaises(stripe.InvalidRequestError):
            self.create_session()
        self.attempt.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual((self.attempt.status, self.order.status), ('Pending', 'Pending'))
        entry = PaymentOperation.objects.get(attempt=self.attempt, action='stripe_create_uncertain')
        self.assertIn('InvalidRequestError', entry.note)
        self.assertNotIn('confidential', entry.note)
        self.assert_effects(False)

    def test_documented_snapshot_and_failed_then_paid_then_old_pending_fulfills_once(self):
        for event in (self.event('evt_declined', 'async_payment_failed', payment_status='unpaid'),
                      self.event('evt_success'),
                      self.event('evt_old_pending', payment_status='unpaid')):
            event.update(object='event', api_version='2026-09-30.endive')
            event['data']['object'].update(object='checkout.session', livemode=False,
                                          status='complete')
            self.assertEqual(self.deliver(event).status_code, 200)
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.status, 'Paid')
        self.assert_effects(True)
        self.assertFalse(Cart.objects.get(id_user=self.buyer).cart_items.exists())

    def test_unknown_attempt_and_missing_order_do_not_create_payment_evidence(self):
        for metadata in ({'order_id': str(self.order.pk), 'attempt_id': str(uuid4())},
                         {'order_id': '999999', 'attempt_id': str(self.attempt.pk)}):
            with self.subTest(metadata=metadata):
                self.assertEqual(self.deliver(self.event(metadata=metadata)).status_code, 400)
        self.assertFalse(PaymentEvent.objects.exists())
        self.assert_effects(False)

    def test_signed_payment_sends_real_application_buyer_and_admin_templates_once_locmem(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.deliver(self.event()).status_code, 200)
            self.assertEqual(self.deliver(self.event()).status_code, 200)
        # A third existing notice informs the administrator of low stock.
        notices = [message for message in mail.outbox if f'#{self.order.pk}' in message.subject]
        self.assertEqual(len(mail.outbox), 3)
        self.assertEqual(len(notices), 2)
        self.assertEqual(notices[0].to, [self.buyer.email])
        self.assertEqual(notices[1].to, ['local@example.invalid'])
        self.assertEqual(PaymentNotification.objects.get(order=self.order).status, 'Sent')
        self.assert_effects(True)

    def test_smtp_error_after_signed_confirmation_does_not_roll_back_or_resend(self):
        with patch('django.core.mail.backends.locmem.EmailBackend.send_messages',
                   side_effect=SMTPException('Synthetic SMTP failure')) as smtp:
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.deliver(self.event()).status_code, 200)
            calls_after_payment = smtp.call_count
            self.assertEqual(self.deliver(self.event()).status_code, 200)
            self.assertEqual(self.deliver(self.event('evt_second_success')).status_code, 200)
        self.assertEqual(calls_after_payment, 2)  # Low-stock notice plus buyer mail.
        self.assertEqual(smtp.call_count, calls_after_payment)
        notification = PaymentNotification.objects.get(order=self.order)
        self.assertEqual((notification.status, notification.attempts), ('Failed', 1))
        self.assertEqual(notification.last_error, 'SMTPException')
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.status, 'Paid')
        self.assert_effects(True)
