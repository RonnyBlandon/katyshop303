"""Exclusive local PostgreSQL 18.6 integration settings for KatyShop303."""

import ipaddress
import os
from pathlib import Path

import psycopg
from django.core.exceptions import ImproperlyConfigured


MODULE = 'katyshop303.settings.postgres_test'
CLUSTER = Path(r'C:\Users\Ronny\Desktop\entornos\katyshop303_pg18_data')
PASSWORD_FILE = Path(r'C:\Users\Ronny\Desktop\entornos\katyshop303_pg18_auth\password.txt')
EXPECTED = {
    'KATYSHOP303_PG_HOST': '127.0.0.1',
    'KATYSHOP303_PG_PORT': '55432',
    'KATYSHOP303_PG_DATABASE': 'katyshop303_f04',
    'KATYSHOP303_PG_TEST_DATABASE': 'test_katyshop303_f04',
    'KATYSHOP303_PG_USER': 'katyshop303_owner',
}

if os.environ.get('DJANGO_SETTINGS_MODULE') != MODULE:
    raise ImproperlyConfigured('Seleccione postgres_test explícitamente.')
for name, value in EXPECTED.items():
    if os.environ.get(name) != value:
        raise ImproperlyConfigured(f'{name} debe ser {value!r} para el clúster aislado.')
if Path(os.environ.get('KATYSHOP303_PG_DATA_DIR', '')).resolve() != CLUSTER.resolve():
    raise ImproperlyConfigured('KATYSHOP303_PG_DATA_DIR no identifica el clúster aislado.')
if Path(os.environ.get('KATYSHOP303_PG_PASSWORD_FILE', '')).resolve() != PASSWORD_FILE.resolve():
    raise ImproperlyConfigured('KATYSHOP303_PG_PASSWORD_FILE no es el archivo aislado.')
if not (CLUSTER / 'PG_VERSION').is_file() or (CLUSTER / 'PG_VERSION').read_text().strip() != '18':
    raise ImproperlyConfigured('No se encontró el clúster PostgreSQL 18 aislado.')
if not PASSWORD_FILE.is_file():
    raise ImproperlyConfigured('Falta la contraseña del clúster aislado.')
password = PASSWORD_FILE.read_text(encoding='ascii').strip()
if len(password) < 32:
    raise ImproperlyConfigured('La contraseña del clúster aislado es inválida.')

# Importing these settings always proves the destination before a management
# command can migrate or create its disposable test database.
with psycopg.connect(
    host=EXPECTED['KATYSHOP303_PG_HOST'],
    port=int(EXPECTED['KATYSHOP303_PG_PORT']),
    dbname=EXPECTED['KATYSHOP303_PG_DATABASE'],
    user=EXPECTED['KATYSHOP303_PG_USER'],
    password=password,
    connect_timeout=3,
) as connection:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT current_setting('server_version'), "
            "current_setting('data_directory'), "
            "inet_server_addr()::text, inet_server_port(), current_database()"
        )
        version, data_directory, address, port, database = cursor.fetchone()
        if (
            version != '18.6'
            or Path(data_directory).resolve() != CLUSTER.resolve()
            or ipaddress.ip_interface(address).ip != ipaddress.ip_address('127.0.0.1')
            or port != 55432
            or database != 'katyshop303_f04'
        ):
            raise ImproperlyConfigured('La conexión no apunta al clúster aislado esperado.')

from .base import *  # noqa: E402,F401,F403

DEBUG = False
PAYPAL_ENVIRONMENT = 'sandbox'
STRIPE_ENVIRONMENT = 'test'
ALLOWED_HOSTS = ['127.0.0.1', 'localhost', 'testserver']
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': EXPECTED['KATYSHOP303_PG_DATABASE'],
        'USER': EXPECTED['KATYSHOP303_PG_USER'],
        'PASSWORD': password,
        'HOST': EXPECTED['KATYSHOP303_PG_HOST'],
        'PORT': EXPECTED['KATYSHOP303_PG_PORT'],
        'OPTIONS': {'connect_timeout': 3, 'sslmode': 'disable'},
        'TEST': {'NAME': EXPECTED['KATYSHOP303_PG_TEST_DATABASE']},
    },
}
MAILERS = {'default': {'BACKEND': 'django.core.mail.backends.locmem.EmailBackend'}}
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / '.local' / 'test-media'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
TEST_RUNNER = 'katyshop303.settings.postgres_test_runner.IsolatedPostgresRunner'
