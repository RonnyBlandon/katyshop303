"""Select synthetic secrets for isolated local settings."""

from __future__ import annotations

import json


ISOLATED_SETTINGS = {
    'katyshop303.settings.dev',
    'katyshop303.settings.test',
    'katyshop303.settings.postgres_test',
}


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
    if settings_module != 'katyshop303.settings.prod':
        raise ValueError(f'Módulo de configuración no permitido: {settings_module!r}')
    with open(path, encoding='utf-8') as source:
        return json.load(source)
