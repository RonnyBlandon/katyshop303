"""Real production secret loader and form, with synthetic legacy Live keys only."""

import os
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]


class StripeLiveConfigurationTests(unittest.TestCase):
    def test_production_bootstrap_retires_stripe_despite_legacy_credentials_and_flags(self):
        code = '''
import json
from pathlib import Path
import sys
from unittest.mock import mock_open, patch

def guard(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo'):
        raise AssertionError('Provider and database network forbidden')
    if event == 'open' and isinstance(args[0], (str, bytes)):
        if Path(args[0]).resolve() == Path.cwd() / 'secret.json':
            raise AssertionError('Real private JSON forbidden')

sys.addaudithook(guard)
source = dict(
    SECRET_KEY='synthetic-production-stripe-live-key-for-configuration-checks-only',
    DB_NAME='synthetic_production_never_connected', USER='synthetic', PASSWORD='synthetic',
    HOST='127.0.0.1', PORT='5432', EMAIL='synthetic@example.invalid', PASS_EMAIL='synthetic',
    RECAPTCHA_PUBLIC_KEY='synthetic', RECAPTCHA_PRIVATE_KEY='synthetic',
    PAYPAL_LIVE_CLIENT_ID='synthetic-paypal-client', PAYPAL_LIVE_CLIENT_SECRET='synthetic-paypal-secret',
    PAYPAL_LIVE_MERCHANT_ID='synthetic-paypal-merchant',
    STRIPE_PRIVATE_KEY='sk_live_synthetic_config_only',
    STRIPE_ENDPOINT_SECRET='whsec_synthetic_config_only')
assert not any(name.startswith('STRIPE_TEST_') for name in source)
# Exercise load_secret and its alias resolution; only its file boundary is mocked.
with patch('katyshop303.settings.secret_source.open', mock_open(read_data=json.dumps(source)), create=True):
    import django
    django.setup()
from django.conf import settings
from django.db.backends.base.base import BaseDatabaseWrapper
from katyshop303.settings.base import get_secret
from applications.order.forms import CheckoutForm
from applications.order.stripe import Stripe, stripe_calls_enabled
from django.urls import resolve, reverse
from applications.order.views import WebhookStripeView
with patch.object(BaseDatabaseWrapper, 'ensure_connection', side_effect=AssertionError('DB forbidden')):
    assert settings.SETTINGS_MODULE == 'katyshop303.settings.prod'
    assert settings.PAYPAL_ENVIRONMENT == 'live'
    assert settings.STRIPE_ENVIRONMENT == '' and settings.STRIPE_RETIRED
    assert settings.STRIPE_LIVE_ENABLED is False
    from katyshop303.settings.base import secret
    assert not any(k.startswith('STRIPE_') for k in secret)
    assert not stripe_calls_enabled()
    form = CheckoutForm()
    assert [key for key, label in form.fields['payment_method'].choices] == ['Paypal']
    assert 'value="Paypal"' in str(form['payment_method'])
    assert 'value="Stripe"' not in str(form['payment_method'])
    with patch('applications.order.stripe.stripe.StripeClient') as client:
        try: Stripe()
        except ValueError: pass
        else: raise AssertionError('Retired provider constructed a client')
        client.assert_not_called()
    from django.test import RequestFactory
    with patch('applications.order.views.stripe.Webhook.construct_event') as verify:
        response = WebhookStripeView(RequestFactory().post('/webhook-stripe/', data='{}', content_type='application/json'))
        assert response.status_code == 410
        verify.assert_not_called()
    path = reverse('order_app:webhook_stripe')
    assert path == '/webhook-stripe/'
    match = resolve(path)
    assert match.func.__wrapped__ is WebhookStripeView
    assert match.func.csrf_exempt
'''
        environment = os.environ.copy()
        environment.update(DJANGO_SETTINGS_MODULE='katyshop303.settings.prod',
                           KATYSHOP303_PAYPAL_ENVIRONMENT='live',
                           KATYSHOP303_STRIPE_ENVIRONMENT='live',
                           KATYSHOP303_STRIPE_LIVE_ENABLED='1', PYTHONPATH=str(ROOT))
        result = subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT,
                                env=environment, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
