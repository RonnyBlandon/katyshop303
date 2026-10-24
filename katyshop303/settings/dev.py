"""Local development only. Never connects to PostgreSQL or SMTP."""

import os

if os.environ.get('DJANGO_SETTINGS_MODULE') not in {
    'katyshop303.settings.dev', 'katyshop303.settings.test'
}:
    raise RuntimeError('Seleccione un módulo de configuración aislada explícitamente.')

from .base import *  # noqa: F401,F403

DEBUG = True
PAYPAL_ENVIRONMENT = 'sandbox'
STRIPE_ENVIRONMENT = 'test'
ALLOWED_HOSTS = ['localhost', '127.0.0.1', 'testserver']
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3',
                         'NAME': BASE_DIR / '.local' / 'dev.sqlite3'}}
MAILERS = {'default': {'BACKEND': 'django.core.mail.backends.locmem.EmailBackend'}}
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / '.local' / 'media'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
