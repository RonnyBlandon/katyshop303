"""Local development with PayPal Sandbox, restricted SMTP and offline historical data."""

import os

if os.environ.get('DJANGO_SETTINGS_MODULE') != 'katyshop303.settings.dev':
    raise RuntimeError('Seleccione un módulo de configuración aislada explícitamente.')

from .base import *  # noqa: F401,F403

DEBUG = True
PAYPAL_ENVIRONMENT = 'sandbox'
# A temporary callback ID may be supplied by the local server process.
PAYPAL_WEBHOOK_ID = os.environ.get('KATYSHOP303_PAYPAL_SANDBOX_WEBHOOK_ID',
                                  secret.get('PAYPAL_SANDBOX_WEBHOOK_ID', ''))
STRIPE_ENVIRONMENT = ''
ALLOWED_HOSTS = ['localhost', '127.0.0.1', 'testserver']

if os.environ['DJANGO_SETTINGS_MODULE'] == 'katyshop303.settings.dev':
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': get_secret('DB_NAME'),
            'USER': get_secret('USER'),
            'PASSWORD': get_secret('PASSWORD'),
            'HOST': get_secret('HOST'),
            'PORT': get_secret('PORT'),
        }
    }
    HISTORICAL_DATA = DATABASES['default']['NAME'] == 'katyshop303_migracion'
    from .secret_source import dev_commercial_flags

    (LOCAL_PAYPAL_SANDBOX_ENABLED, LOCAL_TEST_SMTP_ENABLED,
     LOCAL_STRIPE_TEST_ENABLED) = dev_commercial_flags()
    LOCAL_TEST_SMTP_ENABLED = LOCAL_TEST_SMTP_ENABLED and bool(secret.get('LOCAL_SMTP_RECIPIENT'))
    smtp_options = MAILERS['default']['OPTIONS']
    MAILERS = {'default': {'BACKEND': 'django.core.mail.backends.locmem.EmailBackend'}}
    DATABASES['default']['HOST'] = '127.0.0.1'
    DATABASES['default']['OPTIONS'] = {'connect_timeout': 5}
    if LOCAL_PAYPAL_SANDBOX_ENABLED or LOCAL_TEST_SMTP_ENABLED:
        from django.db.backends.signals import connection_created
        from katyshop303.local_commercial import verify_local_commercial_connection

        connection_created.connect(verify_local_commercial_connection,
                                   dispatch_uid='katyshop303-commercial-identity')
        ALLOWED_HOSTS = ['localhost', '127.0.0.1']
    if LOCAL_TEST_SMTP_ENABLED:
        MAILERS = {'default': {'BACKEND': 'katyshop303.local_mail.EmailBackend',
                               'OPTIONS': smtp_options}}
    if HISTORICAL_DATA:
        from django.db.backends.signals import connection_created
        from katyshop303.historical import verify_historical_connection

        connection_created.connect(verify_historical_connection,
                                   dispatch_uid='katyshop303-historical-identity')
        DATABASES['default']['OPTIONS'] = {'connect_timeout': 5}
        MAILERS = {'default': {'BACKEND': 'django.core.mail.backends.locmem.EmailBackend'}}
        ALLOWED_HOSTS = ['localhost', '127.0.0.1']
        MIDDLEWARE = ['katyshop303.historical.HistoricalBrowserIsolationMiddleware', *MIDDLEWARE]
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / '.local' / 'media'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
