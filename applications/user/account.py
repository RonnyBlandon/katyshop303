"""Read-only presentation of a buyer's orders; no provider operations."""
from django.conf import settings
from decimal import Decimal
from django.db.models import Exists, OuterRef, Subquery, Sum, Value, DecimalField
from django.db.models.functions import Coalesce
from django.utils.translation import gettext_lazy as _
from django.utils.http import url_has_allowed_host_and_scheme

from applications.order.models import PaymentAttempt, PaymentEvent, PaymentRefund


def account_orders(queryset):
    attempts = PaymentAttempt.objects.filter(order_id=OuterRef('pk'))
    latest = attempts.order_by('-created_at', '-pk')
    refunds = PaymentRefund.objects.filter(attempt__order_id=OuterRef('pk'), status='Completed').order_by().values('attempt__order_id').annotate(total=Sum('amount')).values('total')
    return queryset.annotate(
        refunded_total=(Value(Decimal('0.00'), output_field=DecimalField(max_digits=8, decimal_places=2))
                        if getattr(settings, 'HISTORICAL_DATA', False) else
                        Coalesce(Subquery(refunds[:1]), Value(Decimal('0.00')), output_field=DecimalField(max_digits=8, decimal_places=2))),
        latest_attempt_id=Subquery(latest.values('pk')[:1]),
        latest_payment_status=Subquery(latest.values('status')[:1]),
        display_currency=Subquery(latest.values('currency')[:1]),
        has_paid_attempt=Exists(attempts.filter(status='Paid')),
        has_review_attempt=Exists(attempts.filter(status='Review')),
        has_review_event=Exists(PaymentEvent.objects.filter(attempt__order_id=OuterRef('pk'), result='review')),
    )


def present_order(order):
    status = order.latest_payment_status
    order.payment_tone = 'neutral'
    if order.status == 'Refunded' and not order.has_review_attempt:
        order.payment_label = _('Refunded')
    elif order.status == 'Review' or order.has_review_attempt or order.has_review_event:
        order.payment_label = _('Payment requires review')
        order.payment_tone = 'warning'
    elif getattr(order, 'refunded_total', 0) > 0:
        order.payment_label = _('Partially refunded')
        order.payment_tone = 'neutral'
    elif order.has_paid_attempt or (order.transaction_id and order.status in ('On hold', 'Shipped')):
        order.payment_label = _('Payment completed')
        order.payment_tone = 'success'
    elif status == 'Failed' or (not status and order.status == 'Failed'):
        order.payment_label = _('Payment failed')
        order.payment_tone = 'danger'
    elif status == 'Cancelled':
        order.payment_label = _('Payment cancelled')
    elif status == 'Expired':
        order.payment_label = _('Payment expired')
    elif status == 'Pending' or (not status and order.status == 'Pending'):
        order.payment_label = _('Payment pending')
        order.payment_tone = 'warning'
    else:
        order.payment_label = _('Payment information unavailable')
    order.can_resume_payment = bool(
        order.latest_attempt_id and order.status == 'Pending' and
        (order.payment_method != 'Stripe' or not getattr(settings, 'STRIPE_RETIRED', True)) and
        status in ('Pending', 'Failed', 'Cancelled', 'Expired') and
        not order.has_paid_attempt and not order.has_review_attempt and not order.has_review_event)
    order.display_currency = order.display_currency or 'USD'
    order.status_tone = {'On hold': 'neutral', 'Shipped': 'success', 'Review': 'warning',
                         'Pending': 'warning', 'Failed': 'danger'}.get(order.status, 'neutral')
    return order


def safe_tracking_url(url):
    # Stored historical URLs are untrusted even if the model is a URLField.
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(url)
        return url if (parts.scheme in ('http', 'https') and parts.netloc and
                       not parts.username and not parts.password and
                       url_has_allowed_host_and_scheme(url, {parts.netloc})) else ''
    except ValueError:
        return ''
