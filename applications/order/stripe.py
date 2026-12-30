"""Stripe Checkout creation for an identified local payment attempt."""

import os
import stripe
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from urllib.parse import urlparse
from django.conf import settings
from django.db import connection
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
    if getattr(settings, 'STRIPE_RETIRED', True):
        return False
    module = settings.SETTINGS_MODULE
    if module == 'katyshop303.settings.dev':
        from katyshop303.local_commercial import require_local_commercial_database
        from katyshop303.settings.secret_source import dev_commercial_flags

        if (getattr(settings, 'LOCAL_STRIPE_TEST_ENABLED', False) is not True or
                getattr(settings, 'HISTORICAL_DATA', False) or
                getattr(settings, 'STRIPE_ENVIRONMENT', '') != 'test'):
            return False
        try:
            if not dev_commercial_flags()[2]:
                return False
            require_local_commercial_database()
        except Exception:
            return False
        return True
    if module == 'katyshop303.settings.postgres_sandbox':
        return os.environ.get('KATYSHOP303_SANDBOX_PROVIDER_CALLS') == '1'
    if module == 'katyshop303.settings.postgres_stripe_test':
        return os.environ.get('KATYSHOP303_STRIPE_TEST_PROVIDER_CALLS') == '1'
    if module == 'katyshop303.settings.postgres_test':
        return True  # Synthetic contracts only; the SDK transport below cannot perform HTTP.
    if module != 'katyshop303.settings.prod':
        return False
    environment = getattr(settings, 'STRIPE_ENVIRONMENT', '')
    if environment not in ('test', 'live'):
        return False
    if environment == 'live' and getattr(settings, 'STRIPE_LIVE_ENABLED', False) is not True:
        return False
    # Inspect the effective connection too: Django's runner changes its database name.
    for config in (settings.DATABASES['default'], connection.settings_dict):
        name = str(config.get('NAME', '')).lower()
        if (config.get('ENGINE') != 'django.db.backends.postgresql' or not name or
                name.startswith('test_') or name in {
                    'katyshop303_f04', 'katyshop303_f06_sandbox', 'katyshop303_f14_stripe_test'}):
            return False
    return True


def stripe_private_key_valid(key, environment):
    return (environment in ('test', 'live') and isinstance(key, str) and key == key.strip()
            and any(key.startswith(prefix) and len(key) > len(prefix)
                    for prefix in (f'sk_{environment}_', f'rk_{environment}_')))


def stripe_checkout_url(url):
    if not isinstance(url, str) or not url or any(char.isspace() or ord(char) < 32 for char in url):
        raise ValueError('Stripe returned an invalid payment URL.')
    destination = urlparse(url)
    if (destination.scheme != 'https' or destination.hostname != 'checkout.stripe.com'
            or destination.username is not None or destination.password is not None
            or destination.port not in (None, 443)):
        raise ValueError('Stripe returned an unexpected payment URL.')
    return url


def _identifier(value):
    return (isinstance(value, str) and 0 < len(value) <= 128 and all(
        char.isascii() and (char.isalnum() or char in '_-') for char in value))


class _IsolatedStripeHTTPClient(stripe.HTTPClient):
    name = 'katyshop303-isolated'

    def request(self, *args, **kwargs):
        raise RuntimeError('Stripe HTTP is forbidden in isolated automated tests.')

    async def request_async(self, *args, **kwargs):
        raise RuntimeError('Stripe HTTP is forbidden in isolated automated tests.')


class Stripe:
    def __init__(self):
        if getattr(settings, 'STRIPE_RETIRED', True):
            raise ValueError('Stripe is retired; only PayPal is active.')
        environment = stripe_environment()
        enabled = stripe_calls_enabled()
        disabled_message = ('Stripe calls are disabled; an explicit local enable flag '
                            'or production activation is required.')
        if not enabled and settings.SETTINGS_MODULE != 'katyshop303.settings.prod':
            raise ValueError(disabled_message)
        key = get_secret(f'STRIPE_{environment.upper()}_PRIVATE_KEY')
        if not stripe_private_key_valid(key, environment):
            raise ValueError('Stripe key does not match the selected environment.')
        if not enabled:
            raise ValueError(disabled_message)
        self.environment = environment
        # Keep Checkout requests on the API version verified by the integration.
        options = {
            'base_addresses': {'api': 'https://api.stripe.com'},
            'stripe_version': '2026-09-30.endive',
        }
        if settings.SETTINGS_MODULE == 'katyshop303.settings.postgres_test':
            options['http_client'] = _IsolatedStripeHTTPClient()
        self.client = stripe.StripeClient(key, **options)

    def create_order(self, order, attempt, return_url, cancel_url=None):
        if settings.SETTINGS_MODULE == 'katyshop303.settings.dev':
            from katyshop303.local_commercial import require_local_payment_attempt
            require_local_payment_attempt(attempt)
            if not stripe_calls_enabled() or self.environment != 'test':
                raise ValueError('Local Stripe Test is disabled.')
        if (attempt.provider != 'Stripe' or order.payment_method != 'Stripe' or
                attempt.order_id != order.pk or attempt.currency != 'USD' or
                any(not value.is_finite() or value * 100 != int(value * 100)
                    for value in (order.total, order.discount, attempt.expected_total)) or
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
        # Stripe compares all retry parameters, including the order of line items.
        order_items = list(order.order_items.order_by('pk'))
        if (not 0 < len(order_items) <= 100 or any(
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
            if coupon_id and not _identifier(coupon_id):
                raise ValueError('Stripe coupon has no valid ID.')
            if not coupon_id:
                coupon = self.client.v1.coupons.create(
                    {'amount_off': int(order.discount * 100), 'currency': 'usd',
                     'duration': 'once', 'name': 'Points Discount'},
                    options={'idempotency_key': f'katyshop303-coupon-{attempt.pk}'})
                coupon_id = _value(coupon, 'id')
                if not _identifier(coupon_id):
                    raise ValueError('Stripe coupon has no valid ID.')
                attempt.coupon_id = coupon_id
                attempt.save(update_fields=['coupon_id'])
            params['discounts'] = [{'coupon': coupon_id}]
        session = self.client.v1.checkout.sessions.create(
            params, options={'idempotency_key': f'katyshop303-session-{attempt.pk}'})
        session_id = _value(session, 'id')
        if _identifier(session_id) and session_id.startswith('cs_') and len(session_id) > 3:
            self._operation(order, attempt, 'stripe_session_received', f'session_id={session_id}')
        else:
            raise ValueError('Stripe session has no valid identity.')
        if _value(session, 'livemode') is not (self.environment == 'live'):
            raise ValueError('Stripe session environment does not match.')
        metadata = _value(session, 'metadata')
        if (_value(session, 'object') != 'checkout.session' or
                _value(session, 'mode') != 'payment' or
                _value(session, 'client_reference_id') != str(order.pk) or
                _value(metadata, 'order_id') != str(order.pk) or
                _value(metadata, 'attempt_id') != str(attempt.pk)):
            raise ValueError('Stripe session association does not match the order and attempt.')
        url = _value(session, 'url')
        amount_total = _value(session, 'amount_total')
        currency = _value(session, 'currency')
        expires_at = _value(session, 'expires_at')
        stripe_checkout_url(url)
        if (type(amount_total) is not int or amount_total != int(order.total * 100)
                or str(currency).lower() != 'usd' or type(expires_at) is not int
                or expires_at <= django_timezone.now().timestamp()):
            raise ValueError('Stripe session does not match the order.')
        return session_id, url, datetime.fromtimestamp(expires_at, timezone.utc)
