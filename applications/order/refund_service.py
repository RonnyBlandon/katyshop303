"""Refunds for verified PayPal captures. Original order/payment records remain intact."""
from collections import Counter
from decimal import Decimal, InvalidOperation, ROUND_DOWN
import logging
import requests
from urllib.parse import urlsplit
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from applications.points.models import PointsHistory, UserPoint
from applications.product.models import Product
from applications.user.models import User
from katyshop303.local_commercial import require_local_payment_attempt
from .models import Order, PaymentAttempt, PaymentRefund
from .paypal import Paypal, valid_paypal_id
from .payment_service import PaymentValidationError

logger = logging.getLogger(__name__)
OPEN = ('Requested', 'Pending', 'Review')
CENT = Decimal('0.01')


def can_refund(user):
    return user.is_staff and (user.is_superuser or user.has_perm('order.add_paymentrefund'))


def paid_attempt(order):
    if getattr(settings, 'HISTORICAL_DATA', False):
        raise PaymentValidationError('Historical data is read-only.')
    matches = list(order.payment_attempts.filter(provider='Paypal', status='Paid',
        transaction_id=order.transaction_id).exclude(transaction_id__isnull=True).exclude(transaction_id='')[:2])
    if (order.payment_method != 'Paypal' or order.status not in ('On hold', 'Shipped', 'Refunded')
            or len(matches) != 1 or matches[0].expected_total != order.total):
        raise PaymentValidationError('No verified, refundable PayPal capture for this order.')
    attempt = matches[0]
    require_local_payment_attempt(attempt)
    return attempt


def amount_value(value):
    try:
        value = Decimal(str(value))
        if not value.is_finite() or value <= 0 or value.quantize(CENT) != value:
            raise ValueError()
        return value.quantize(CENT)
    except (InvalidOperation, ValueError, TypeError):
        raise PaymentValidationError('Enter a positive amount with at most two decimals.') from None


def refund_total(order):
    return PaymentRefund.objects.filter(attempt__order=order, status='Completed').aggregate(
        total=Sum('amount'))['total'] or Decimal('0.00')


def returned_quantities(order):
    totals = Counter()
    for entry in PaymentRefund.objects.filter(attempt__order=order, status__in=('Completed', *OPEN)):
        totals.update({str(k): v for k, v in entry.stock_returns.items()})
    return totals


def _validate_returns(order, stock_returns):
    if not isinstance(stock_returns, dict):
        raise PaymentValidationError('Invalid returned units.')
    used = returned_quantities(order)
    items = {str(i.pk): i for i in order.order_items.all()}
    clean = {}
    for key, value in stock_returns.items():
        key = str(key)
        if type(value) is not int or value < 0 or key not in items:
            raise PaymentValidationError('Invalid returned units.')
        if value > 0:
            item = items[key]
            if value + used[key] > item.amount or item.product_id is None:
                raise PaymentValidationError('Returned units exceed the original available order quantity.')
            clean[key] = value
    return clean


def reserve_refund(order_id, *, request_id, actor, amount, reason, stock_returns):
    """Reserve the amount before sending a request; a repeated form never refunds twice."""
    if not can_refund(actor):
        raise PaymentValidationError('Refund permission is required.')
    try:
        request_id = UUID(str(request_id))
    except (ValueError, TypeError):
        raise PaymentValidationError('Invalid request identity.') from None
    amount = amount_value(amount)
    reason = str(reason or '').strip()
    if not reason or len(reason) > 255:
        raise PaymentValidationError('A refund reason is required (maximum 255 characters).')
    owner_id = Order.objects.values_list('id_user_id', flat=True).get(pk=order_id)
    with transaction.atomic():
        User.objects.select_for_update().get(pk=owner_id)
        order = Order.objects.select_for_update().get(pk=order_id)
        attempt = paid_attempt(order)
        existing = PaymentRefund.objects.filter(pk=request_id).first()
        if existing:
            if (existing.attempt_id != attempt.pk or existing.actor_id != actor.pk or
                    existing.amount != amount or existing.reason != reason or
                    existing.stock_returns != stock_returns):
                raise PaymentValidationError('This request identity belongs to different refund details.')
            return existing, False
        if order.status == 'Refunded' or PaymentRefund.objects.filter(attempt__order=order, status__in=OPEN).exists():
            raise PaymentValidationError('Resolve the existing refund before requesting another.')
        remaining = order.total - refund_total(order)
        if amount > remaining:
            raise PaymentValidationError('Refund exceeds the remaining amount paid.')
        returns = _validate_returns(order, stock_returns)
        refund = PaymentRefund.objects.create(pk=request_id, attempt=attempt, actor=actor,
            amount=amount, currency=attempt.currency, reason=reason, stock_returns=returns)
    return refund, True


