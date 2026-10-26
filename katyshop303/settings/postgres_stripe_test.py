"""Disposable local Stripe Test rehearsal; credentials and calls are opt-in."""

import os
from pathlib import Path

import psycopg
from django.core.exceptions import ImproperlyConfigured


MODULE = 'katyshop303.settings.postgres_stripe_test'
CLUSTER = Path(r'C:\Users\Ronny\Desktop\entornos\katyshop303_pg18_data')
PASSWORD_FILE = Path(r'C:\Users\Ronny\Desktop\entornos\katyshop303_pg18_auth\password.txt')
DATABASE = 'katyshop303_f14_stripe_test'
MARKER = 'katyshop303-f14-stripe-test-only'
EXPECTED = {
    'KATYSHOP303_PG_HOST': '127.0.0.1',
    'KATYSHOP303_PG_PORT': '55432',
    'KATYSHOP303_PG_DATABASE': DATABASE,
    'KATYSHOP303_PG_USER': 'katyshop303_owner',
}

if (os.environ.get('DJANGO_SETTINGS_MODULE') != MODULE or
        os.environ.get('KATYSHOP303_ALLOW_STRIPE_TEST_COMMANDS') != '1'):
    raise ImproperlyConfigured('Select and enable Stripe Test settings explicitly.')
for name, expected in EXPECTED.items():
    if os.environ.get(name) != expected:
        raise ImproperlyConfigured(f'{name} must be {expected!r} for isolated Stripe Test.')
if (Path(os.environ.get('KATYSHOP303_PG_DATA_DIR', '')).resolve() != CLUSTER.resolve() or
        Path(os.environ.get('KATYSHOP303_PG_PASSWORD_FILE', '')).resolve() != PASSWORD_FILE.resolve()):
    raise ImproperlyConfigured('Stripe Test requires the exclusive local cluster paths.')
if not (CLUSTER / 'PG_VERSION').is_file() or (CLUSTER / 'PG_VERSION').read_text().strip() != '18':
    raise ImproperlyConfigured('Isolated PostgreSQL 18 cluster not found.')
password = PASSWORD_FILE.read_text(encoding='ascii').strip()
if len(password) < 32:
    raise ImproperlyConfigured('Invalid isolated cluster password.')

with psycopg.connect(host='127.0.0.1', port=55432, dbname=DATABASE,
                    user='katyshop303_owner', password=password, connect_timeout=3) as connection:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT current_setting('server_version'), current_setting('data_directory'), "
            "current_setting('listen_addresses'), inet_server_addr()::text, inet_server_port(), "
            "current_database(), current_user, shobj_description(oid, 'pg_database') "
            "FROM pg_database WHERE datname = current_database()")
        version, directory, listeners, address, port, database, user, marker = cursor.fetchone()
        if (version != '18.6' or Path(directory).resolve() != CLUSTER.resolve() or
                listeners != '127.0.0.1' or address != '127.0.0.1/32' or port != 55432 or
                database != DATABASE or user != 'katyshop303_owner' or marker != MARKER):
            raise ImproperlyConfigured('Database is not the isolated Stripe Test target.')

from .base import *  # noqa: E402,F401,F403

DEBUG = False
STRIPE_ENVIRONMENT = 'test'
PAYPAL_ENVIRONMENT = ''
SANDBOX_LOCAL_CAPTCHA = os.environ.get('KATYSHOP303_STRIPE_TEST_LOCAL_CAPTCHA') == '1'
ALLOWED_HOSTS = ['127.0.0.1', 'localhost']
DATABASES = {'default': {
    'ENGINE': 'django.db.backends.postgresql', 'NAME': DATABASE,
    'USER': 'katyshop303_owner', 'PASSWORD': password,
    'HOST': '127.0.0.1', 'PORT': '55432',
    'OPTIONS': {'connect_timeout': 3, 'sslmode': 'disable'},
}}
MAILERS = {'default': {'BACKEND': 'django.core.mail.backends.locmem.EmailBackend'}}
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / '.local' / 'stripe-test-media'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
