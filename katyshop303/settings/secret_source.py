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


def sandbox_recaptcha_keys(public_host, values):
    if not public_host:
        return None
    keys = tuple(values.get(name, '') for name in (
        'RECAPTCHA_PUBLIC_KEY', 'RECAPTCHA_PRIVATE_KEY'))
    if not all(isinstance(key, str) and key.strip() for key in keys):
        raise ImproperlyConfigured(
            'A public sandbox host requires both reCAPTCHA keys in secret.json.')
    return keys


def sandbox_stripe_test_keys(source):
    """Opt-in Test credentials only; never resolve production aliases here."""
    if os.environ.get('KATYSHOP303_SANDBOX_STRIPE_TEST') != '1':
        return {}
    names = ('STRIPE_TEST_PRIVATE_KEY', 'STRIPE_TEST_ENDPOINT_SECRET')
    values = {name: source.get(name) for name in names}
    for name, prefix in zip(names, ('sk_test_', 'whsec_')):
        value = values[name]
        if (not isinstance(value, str) or not value.startswith(prefix) or
                len(value) <= len(prefix) or value != value.strip()):
            raise ImproperlyConfigured(f'Missing or invalid Stripe Test credential: {name}.')
    if values[names[1]] in (source.get('STRIPE_ENDPOINT_SECRET'),
                           source.get('STRIPE_LIVE_ENDPOINT_SECRET')):
        raise ImproperlyConfigured('Stripe Test webhook secret must differ from Live.')
    return values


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
    if settings_module == 'katyshop303.settings.postgres_stripe_test':
        if os.environ.get('KATYSHOP303_STRIPE_ENVIRONMENT', 'test') != 'test':
            raise ImproperlyConfigured('Isolated Stripe settings require Test mode.')
        values = load_secret('katyshop303.settings.test', path)
        if os.environ.get('KATYSHOP303_SANDBOX_STRIPE_TEST') != '1':
            return values
        with open(path, encoding='utf-8') as source_file:
            source = json.load(source_file)
        if not isinstance(source, dict):
            raise ImproperlyConfigured('Stripe Test secret.json must contain a JSON object.')
        values.update(sandbox_stripe_test_keys(source))
        return values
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
        values = load_secret('katyshop303.settings.test', path)
        with open(path, encoding='utf-8') as source_file:
            source = json.load(source_file)
        if not isinstance(source, dict):
            raise ImproperlyConfigured('Sandbox secret.json must contain a JSON object.')
        for name in ('PAYPAL_SANDBOX_CLIENT_ID', 'PAYPAL_SANDBOX_CLIENT_SECRET',
                     'PAYPAL_SANDBOX_MERCHANT_ID'):
            value = source.get(name)
            if not isinstance(value, str) or not value.strip():
                raise ImproperlyConfigured(f'Missing sandbox credential: {name}.')
            values[name] = value
        values.update(sandbox_stripe_test_keys(source))
        captcha_keys = sandbox_recaptcha_keys(
            os.environ.get('KATYSHOP303_SANDBOX_PUBLIC_HOST', ''), source)
        if captcha_keys:
            values['RECAPTCHA_PUBLIC_KEY'], values['RECAPTCHA_PRIVATE_KEY'] = captcha_keys
        return values
    if settings_module != 'katyshop303.settings.prod':
        raise ValueError(f'Módulo de configuración no permitido: {settings_module!r}')
    with open(path, encoding='utf-8') as source:
        return _resolve_legacy_live_aliases(json.load(source))