def _capture_id(data):
    # Only interpret a known PayPal API link; never request a URL from an event.
    ids = set()
    for link in data.get('links') or []:
        if link.get('rel') != 'up':
            continue
        parts = urlsplit(link.get('href', ''))
        prefix = '/v2/payments/captures/'
        if (parts.scheme == 'https' and parts.hostname in (
                'api.paypal.com', 'api-m.paypal.com', 'api.sandbox.paypal.com', 'api-m.sandbox.paypal.com')
                and parts.path.startswith(prefix) and valid_paypal_id(parts.path[len(prefix):])):
            ids.add(parts.path[len(prefix):])
    if len(ids) != 1:
        raise PaymentValidationError('PayPal did not identify the original capture.')
    return ids.pop()


def _review(refund, note):
    refund.status = 'Review'
    refund.review_note = note[:255]
    refund.save(update_fields=['status', 'review_note'])
    return refund


def _complete(refund, order):
    completed = list(PaymentRefund.objects.filter(attempt__order=order, status='Completed').exclude(pk=refund.pk))
    total_before = sum((r.amount for r in completed), Decimal('0.00'))
    cumulative = total_before + refund.amount
    if cumulative > order.total or order.total <= 0:
        return _review(refund, 'Provider confirmed an amount exceeding the local refundable balance.')
    # Cumulative proportional rounding gives the exact original points on final refund.
    target = lambda points: int((Decimal(points) * cumulative / order.total).to_integral_value(rounding=ROUND_DOWN))
    restored = target(order.points_to_redeem) - sum(r.points_restored for r in completed)
    revoke_due = target(order.points_to_earn) - sum(r.points_revoked + r.points_unrecovered for r in completed)
    if restored < 0 or revoke_due < 0:
        return _review(refund, 'Prior points adjustments require reconciliation.')
    balance, _ = UserPoint.objects.select_for_update().get_or_create(id_user_id=order.id_user_id)
    if balance.points < 0 or balance.points + restored > 2147483647:
        return _review(refund, 'Points balance needs manual reconciliation.')
    revoked = min(revoke_due, balance.points + restored)
    # Actual returns, not the cash amount, control stock. Preserve original order items.
    items = {str(i.pk): i for i in order.order_items.all()}
    previous_returns = Counter()
    for prior in completed:
        previous_returns.update(prior.stock_returns)
    quantities = Counter()
    skipped = []
    for key, quantity in refund.stock_returns.items():
        item = items.get(key)
        if not item or type(quantity) is not int or quantity <= 0 or quantity + previous_returns[key] > item.amount:
            return _review(refund, 'Returned quantities differ from the order snapshot.')
        if item.product_id is not None:
            quantities[item.product_id] += quantity
        else:
            skipped.append(key)
    products = Product.objects.select_for_update().in_bulk(sorted(quantities))
    if any(p.amount_stock is not None and p.amount_stock + quantities[pk] > 2147483647
           for pk, p in products.items()):
        return _review(refund, 'Stock requires manual reconciliation.')
    for pk, qty in quantities.items():
        product = products.get(pk)
        if product is None:
            skipped.append(str(pk))
        elif product.amount_stock is not None:
            was_empty = product.amount_stock == 0
            product.amount_stock += qty
            if was_empty and product.active:
                product.stock = True
            product.save(update_fields=['amount_stock', 'stock'])
    balance.points += restored - revoked
    balance.save(update_fields=['points'])
    now = timezone.now()
    if restored:
        PointsHistory.objects.create(user_points=balance, id_order=order,
            event='Refund points restored', points=restored, date=now)
    if revoked:
        PointsHistory.objects.create(user_points=balance, id_order=order,
            event='Refund points reversed', points=-revoked, date=now)
    refund.points_restored = restored
    refund.points_revoked = revoked
    refund.points_unrecovered = revoke_due - revoked
    refund.status = 'Completed'
    refund.completed_at = now
    refund.review_note = 'Deleted product: restock needs manual review.' if skipped else ''
    refund.save(update_fields=['status', 'completed_at', 'points_restored', 'points_revoked',
                               'points_unrecovered', 'review_note'])
    if cumulative == order.total:
        order.status = 'Refunded'
        order.save(update_fields=['status'])
    transaction.on_commit(lambda: notify_refund(refund.pk), robust=True)
    return refund


