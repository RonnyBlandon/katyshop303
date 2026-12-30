"""Atomic, provider-independent fulfillment of verified captures."""

from collections import Counter
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from applications.cart.models import Cart, CartItem
from applications.points.models import PointsHistory, UserPoint
from applications.product.models import Product
from applications.user.models import User
from .functions import send_order_to_user
from .models import Order, PaymentAttempt, PaymentEvent, PaymentNotification, PaymentOperation


class PaymentValidationError(ValueError):
    pass


def renew_attempt(attempt_id, *, restart=False):
    """Return the current attempt or open a new one without erasing old identities."""
    candidate = PaymentAttempt.objects.select_related('order').get(pk=attempt_id)
    if (candidate.provider == 'Stripe' or candidate.order.payment_method == 'Stripe') and getattr(settings, 'STRIPE_RETIRED', True):
        raise PaymentValidationError('Historical Stripe orders require manual reconciliation.')
    with transaction.atomic():
        User.objects.select_for_update().get(pk=candidate.order.id_user_id)
        order = Order.objects.select_for_update().get(pk=candidate.order_id)
        if order.status not in ('Pending', 'Failed', 'Cancelled'):
            raise PaymentValidationError('Order is not eligible for another payment attempt.')
        current = PaymentAttempt.objects.select_for_update().filter(order=order).order_by('-created_at', '-pk').first()
        if current is None:
            raise PaymentValidationError('Order has no payment attempt.')
        if current.status == 'Pending' and (not restart or not current.external_order_id):
            return current
        if current.status not in ('Pending', 'Failed', 'Cancelled', 'Expired'):
            raise PaymentValidationError('Payment requires manual review.')
        if current.status == 'Pending':
            current.status = 'Cancelled'
            current.review_reason = 'Buyer requested a new attempt; old payment may still arrive.'
            current.save(update_fields=['status', 'review_reason'])
        fresh = PaymentAttempt.objects.create(
            order=order, provider=order.payment_method,
            expected_total=order.total, currency=current.currency)
        PaymentOperation.objects.create(
            order=order, attempt=current, actor_id=order.id_user_id,
            action='attempt_renewed',
            note=f'New attempt {fresh.pk} after {current.status}; external identity preserved.')
        if order.status != 'Pending':
            order.status = 'Pending'
            order.save(update_fields=['status'])
        return fresh


def _notification(order_id):
    with transaction.atomic():
        notification = PaymentNotification.objects.select_for_update().get(order_id=order_id)
        if notification.status != 'Pending':
            return
        notification.status = 'Sending'
        notification.attempts += 1
        notification.sending_started_at = timezone.now()
        notification.save(update_fields=['status', 'attempts', 'sending_started_at'])
    try:
        send_order_to_user(Order.objects.get(pk=order_id))
    except Exception as exc:
        PaymentNotification.objects.filter(order_id=order_id, status='Sending').update(
            status='Failed', last_error=type(exc).__name__[:200])
    else:
        PaymentNotification.objects.filter(order_id=order_id, status='Sending').update(
            status='Sent', last_error='')


def retry_failed_notification(order_id, delivery_check_id):
    """Explicit operator retry; automatic event retries never resend mail."""
    with transaction.atomic():
        notification = PaymentNotification.objects.select_for_update().get(order_id=order_id)
        if notification.status != 'Failed':
            return False
        check = PaymentOperation.objects.filter(
            pk=delivery_check_id, order_id=order_id,
            action='mail_verified_not_delivered').first()
        if (check is None or not check.note.strip() or
                (notification.sending_started_at and
                 check.created_at < notification.sending_started_at)):
            return False
        notification.status = 'Pending'
        notification.save(update_fields=['status'])
        transaction.on_commit(lambda: _notification(order_id))
    return True


def _mark_review(attempt, order, reason):
    attempt.status = 'Review'
    attempt.review_reason = reason
    attempt.save(update_fields=['status', 'review_reason', 'external_order_id', 'transaction_id'])
    if order.status not in ('On hold', 'Shipped', 'Refunded'):
        order.status = 'Review'
        order.save(update_fields=['status'])


