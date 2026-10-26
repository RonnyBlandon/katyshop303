"""Stripe Checkout creation for an identified local payment attempt."""

import os
import stripe
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from urllib.parse import urlparse
from django.conf import settings
from django.utils import timezone as django_timezone
from katyshop303.settings.base import get_secret
from .models import PaymentOperation


def _value(data, key):
    return data.get(key) if isinstance(data, dict) else getattr(data, key, None)


def stripe_environment():
    environment = getattr(settings, 'STRIPE_ENVIRONMENT', '')
    if environment not in ('test', 'live'):
        raise ValueError('Stripe environment must be selected explicitly.')
    if settings.SETTINGS_MODULE != 'katyshop303.settings.prod' and environment != 'test':
        raise ValueError('Live Stripe is forbidden outside production settings.')
    return environment


def stripe_calls_enabled():
    module = settings.SETTINGS_MODULE
    if module == 'katyshop303.settings.postgres_sandbox':
        return os.environ.get('KATYSHOP303_SANDBOX_PROVIDER_CALLS') == '1'
    if module == 'katyshop303.settings.postgres_stripe_test':
        return os.environ.get('KATYSHOP303_STRIPE_TEST_PROVIDER_CALLS') == '1'
    return True


class Stripe:
    def __init__(self):
        environment = stripe_environment()
        if not stripe_calls_enabled():
            raise ValueError('Sandbox provider calls require an explicit local enable flag.')
        key = get_secret(f'STRIPE_{environment.upper()}_PRIVATE_KEY')
        if not isinstance(key, str) or not key.startswith('sk_' + environment + '_'):
            raise ValueError('Stripe key does not match the selected environment.')
        self.environment = environment
        self.client = stripe.StripeClient(key)

    def create_order(self, order, attempt, return_url, cancel_url=None):
        if (attempt.provider != 'Stripe' or order.payment_method != 'Stripe' or
                attempt.order_id != order.pk or attempt.currency != 'USD' or
                attempt.expected_total != order.total or order.total <= 0):
            raise ValueError('Stripe order and attempt snapshot differ.')
        # An older uncertain request might have lost its provider idempotency key.
        # Conservatively include legacy attempts with no operation journal.
        if attempt.created_at <= django_timezone.now() - timedelta(hours=24):
            raise ValueError('Stripe creation requires manual reconciliation after 24 hours.')
        self._operation(order, attempt, 'stripe_create_started')
        try:
            return self._create_order(order, attempt, return_url, cancel_url)
        except Exception as error:
            self._operation(order, attempt, 'stripe_create_uncertain', type(error).__name__)
            raise

    def _operation(self, order, attempt, action, detail=''):
        PaymentOperation.objects.create(
            order=order, attempt=attempt, actor_id=order.id_user_id, action=action,
            note=(f'environment={self.environment}; '
                  f'session_key=katyshop303-session-{attempt.pk}; '
                  f'coupon_key=katyshop303-coupon-{attempt.pk}; {detail}'))

    def _create_order(self, order, attempt, return_url, cancel_url):
        order_items = list(order.order_items.all())
        if (not order_items or any(
                item.amount <= 0 or item.unit_price < 0 or
                item.unit_price * 100 != int(item.unit_price * 100) or
                item.subtotal != item.unit_price * item.amount for item in order_items) or
                order.discount < 0 or
                sum((item.subtotal for item in order_items), Decimal('0')) - order.discount != order.total):
            raise ValueError('Stripe order items do not match the snapshot.')
        items = [{
            'price_data': {
                'currency': 'usd',
                'product_data': {'name': item.product_name},
                'unit_amount': int(item.unit_price * 100),
            },
            'quantity': item.amount,
        } for item in order_items]
        params = {
            'mode': 'payment',
            'payment_method_types': ['card'],
            'line_items': items,
            'customer_email': order.id_user.email,
            'client_reference_id': str(order.pk),
            'metadata': {'order_id': str(order.pk), 'attempt_id': str(attempt.pk)},
            'success_url': return_url,
            'cancel_url': cancel_url or return_url,
        }
        if order.discount > 0:
            coupon_id = attempt.coupon_id
            if not coupon_id:
                coupon = self.client.v1.coupons.create(
                    {'amount_off': int(order.discount * 100), 'currency': 'usd',
                     'duration': 'once', 'name': 'Points Discount'},
                    options={'idempotency_key': f'katyshop303-coupon-{attempt.pk}'})
                coupon_id = _value(coupon, 'id')
                if not coupon_id:
                    raise ValueError('Stripe coupon has no ID.')
                attempt.coupon_id = coupon_id
                attempt.save(update_fields=['coupon_id'])
            params['discounts'] = [{'coupon': coupon_id}]
        session = self.client.v1.checkout.sessions.create(
            params, options={'idempotency_key': f'katyshop303-session-{attempt.pk}'})
        session_id = _value(session, 'id')
        if isinstance(session_id, str) and 0 < len(session_id) <= 128 and all(
                char.isascii() and (char.isalnum() or char == '_') for char in session_id):
            self._operation(order, attempt, 'stripe_session_received', f'session_id={session_id}')
        else:
            raise ValueError('Stripe session has no valid identity.')
        if _value(session, 'livemode') is not (self.environment == 'live'):
            raise ValueError('Stripe session environment does not match.')
        url = _value(session, 'url')
        amount_total = _value(session, 'amount_total')
        currency = _value(session, 'currency')
        expires_at = _value(session, 'expires_at')
        destination = urlparse(url if isinstance(url, str) else '')
        if (destination.scheme != 'https' or destination.hostname != 'checkout.stripe.com'
                or destination.username or destination.password or destination.port not in (None, 443)
                or type(amount_total) is not int or amount_total != int(order.total * 100)
                or str(currency).lower() != 'usd' or type(expires_at) is not int
                or expires_at <= django_timezone.now().timestamp()):
            raise ValueError('Stripe session does not match the order.')
        return session_id, url, datetime.fromtimestamp(expires_at, timezone.utc)
