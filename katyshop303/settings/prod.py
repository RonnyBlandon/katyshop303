from .base import *

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = False
PAYPAL_ENVIRONMENT = os.environ.get('KATYSHOP303_PAYPAL_ENVIRONMENT', '')
PAYPAL_WEBHOOK_ID = (secret.get('PAYPAL_LIVE_WEBHOOK_ID', '') if PAYPAL_ENVIRONMENT == 'live'
                     else secret.get('PAYPAL_SANDBOX_WEBHOOK_ID', '') if PAYPAL_ENVIRONMENT == 'sandbox'
                     else '')
STRIPE_ENVIRONMENT = ''
STRIPE_LIVE_ENABLED = False  # Retired; environment variables cannot reactivate Stripe.

# HTTPS settings
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# HSTS settings
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True

ALLOWED_HOSTS = ['katyshop303.com']

# Database
# https://docs.djangoproject.com/en/4.1/ref/settings/#databases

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


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/4.1/howto/static-files/

STATIC_URL = '/static/'
# Publish project assets; app finders provide the installed Admin/editor versions.
# The root also contains legacy collected Admin and retired CKEditor resources.
STATICFILES_DIRS = [
    ('css', BASE_DIR / 'static/css'),
    ('img', BASE_DIR / 'static/img'),
    ('js', BASE_DIR / 'static/js'),
]
STATIC_ROOT = BASE_DIR / 'staticfiles/'

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media/'

# Default primary key field type
# https://docs.djangoproject.com/en/4.1/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
