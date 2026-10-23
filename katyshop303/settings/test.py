"""Disposable, local-only Django test configuration."""

import os

if os.environ.get('DJANGO_SETTINGS_MODULE') != 'katyshop303.settings.test':
    raise RuntimeError('Seleccione katyshop303.settings.test explícitamente.')

from .dev import *  # noqa: F401,F403

DEBUG = False
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3',
                         'NAME': ':memory:',
                         'TEST': {'NAME': ':memory:'}}}
MEDIA_ROOT = BASE_DIR / '.local' / 'test-media'
