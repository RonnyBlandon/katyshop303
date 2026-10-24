"""Select synthetic secrets for isolated local settings."""

from __future__ import annotations

import json
import os
from django.core.exceptions import ImproperlyConfigured


ISOLATED_SETTINGS = {
    'katyshop303.settings.dev',
    'katyshop303.settings.test',
    'katyshop303.settings.postgres_test',
}

LIVE_ALIASES = {
    'KATYSHOP303_PAYPAL_ENVIRONMENT': {
        'PAYPAL_LIVE_CLIENT_ID': 'PAYPAL_CLIENT_ID',
        'PAYPAL_LIVE_CLIENT_SECRET': 'PAYPAL_CLIENT_SECRET',
    },
    'KATYSHOP303_STRIPE_ENVIRONMENT': {
        'STRIPE_LIVE_PRIVATE_KEY': 'STRIPE_PRIVATE_KEY',
        'STRIPE_LIVE_ENDPOINT_SECRET': 'STRIPE_ENDPOINT_SECRET',
    },
}


def _resolve_legacy_live_aliases(values):
    for selector, aliases in LIVE_ALIASES.items():
        for modern, legacy in aliases.items():
            if modern in values and legacy in values and values[modern] != values[legacy]:
                raise ImproperlyConfigured(
                    f'Conflicting production credentials: {modern} and {legacy}.')
            if (os.environ.get(selector) == 'live' and modern not in values and
                    legacy in values):
                values[modern] = values[legacy]
    return values


def load_secret(settings_module, path):
    if settings_module in ISOLATED_SETTINGS:
        # Payment keys are deliberately absent: provider clients fail before a call.
        return {
            'SECRET_KEY': 'katyshop303-isolated-synthetic-key-for-local-use-only',
            'EMAIL': 'local@example.invalid',
            'PASS_EMAIL': 'synthetic-local-only',
            'RECAPTCHA_PUBLIC_KEY': 'synthetic-local-only',
            'RECAPTCHA_PRIVATE_KEY': 'synthetic-local-only',
        }
    if settings_module == 'katyshop303.settings.postgres_sandbox':
        if any(name in os.environ for name in (
                'KATYSHOP303_STRIPE_LIVE_PRIVATE_KEY',
                'KATYSHOP303_STRIPE_LIVE_ENDPOINT_SECRET',
                'KATYSHOP303_PAYPAL_LIVE_CLIENT_ID',
                'KATYSHOP303_PAYPAL_LIVE_CLIENT_SECRET',
                'KATYSHOP303_PAYPAL_LIVE_MERCHANT_ID')):
            raise ImproperlyConfigured('Live payment credentials are forbidden in sandbox.')
        if (os.environ.get('KATYSHOP303_STRIPE_ENVIRONMENT', 'test') != 'test' or
                os.environ.get('KATYSHOP303_PAYPAL_ENVIRONMENT', 'sandbox') != 'sandbox'):
            raise ImproperlyConfigured('Sandbox requires Stripe test and PayPal sandbox.')
        stripe_key = os.environ.get('KATYSHOP303_STRIPE_TEST_PRIVATE_KEY', '')
        if stripe_key and not stripe_key.startswith('sk_test_'):
            raise ImproperlyConfigured('Stripe sandbox key must start with sk_test_.')
        values = load_secret('katyshop303.settings.test', path)
        for name in ('STRIPE_TEST_PRIVATE_KEY', 'STRIPE_TEST_ENDPOINT_SECRET',
                     'PAYPAL_SANDBOX_CLIENT_ID', 'PAYPAL_SANDBOX_CLIENT_SECRET'):
            value = os.environ.get('KATYSHOP303_' + name)
            if value:
                values[name] = value
        return values
    if settings_module != 'katyshop303.settings.prod':
        raise ValueError(f'Módulo de configuración no permitido: {settings_module!r}')
    with open(path, encoding='utf-8') as source:
        return _resolve_legacy_live_aliases(json.load(source))
