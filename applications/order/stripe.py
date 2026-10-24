"""Stripe Checkout creation for an identified local payment attempt."""

import os
import stripe
from datetime import datetime, timezone
from django.conf import settings
from katyshop303.settings.base import get_secret


def _value(data, key):
    return data.get(key) if isinstance(data, dict) else getattr(data, key, None)


def stripe_environment():
    environment = getattr(settings, 'STRIPE_ENVIRONMENT', '')
    if environment not in ('test', 'live'):
        raise ValueError('Stripe environment must be selected explicitly.')
    if settings.SETTINGS_MODULE != 'katyshop303.settings.prod' and environment != 'test':
        raise ValueError('Live Stripe is forbidden outside production settings.')
    return environment


class Stripe:
    def __init__(self):
        environment = stripe_environment()
        if (settings.SETTINGS_MODULE == 'katyshop303.settings.postgres_sandbox' and
                os.environ.get('KATYSHOP303_SANDBOX_PROVIDER_CALLS') != '1'):
            raise ValueError('Sandbox provider calls require an explicit local enable flag.')
        key = get_secret(f'STRIPE_{environment.upper()}_PRIVATE_KEY')
        if not key.startswith('sk_' + environment + '_'):
            raise ValueError('Stripe key does not match the selected environment.')
        self.client = stripe.StripeClient(key)

    def create_order(self, order, attempt, return_url, cancel_url=None):
        items = [{
            'price_data': {
                'currency': 'usd',
                'product_data': {'name': item.product_name},
                'unit_amount': int(item.unit_price * 100),
            },
            'quantity': item.amount,
        } for item in order.order_items.all()]
        if not items:
            raise ValueError('Order has no products.')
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
        url = _value(session, 'url')
        amount_total = _value(session, 'amount_total')
        currency = _value(session, 'currency')
        expires_at = _value(session, 'expires_at')
        if (not session_id or not url or amount_total != int(order.total * 100)
                or str(currency).lower() != 'usd' or not isinstance(expires_at, int)):
            raise ValueError('Stripe session does not match the order.')
        return session_id, url, datetime.fromtimestamp(expires_at, timezone.utc)