def _event(attempt, external_event_id, result):
    if external_event_id:
        PaymentEvent.objects.create(attempt=attempt, provider=attempt.provider,
                                    external_event_id=external_event_id, result=result)


def _conflicting_capture(attempt, external_event_id, transaction_id, amount, currency):
    if PaymentEvent.objects.filter(attempt=attempt, result='review',
                                   transaction_id=transaction_id).exists():
        return 'duplicate'
    PaymentEvent.objects.create(
        attempt=attempt, provider=attempt.provider,
        external_event_id=external_event_id or None, result='review',
        transaction_id=transaction_id, amount=str(amount)[:64] if amount is not None else '',
        currency=str(currency)[:16] if currency is not None else '',
        review_reason='Different capture identity received after this attempt was paid.')
    return 'review'


def _late_nonpaid_outcome(attempt, external_event_id, outcome, transaction_id,
                          amount, currency):
    evidence = PaymentEvent.objects.filter(
        attempt=attempt, result=outcome, transaction_id=transaction_id,
        amount=str(amount)[:64] if amount is not None else '',
        currency=str(currency)[:16] if currency is not None else '')
    if not external_event_id and evidence.exists():
        return
    PaymentEvent.objects.create(
        attempt=attempt, provider=attempt.provider,
        external_event_id=external_event_id or None, result=outcome,
        transaction_id=transaction_id,
        amount=str(amount)[:64] if amount is not None else '',
        currency=str(currency)[:16] if currency is not None else '',
        review_reason='Non-paid outcome received after confirmed payment; original capture unchanged.')


def flag_payment_for_review(attempt_id, reason, *, transaction_id=''):
    candidate = PaymentAttempt.objects.select_related('order').get(pk=attempt_id)
    with transaction.atomic():
        User.objects.select_for_update().get(pk=candidate.order.id_user_id)
        attempt = PaymentAttempt.objects.select_for_update().get(pk=attempt_id)
        order = Order.objects.select_for_update().get(pk=attempt.order_id)
        if attempt.status != 'Paid':
            if transaction_id:
                if (len(transaction_id) <= 50 and not attempt.transaction_id and
                        not PaymentAttempt.objects.filter(
                            provider=attempt.provider, transaction_id=transaction_id
                        ).exclude(pk=attempt.pk).exists()):
                    attempt.transaction_id = transaction_id
                if not PaymentEvent.objects.filter(
                        attempt=attempt, result='review',
                        transaction_id=transaction_id).exists():
                    PaymentEvent.objects.create(
                        attempt=attempt, provider=attempt.provider, result='review',
                        transaction_id=transaction_id[:128],
                        review_reason=reason[:200])
            _mark_review(attempt, order, reason[:200])
    return 'review'


