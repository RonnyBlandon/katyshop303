"""Select secrets for development, isolated tests, sandbox, and production."""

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


def dev_database():
    name = os.environ.get('KATYSHOP303_DEV_DATABASE', 'katyshop303_local')
    if name not in {'katyshop303_local', 'katyshop303_migracion'}:
        raise ImproperlyConfigured(
            'KATYSHOP303_DEV_DATABASE solo admite katyshop303_local o katyshop303_migracion.')
    return name


def dev_commercial_flags():
    names = ('KATYSHOP303_DEV_PAYPAL_SANDBOX', 'KATYSHOP303_DEV_SMTP_TEST',
             'KATYSHOP303_DEV_STRIPE_TEST')
    for name in names:
        if os.environ.get(name, '0') not in ('0', '1'):
            raise ImproperlyConfigured(f'{name} solo admite 0 o 1.')
    if os.environ.get('KATYSHOP303_DEV_STRIPE_TEST') == '1':
        raise ImproperlyConfigured('Stripe is retired; remove KATYSHOP303_DEV_STRIPE_TEST.')
    default_paypal = '1' if dev_database() == 'katyshop303_local' else '0'
    flags = (os.environ.get(names[0], default_paypal) == '1',
             os.environ.get(names[1], default_paypal) == '1', False)
    if any(flags):
        if dev_database() != 'katyshop303_local':
            raise ImproperlyConfigured('El ensayo comercial no admite la base histórica.')
        if (os.environ.get('KATYSHOP303_PAYPAL_ENVIRONMENT', 'sandbox') != 'sandbox' or
                os.environ.get('KATYSHOP303_STRIPE_ENVIRONMENT', 'test') != 'test' or
                os.environ.get('KATYSHOP303_PAYPAL_API_URL') or
                os.environ.get('KATYSHOP303_STRIPE_API_URL') or
                os.environ.get('KATYSHOP303_STRIPE_LIVE_ENABLED') == '1' or
                any('LIVE' in name and value for name, value in os.environ.items()
                    if name.startswith(('KATYSHOP303_PAYPAL_', 'KATYSHOP303_STRIPE_')))):
            raise ImproperlyConfigured('El ensayo comercial rechaza Live y endpoints personalizados.')
    return flags


