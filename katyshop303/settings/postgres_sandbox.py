"""Local PostgreSQL 18.6 checkout sandbox; never selects live providers."""

import ipaddress
import os
import re
from pathlib import Path

import psycopg
from django.core.exceptions import ImproperlyConfigured

from .secret_source import sandbox_recaptcha_keys


MODULE = 'katyshop303.settings.postgres_sandbox'
CLUSTER = Path(r'C:\Users\Ronny\Desktop\entornos\katyshop303_pg18_data')
PASSWORD_FILE = Path(r'C:\Users\Ronny\Desktop\entornos\katyshop303_pg18_auth\password.txt')
DATABASE = 'katyshop303_f06_sandbox'
MARKER = 'katyshop303-f06-sandbox-only'
EXPECTED = {
    'KATYSHOP303_PG_HOST': '127.0.0.1',
    'KATYSHOP303_PG_PORT': '55432',
    'KATYSHOP303_PG_DATABASE': DATABASE,
    'KATYSHOP303_PG_USER': 'katyshop303_owner',
}

if os.environ.get('DJANGO_SETTINGS_MODULE') != MODULE:
    raise ImproperlyConfigured('Seleccione postgres_sandbox explícitamente.')
if os.environ.get('KATYSHOP303_ALLOW_SANDBOX_COMMANDS') != '1':
    raise ImproperlyConfigured('Sandbox commands require an explicit local enable flag.')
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

with psycopg.connect(host='127.0.0.1', port=55432, dbname=DATABASE,
                    user='katyshop303_owner', password=password,
                    connect_timeout=3) as connection:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT current_setting('server_version'), current_setting('data_directory'), "
            "current_setting('listen_addresses'), inet_server_addr()::text, "
            "inet_server_port(), current_database(), current_user")
        version, directory, listeners, address, port, database, user = cursor.fetchone()
        cursor.execute(
            "SELECT shobj_description(oid, 'pg_database') FROM pg_database "
            "WHERE datname = current_database()")
        marker = cursor.fetchone()[0]
        if (version != '18.6' or Path(directory).resolve() != CLUSTER.resolve() or
                listeners != '127.0.0.1' or
                ipaddress.ip_interface(address).ip != ipaddress.ip_address('127.0.0.1') or
                port != 55432 or database != DATABASE or user != 'katyshop303_owner' or
                marker != MARKER):
            raise ImproperlyConfigured('La base no es el sandbox PostgreSQL aislado esperado.')

from .base import *  # noqa: E402,F401,F403

DEBUG = False
PAYPAL_ENVIRONMENT = 'sandbox'
STRIPE_ENVIRONMENT = 'test'
ALLOWED_HOSTS = ['127.0.0.1', 'localhost']
public_host = os.environ.get('KATYSHOP303_SANDBOX_PUBLIC_HOST', '')
SANDBOX_LOCAL_CAPTCHA = os.environ.get('KATYSHOP303_SANDBOX_LOCAL_CAPTCHA') == '1'
if SANDBOX_LOCAL_CAPTCHA and public_host:
    raise ImproperlyConfigured('Local captcha bypass cannot be used with a public host.')
if public_host:
    if (not re.fullmatch(r'[A-Za-z0-9.-]+', public_host) or
            public_host.startswith('.') or '..' in public_host):
        raise ImproperlyConfigured('Sandbox public host must be one explicit hostname.')
    RECAPTCHA_PUBLIC_KEY, RECAPTCHA_PRIVATE_KEY = sandbox_recaptcha_keys(public_host, secret)
    ALLOWED_HOSTS.append(public_host)
    CSRF_TRUSTED_ORIGINS = ['https://' + public_host]
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # Only use with a trusted HTTPS tunnel forwarding to localhost.
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
DATABASES = {'default': {
    'ENGINE': 'django.db.backends.postgresql',
    'NAME': DATABASE, 'USER': 'katyshop303_owner', 'PASSWORD': password,
    'HOST': '127.0.0.1', 'PORT': '55432',
    'OPTIONS': {'connect_timeout': 3, 'sslmode': 'disable'},
}}
MAILERS = {'default': {'BACKEND': 'django.core.mail.backends.locmem.EmailBackend'}}
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / '.local' / 'sandbox-media'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