def process_verified_payment(attempt_id, *, provider, external_order_id, transaction_id='',
                             amount=None, currency='USD', external_event_id=None,
                             outcome='paid', merchant_id=None):
    """Persist one verified provider outcome; never contact a provider here."""
    transaction_id = str(transaction_id) if transaction_id else ''
    if not external_order_id or (outcome == 'paid' and not transaction_id):
        raise PaymentValidationError('External payment identity is missing.')
    if provider == 'Stripe' and not external_event_id:
        raise PaymentValidationError('Stripe event identity is missing.')
    if transaction_id and len(str(transaction_id)) > 50:
        raise PaymentValidationError('Transaction identity is too long.')
    if outcome not in ('paid', 'pending', 'failed', 'cancelled', 'expired'):
        raise PaymentValidationError('Unsupported payment outcome.')
    try:
        paid_amount = Decimal(str(amount)) if amount is not None else None
    except (InvalidOperation, TypeError):
        paid_amount = None
    candidate = PaymentAttempt.objects.select_related('order').get(pk=attempt_id)
    with transaction.atomic():
        User.objects.select_for_update().get(pk=candidate.order.id_user_id)
        attempt = PaymentAttempt.objects.select_for_update().get(pk=attempt_id)
        order = Order.objects.select_for_update().get(pk=attempt.order_id)
        if attempt.provider != provider or order.payment_method != provider:
            raise PaymentValidationError('Provider does not match the order.')
        if attempt.external_order_id and attempt.external_order_id != external_order_id:
            raise PaymentValidationError('External order does not match this attempt.')
        if external_event_id:
            previous = PaymentEvent.objects.filter(provider=provider,
                                                   external_event_id=external_event_id).first()
            if previous:
                if previous.attempt_id != attempt.pk:
                    raise PaymentValidationError('Event belongs to another payment.')
                return 'duplicate'
        if PaymentAttempt.objects.filter(
                provider=provider, external_order_id=external_order_id).exclude(pk=attempt.pk).exists():
            _mark_review(attempt, order, 'External order is already linked to another payment.')
            _event(attempt, external_event_id, 'review')
            return 'review'
        if not attempt.external_order_id:
            attempt.external_order_id = external_order_id
        if attempt.status == 'Paid':
            if (outcome == 'paid' and transaction_id and attempt.transaction_id and
                    transaction_id != attempt.transaction_id):
                return _conflicting_capture(attempt, external_event_id,
                                            transaction_id, amount, currency)
            if outcome != 'paid':
                _late_nonpaid_outcome(attempt, external_event_id, outcome,
                                      transaction_id, amount, currency)
                return 'duplicate'
            _event(attempt, external_event_id, 'duplicate')
            return 'duplicate'
        if order.status in ('On hold', 'Shipped', 'Refunded'):
            if outcome == 'paid':
                if PaymentAttempt.objects.filter(provider=provider, transaction_id=transaction_id).exclude(pk=attempt.pk).exists():
                    _event(attempt, external_event_id, 'review')
                    return 'review'
                attempt.transaction_id = transaction_id
                _mark_review(attempt, order, 'Additional captured payment for an already paid order.')
                _event(attempt, external_event_id, 'review')
                return 'review'
            if outcome in ('failed', 'cancelled', 'expired'):
                attempt.status = {'failed': 'Failed', 'cancelled': 'Cancelled',
                                  'expired': 'Expired'}[outcome]
            attempt.save(update_fields=['external_order_id', 'status'])
            _event(attempt, external_event_id, 'duplicate')
            return 'duplicate'
        if attempt.status == 'Review':
            _event(attempt, external_event_id, 'review')
            return 'review'
        if (provider == 'Paypal' and outcome == 'paid' and attempt.transaction_id and
                attempt.transaction_id != transaction_id):
            _mark_review(attempt, order, 'PayPal capture identity changed after a pending result.')
            _event(attempt, external_event_id, 'review')
            return 'review'
        if outcome != 'paid':
            if outcome in ('failed', 'cancelled', 'expired'):
                attempt.status = {'failed': 'Failed', 'cancelled': 'Cancelled',
                                  'expired': 'Expired'}[outcome]
                # Another attempt may already be active for this order.
                if not PaymentAttempt.objects.filter(order=order, status='Pending').exclude(pk=attempt.pk).exists():
                    order.status = 'Pending'
                    order.save(update_fields=['status'])
            fields = ['external_order_id', 'status']
            if (provider == 'Paypal' and outcome == 'pending' and transaction_id and
                    not attempt.transaction_id):
                attempt.transaction_id = transaction_id
                fields.append('transaction_id')
            attempt.save(update_fields=fields)
            _event(attempt, external_event_id, outcome)
            return outcome
        if PaymentAttempt.objects.filter(
                provider=provider, transaction_id=transaction_id).exclude(pk=attempt.pk).exists():
            _mark_review(attempt, order, 'Capture is already linked to another payment.')
            _event(attempt, external_event_id, 'review')
            return 'review'
        attempt.transaction_id = transaction_id
        if (provider == 'Paypal' and (not attempt.merchant_id or merchant_id != attempt.merchant_id)):
            _mark_review(attempt, order, 'PayPal merchant identity differs from the expected payee.')
            _event(attempt, external_event_id, 'review')
            return 'review'
        if (paid_amount is None or not paid_amount.is_finite() or
                paid_amount != attempt.expected_total or
                str(currency).upper() != attempt.currency or
                order.total != attempt.expected_total):
            _mark_review(attempt, order, 'Captured amount or currency differs from the order.')
            _event(attempt, external_event_id, 'review')
            return 'review'
        items = list(order.order_items.order_by('product_id', 'pk'))
        quantities = Counter()
        for item in items:
            if item.product_id is None or item.amount <= 0:
                _mark_review(attempt, order, 'Order item has no valid product reference.')
                _event(attempt, external_event_id, 'review')
                return 'review'
            quantities[item.product_id] += item.amount
        if not quantities:
            _mark_review(attempt, order, 'Order has no items.')
            _event(attempt, external_event_id, 'review')
            return 'review'
        products = Product.objects.select_for_update().in_bulk(sorted(quantities))
        for pk, quantity in quantities.items():
            product = products.get(pk)
            if (product is None or not product.active or not product.stock or
                    (product.amount_stock is not None and product.amount_stock < quantity)):
                _mark_review(attempt, order, 'Product unavailable after capture.')
                _event(attempt, external_event_id, 'review')
                return 'review'
        balance = UserPoint.objects.select_for_update().filter(id_user_id=order.id_user_id).first()
        if balance and balance.points < 0:
            _mark_review(attempt, order, 'Points balance is invalid.')
            _event(attempt, external_event_id, 'review')
            return 'review'
        if order.points_to_redeem and (
                balance is None or balance.points < order.points_to_redeem):
            _mark_review(attempt, order, 'Points balance insufficient after capture.')
            _event(attempt, external_event_id, 'review')
            return 'review'
        if balance is None:
            balance = UserPoint.objects.create(id_user_id=order.id_user_id)
        if balance.points - order.points_to_redeem + order.points_to_earn > 2147483647:
            _mark_review(attempt, order, 'Points balance would exceed supported range.')
            _event(attempt, external_event_id, 'review')
            return 'review'
        for pk, quantity in quantities.items():
            product = products[pk]
            if product.amount_stock is not None:
                product.amount_stock -= quantity
                if product.amount_stock == 0:
                    product.stock = False
                product.save(update_fields=['amount_stock', 'stock'])
        balance.points = balance.points - order.points_to_redeem + order.points_to_earn
        balance.save(update_fields=['points'])
        if order.points_to_redeem:
            PointsHistory.objects.create(
                points=-order.points_to_redeem, event='Redeemed Points',
                id_order=order, date=timezone.now(), user_points=balance)
        if order.points_to_earn:
            PointsHistory.objects.create(
                points=order.points_to_earn, event='Points Earned For Purchase',
                id_order=order, date=timezone.now(), user_points=balance)
        carts = list(Cart.objects.select_for_update().filter(id_user_id=order.id_user_id)[:2])
        if len(carts) == 1:
            cart = carts[0]
            for pk, quantity in quantities.items():
                cart_items = list(CartItem.objects.filter(id_cart=cart, product_id=pk))
                if len(cart_items) == 1:
                    cart_item = cart_items[0]
                    remaining = cart_item.amount - quantity
                    if remaining <= 0:
                        cart_item.delete()
                    else:
                        cart_item.amount = remaining
                        cart_item.subtotal = products[pk].price * remaining
                        cart_item.save(update_fields=['amount', 'subtotal'])
            cart.points_to_redeem = 0
            cart.discount = Decimal('0.00')
            cart.subtotal = sum((item.product.price * item.amount
                                 for item in cart.cart_items.select_related('product')
                                 if item.amount > 0), Decimal('0.00'))
            cart.total = cart.subtotal
            cart.save(update_fields=['points_to_redeem', 'discount', 'subtotal', 'total'])
        attempt.status = 'Paid'
        attempt.review_reason = ''
        attempt.save(update_fields=['external_order_id', 'transaction_id', 'status', 'review_reason'])
        order.status = 'On hold'
        order.transaction_id = transaction_id
        order.save(update_fields=['status', 'transaction_id'])
        _event(attempt, external_event_id, 'paid')
        PaymentNotification.objects.get_or_create(order=order)
        transaction.on_commit(lambda: _notification(order.pk))
        return 'paid'
