"""Fail closed around the explicitly enabled local commercial rehearsal."""

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import connection
from katyshop303.settings.base import secret


TEST_EMAIL = secret.get('LOCAL_TEST_BUYER_EMAIL', 'buyer@example.invalid')
TEST_ADMIN_EMAIL = 'katyshop303@gmail.com'


def local_payment_enabled(provider):
    if provider == 'Stripe' and getattr(settings, 'STRIPE_RETIRED', True):
        return False
    name = {'Paypal': 'LOCAL_PAYPAL_SANDBOX_ENABLED',
            'Stripe': 'LOCAL_STRIPE_TEST_ENABLED'}.get(provider)
    return bool(name and getattr(settings, name, False) is True)


def require_local_payment_attempt(attempt):
    if settings.SETTINGS_MODULE == 'katyshop303.settings.dev':
        if (not local_payment_enabled(attempt.provider) or
                attempt.order.id_user.email != TEST_EMAIL or not attempt.order.checkout_key):
            raise ValueError('Local payment requires a new authorized test checkout.')
        require_local_commercial_database()


def verify_local_commercial_connection(sender, connection, **kwargs):
    config = connection.settings_dict
    if (connection.alias != 'default' or connection.vendor != 'postgresql' or
            config.get('NAME') != 'katyshop303_local' or
            config.get('HOST') != '127.0.0.1' or str(config.get('PORT')) != '5432'):
        raise ImproperlyConfigured('El ensayo comercial requiere katyshop303_local en 127.0.0.1:5432.')
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), host(inet_server_addr()), "
                       "inet_server_port(), current_setting('server_version_num')")
        identity = cursor.fetchone()
    if identity != ('katyshop303_local', '127.0.0.1', 5432, '180006'):
        connection.close()
        raise ImproperlyConfigured('La conexión no identifica el ensayo comercial PostgreSQL 18.6.')


def require_local_commercial_database():
    if (settings.SETTINGS_MODULE != 'katyshop303.settings.dev' or
            getattr(settings, 'HISTORICAL_DATA', False)):
        raise ImproperlyConfigured('El ensayo comercial solo admite settings.dev y la copia local.')
    # Check every operation, including reused connections, before provider I/O.
    connection.ensure_connection()
    verify_local_commercial_connection(None, connection)
