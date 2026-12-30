"""Synthetic regression databases on the existing local PostgreSQL 18.6 server."""

import os

import psycopg
from django.core.exceptions import ImproperlyConfigured

from .local_postgres import local_postgres_credentials, verify_local_postgres


MODULE = 'katyshop303.settings.postgres_test'
EXPECTED = {
    'KATYSHOP303_PG_HOST': '127.0.0.1',
    'KATYSHOP303_PG_PORT': '5432',
    'KATYSHOP303_PG_DATABASE': 'postgres',
    'KATYSHOP303_PG_TEST_DATABASE': 'test_katyshop303',
}

if os.environ.get('DJANGO_SETTINGS_MODULE') != MODULE:
    raise ImproperlyConfigured('Seleccione postgres_test explícitamente.')
for name, value in EXPECTED.items():
    if os.environ.get(name) != value:
        raise ImproperlyConfigured(f'{name} debe ser {value!r} para las pruebas locales.')

credentials = local_postgres_credentials()
if os.environ.get('KATYSHOP303_PG_USER', credentials['USER']) != credentials['USER']:
    raise ImproperlyConfigured('No se permite sustituir el rol local configurado.')
# Only the standard maintenance database is opened before creating the test DB.
# No inspection, migrations, cloning or flush of either commercial database.
with psycopg.connect(host=credentials['HOST'], port=5432, dbname='postgres',
                     user=credentials['USER'], password=credentials['PASSWORD'],
                     connect_timeout=3) as admin_connection:
    verify_local_postgres(admin_connection, 'postgres', credentials['USER'])

from .base import *  # noqa: E402,F401,F403

DEBUG = False
LOCAL_POSTGRES_TEST_USER = credentials['USER']
PAYPAL_ENVIRONMENT = 'sandbox'
STRIPE_ENVIRONMENT = 'test'
STRIPE_RETIRED = False  # Legacy synthetic regression only; never an operational profile.
ALLOWED_HOSTS = ['127.0.0.1', 'localhost', 'testserver']
DATABASES = {'default': {
    'ENGINE': 'django.db.backends.postgresql', 'NAME': 'postgres', **credentials,
    'OPTIONS': {'connect_timeout': 3, 'sslmode': 'disable'},
    'TEST': {'NAME': 'test_katyshop303', 'TEMPLATE': 'template0'},
}}
MAILERS = {'default': {'BACKEND': 'django.core.mail.backends.locmem.EmailBackend'}}
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / '.local' / 'test-media'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
TEST_RUNNER = 'katyshop303.settings.postgres_test_runner.IsolatedPostgresRunner'