def reconcile_refund(refund_id, *, provider=None, expected_order_id=None):
    """Read a real refund from PayPal; shared by admin, initial response and signed webhook."""
    provider = provider or Paypal()
    data = provider.refund_details(refund_id)
    capture_id = _capture_id(data)
    attempt = PaymentAttempt.objects.select_related('order__id_user').filter(
        provider='Paypal', transaction_id=capture_id).first()
    if not attempt:
        if expected_order_id is not None:
            raise PaymentValidationError('Refund does not belong to this order.')
        return None
    if expected_order_id is not None and attempt.order_id != expected_order_id:
        raise PaymentValidationError('Refund does not belong to this order.')
    if paid_attempt(attempt.order).pk != attempt.pk:
        raise PaymentValidationError('Refund does not match the verified capture.')
    provider.verify_refund_capture(attempt)
    amount = amount_value(data.get('amount', {}).get('value'))
    currency = data.get('amount', {}).get('currency_code')
    if currency != attempt.currency:
        raise PaymentValidationError('Refund currency differs from the original payment.')
    remote_status = data.get('status')
    if remote_status not in ('COMPLETED', 'PENDING', 'FAILED', 'CANCELLED'):
        raise PaymentValidationError('Unsupported PayPal refund state.')
    with transaction.atomic():
        User.objects.select_for_update().get(pk=attempt.order.id_user_id)
        order = Order.objects.select_for_update().get(pk=attempt.order_id)
        attempt = PaymentAttempt.objects.select_for_update().get(pk=attempt.pk)
        refund = PaymentRefund.objects.filter(provider_refund_id=refund_id).first()
        invoice = data.get('invoice_id') or ''
        if not refund and invoice.startswith('K303R-'):
            try:
                request_id = UUID(invoice[6:])
            except ValueError:
                raise PaymentValidationError('Refund request identity is invalid.') from None
            refund = PaymentRefund.objects.filter(pk=request_id).first()
            if refund is None:
                raise PaymentValidationError('Refund request is not known locally.')
        if refund is None:
            # Dashboard refunds have no local physical-return instructions.
            refund = PaymentRefund.objects.create(attempt=attempt, amount=amount, currency=currency,
                reason='Refund issued in PayPal', provider_refund_id=refund_id, status='Pending')
        elif (refund.attempt_id != attempt.pk or refund.amount != amount or refund.currency != currency
              or refund.provider_refund_id not in (None, refund_id)):
            raise PaymentValidationError('Refund identity or amount differs from the saved request.')
        if refund.provider_refund_id is None:
            refund.provider_refund_id = refund_id
            refund.save(update_fields=['provider_refund_id'])
        if refund.status == 'Completed':
            return refund
        if remote_status == 'COMPLETED':
            return _complete(refund, order)
        refund.status = 'Pending' if remote_status == 'PENDING' else 'Failed'
        refund.review_note = ''
        refund.save(update_fields=['status', 'review_note'])
        return refund