def dev_stripe_test_keys(source):
    """Expose only Test credentials; a local CLI listener may supply its own secret."""
    values = {name: source.get(name) for name in (
        'STRIPE_TEST_PRIVATE_KEY', 'STRIPE_TEST_ENDPOINT_SECRET')}
    listener = os.environ.get('KATYSHOP303_DEV_STRIPE_WEBHOOK_SECRET')
    if listener is not None:
        values['STRIPE_TEST_ENDPOINT_SECRET'] = listener
    for name, prefix in (('STRIPE_TEST_PRIVATE_KEY', 'sk_test_'),
                         ('STRIPE_TEST_ENDPOINT_SECRET', 'whsec_')):
        value = values[name]
        if (not isinstance(value, str) or not value.startswith(prefix) or
                len(value) <= len(prefix) or value != value.strip()):
            raise ImproperlyConfigured(f'Falta o es inválida la credencial Test {name}.')
    if values['STRIPE_TEST_ENDPOINT_SECRET'] in (
            source.get('STRIPE_ENDPOINT_SECRET'), source.get('STRIPE_LIVE_ENDPOINT_SECRET')):
        raise ImproperlyConfigured('El secreto webhook Test debe ser distinto del Live.')
    return values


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

    if settings_module == 'katyshop303.settings.dev':
        selected_database = dev_database()
        paypal_enabled, smtp_enabled, stripe_enabled = dev_commercial_flags()
        with open(path, encoding='utf-8') as source_file:
            source = json.load(source_file)
        if selected_database == 'katyshop303_migracion':
            required_database = ('DB_NAME', 'USER', 'PASSWORD', 'HOST', 'PORT')
            if not isinstance(source, dict) or any(
                not isinstance(source.get(name), str) or not source[name].strip()
                for name in required_database
            ):
                raise ImproperlyConfigured('Faltan credenciales locales de PostgreSQL.')
            if (source['DB_NAME'] not in {'katyshop303_local', 'katyshop303_migracion'} or
                    source['HOST'] not in ('localhost', '127.0.0.1') or
                    source['PORT'] != '5432'):
                raise ImproperlyConfigured('El ensayo requiere la conexión local existente en puerto 5432.')
            values = load_secret('katyshop303.settings.test', path)
            values.update({name: source[name] for name in required_database})
            values.update(DB_NAME=selected_database, HOST='127.0.0.1')
            return values
        required = (
            'DB_NAME', 'USER', 'PASSWORD', 'HOST', 'PORT',
            'EMAIL', 'PASS_EMAIL',
        )
        if not isinstance(source, dict) or any(
            not isinstance(source.get(name), str) or not source[name].strip()
            for name in required
        ):
            raise ImproperlyConfigured(
                'Faltan credenciales locales de PostgreSQL o Gmail en secret.json.'
            )
        captcha = {}
        for internal, development in (
            ('RECAPTCHA_PUBLIC_KEY', 'RECAPTCHA_TEST_PUBLIC_KEY'),
            ('RECAPTCHA_PRIVATE_KEY', 'RECAPTCHA_TEST_PRIVATE_KEY'),
        ):
            value = source.get(development)
            if not isinstance(value, str) or not value.strip():
                raise ImproperlyConfigured(
                    f'settings.dev requiere {development} no vacía en secret.json; '
                    'no se utilizan claves reCAPTCHA de producción como alternativa.'
                )
            captcha[internal] = value
        if (source['DB_NAME'] not in {'katyshop303_local', 'katyshop303_migracion'} or
                source['HOST'] not in ('localhost', '127.0.0.1') or
                source['PORT'] != '5432'):
            raise ImproperlyConfigured(
                'settings.dev solo permite la base katyshop303_local en PostgreSQL local, puerto 5432.'
            )
        paypal = {}
        if paypal_enabled:
            for name in ('PAYPAL_SANDBOX_CLIENT_ID', 'PAYPAL_SANDBOX_CLIENT_SECRET',
                         'PAYPAL_SANDBOX_MERCHANT_ID'):
                value = source.get(name)
                if not isinstance(value, str) or not value.strip() or value != value.strip():
                    raise ImproperlyConfigured(f'Falta la credencial Sandbox {name}.')
                paypal[name] = value
            webhook_id = source.get('PAYPAL_SANDBOX_WEBHOOK_ID', '')
            if not isinstance(webhook_id, str) or webhook_id != webhook_id.strip():
                raise ImproperlyConfigured('Invalid Sandbox webhook ID.')
            if webhook_id:
                paypal['PAYPAL_SANDBOX_WEBHOOK_ID'] = webhook_id
        buyer_email = source.get('LOCAL_TEST_BUYER_EMAIL', 'buyer@example.invalid')
        from django.core.validators import validate_email
        from django.core.exceptions import ValidationError
        try:
            if not isinstance(buyer_email, str) or buyer_email.strip() != buyer_email:
                raise ValidationError('Invalid local test email.')
            validate_email(buyer_email)
        except ValidationError:
            raise ImproperlyConfigured('LOCAL_TEST_BUYER_EMAIL debe ser un correo valido.') from None
        # Never resolve Live aliases in development.
        return {
            'LOCAL_TEST_BUYER_EMAIL': buyer_email,
            'SECRET_KEY': 'katyshop303-isolated-synthetic-key-for-local-use-only',
            **{name: source[name] for name in required},
            'DB_NAME': selected_database,
            **captcha,
            **paypal,
        }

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
        # Historical Stripe records do not require access to the previous owner's keys.
        values = {name: value for name, value in json.load(source).items()
                  if not name.startswith('STRIPE_')}
        return _resolve_legacy_live_aliases(values)