def submit_refund(refund):
    """Send only a freshly reserved request. Uncertain outcomes are never blindly retried."""
    if refund.status != 'Requested' or refund.provider_refund_id:
        return refund
    # Claim before I/O; a second worker cannot issue the request again.
    if not PaymentRefund.objects.filter(pk=refund.pk, status='Requested').update(status='Pending'):
        return PaymentRefund.objects.get(pk=refund.pk)
    try:
        provider = Paypal()
        paid_attempt(refund.attempt.order)
        capture, remote_refunds = provider.verify_refund_capture(refund.attempt)
        if capture.get('status') == 'REFUNDED':
            raise PaymentValidationError('Original capture is already fully refunded; reconcile PayPal first.')
        known = set(PaymentRefund.objects.filter(attempt=refund.attempt, status='Completed')
                    .values_list('provider_refund_id', flat=True))
        if any(r.get('id') not in known for r in remote_refunds if r.get('status') != 'FAILED'):
            raise PaymentValidationError('Existing PayPal refunds must be reconciled first.')
    except Exception as exc:
        # No refund request has been sent; this is safe to mark failed.
        PaymentRefund.objects.filter(pk=refund.pk, status='Pending').update(
            status='Failed', review_note='Refund not requested: verify the original capture and existing refunds.')
        logger.warning('Refund precheck unavailable: %s', type(exc).__name__)
        return PaymentRefund.objects.get(pk=refund.pk)
    try:
        remote_id = provider.refund_capture(refund)
        # The webhook may have reconciled this response before the POST returned.
        locked = PaymentRefund.objects.get(pk=refund.pk)
        if locked.provider_refund_id and locked.provider_refund_id != remote_id:
            raise PaymentValidationError('Provider returned a different refund identity.')
        PaymentRefund.objects.filter(pk=refund.pk, provider_refund_id__isnull=True).update(provider_refund_id=remote_id)
        return reconcile_refund(remote_id, provider=provider, expected_order_id=refund.attempt.order_id)
    except Exception as exc:
        # A definitive permission rejection without a refund ID did not send funds.
        denied = False
        if isinstance(exc, requests.HTTPError) and exc.response is not None and exc.response.status_code == 403:
            try:
                error = exc.response.json()
                denied = error.get('name') == 'NOT_AUTHORIZED' and any(
                    d.get('issue') == 'PERMISSION_DENIED' for d in error.get('details', []))
            except (ValueError, TypeError, AttributeError):
                pass
        if denied and PaymentRefund.objects.filter(pk=refund.pk, provider_refund_id__isnull=True, status='Pending').update(
                status='Failed', review_note='PayPal rejected refund permission; no refund ID was issued.'):
            return PaymentRefund.objects.get(pk=refund.pk)
        PaymentRefund.objects.filter(pk=refund.pk).exclude(status='Completed').update(
            status='Review', review_note='PayPal response uncertain. Verify the refund in PayPal before retrying.')
        logger.warning('Refund result requires review: %s', type(exc).__name__)
        return PaymentRefund.objects.get(pk=refund.pk)


def notify_refund(refund_id):
    """Separate delivery states prevent repeat webhooks from resending either email."""
    from .functions import refund_receipt
    for field, admin in (('customer_mail', False), ('admin_mail', True)):
        if not PaymentRefund.objects.filter(pk=refund_id, status='Completed', **{field: 'Pending'}).update(**{field: 'Sending'}):
            continue
        try:
            refund = PaymentRefund.objects.select_related('attempt__order__id_user').get(pk=refund_id)
            if refund_receipt(refund, admin=admin).send() != 1:
                raise ValueError('Email backend did not accept refund confirmation.')
        except Exception as exc:
            logger.warning('Refund email delivery unavailable: %s', type(exc).__name__)
            PaymentRefund.objects.filter(pk=refund_id).update(**{field: 'Failed'})
        else:
            PaymentRefund.objects.filter(pk=refund_id).update(**{field: 'Sent'})
