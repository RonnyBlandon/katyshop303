"""Historical configuration checks with synthetic secrets and no database/network."""

import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from katyshop303.settings.guard import validate_cli_settings
from katyshop303.settings.secret_source import load_secret

ROOT = Path(__file__).resolve().parents[1]

PREAMBLE = '''
import json
import sys
from pathlib import Path
from unittest.mock import patch, mock_open, MagicMock
def guard(event, args):
    if event == 'open' and isinstance(args[0], (str, bytes)):
        if Path(args[0]).resolve() == Path.cwd() / 'secret.json':
            raise AssertionError('Real secret.json forbidden')
    if event in ('socket.connect', 'socket.getaddrinfo'):
        raise AssertionError('Network forbidden')
sys.addaudithook(guard)
fixture = dict(DB_NAME='katyshop303_migracion', USER='synthetic-user',
               PASSWORD='synthetic-password', HOST='localhost', PORT='5432')
'''


class HistoricalDatabaseTests(unittest.TestCase):
    def run_isolated(self, code, database='katyshop303_migracion'):
        env = os.environ.copy()
        env.update(DJANGO_SETTINGS_MODULE='katyshop303.settings.dev', PYTHONPATH=str(ROOT))
        env.pop('KATYSHOP303_DEV_DATABASE', None)
        if database is not None:
            env['KATYSHOP303_DEV_DATABASE'] = database
        result = subprocess.run([sys.executable, '-B', '-c', PREAMBLE + code],
                                cwd=ROOT, env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_default_is_local_even_if_private_name_was_historical(self):
        self.run_isolated('''
fixture.update(EMAIL='synthetic@example.invalid', PASS_EMAIL='synthetic',
               RECAPTCHA_TEST_PUBLIC_KEY='synthetic', RECAPTCHA_TEST_PRIVATE_KEY='synthetic',
               PAYPAL_SANDBOX_CLIENT_ID='synthetic', PAYPAL_SANDBOX_CLIENT_SECRET='synthetic',
               PAYPAL_SANDBOX_MERCHANT_ID='synthetic')
with patch('katyshop303.settings.secret_source.open', mock_open(read_data=json.dumps(fixture)), create=True):
    from katyshop303.settings import dev
assert dev.DATABASES['default']['NAME'] == 'katyshop303_local'
assert not dev.HISTORICAL_DATA
''', database=None)

    def test_historical_mode_loads_database_only_and_uses_memory_mail(self):
        self.run_isolated('''
fixture.update(EMAIL='forbidden', PASS_EMAIL='forbidden', STRIPE_PRIVATE_KEY='forbidden',
               PAYPAL_LIVE_CLIENT_SECRET='forbidden', RECAPTCHA_TEST_PRIVATE_KEY='forbidden')
with patch('katyshop303.settings.secret_source.open', mock_open(read_data=json.dumps(fixture)), create=True):
    from katyshop303.settings import dev
assert dev.HISTORICAL_DATA
assert dev.DATABASES['default']['NAME'] == 'katyshop303_migracion'
assert dev.DATABASES['default']['HOST'] == '127.0.0.1'
assert dev.MAILERS == {'default': {'BACKEND': 'django.core.mail.backends.locmem.EmailBackend'}}
assert dev.RECAPTCHA_PRIVATE_KEY == 'synthetic-local-only'
assert not any(value == 'forbidden' for value in dev.secret.values())
assert dev.ALLOWED_HOSTS == ['localhost', '127.0.0.1']
assert dev.MIDDLEWARE[0] == 'katyshop303.historical.HistoricalBrowserIsolationMiddleware'
''')

    def test_unknown_database_fails_before_opening_secrets(self):
        with patch.dict(os.environ, {'KATYSHOP303_DEV_DATABASE': 'other_project'}):
            with patch('builtins.open') as opener:
                with self.assertRaisesRegex(Exception, 'solo admite'):
                    load_secret('katyshop303.settings.dev', 'secret.json')
                opener.assert_not_called()

    def test_nonlocal_connection_is_rejected(self):
        self.run_isolated('''
from katyshop303.settings.secret_source import load_secret
for field, value in [('HOST','remote.invalid'), ('PORT','5433'), ('DB_NAME','another_project')]:
    wrong = dict(fixture, **{field:value})
    with patch('katyshop303.settings.secret_source.open', mock_open(read_data=json.dumps(wrong)), create=True):
        try:
            load_secret('katyshop303.settings.dev', 'secret.json')
        except Exception as error:
            assert 'conexión local' in str(error)
        else:
            raise AssertionError('Unexpected destination accepted')
''')

    def test_payments_captcha_and_smtp_cannot_contact_providers(self):
        self.run_isolated('''
with patch('katyshop303.settings.secret_source.open', mock_open(read_data=json.dumps(fixture)), create=True):
    import django
    django.setup()
from applications.order.stripe import Stripe
from applications.order.paypal import Paypal
from applications.user.captcha import ShopReCaptchaField
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core import mail
with patch('requests.post', side_effect=AssertionError('HTTP forbidden')), \
     patch('django_recaptcha.client.submit', side_effect=AssertionError('Google forbidden')), \
     patch('smtplib.SMTP', side_effect=AssertionError('SMTP forbidden')):
    for provider in (Stripe, Paypal):
        try:
            provider()
        except ValueError:
            pass
        else:
            raise AssertionError('Provider enabled')
    try:
        ShopReCaptchaField(action='login').clean('synthetic-token')
    except ValidationError:
        pass
    else:
        raise AssertionError('Captcha accepted')
    assert send_mail('synthetic', 'synthetic', 'a@example.invalid', ['b@example.invalid']) == 1
    assert len(mail.outbox) == 1
''')

    def test_browser_resources_and_forms_are_restricted_to_local_origin(self):
        self.run_isolated('''
from django.conf import settings
settings.configure(DEFAULT_CHARSET='utf-8')
from django.http import HttpResponse
from katyshop303.historical import HistoricalBrowserIsolationMiddleware
response = HistoricalBrowserIsolationMiddleware(lambda request: HttpResponse('synthetic'))(None)
policy = response.headers['Content-Security-Policy']
for directive in ("default-src 'self'", "connect-src 'self'", "frame-src 'none'", "form-action 'self'"):
    assert directive in policy
assert 'https:' not in policy
assert response.headers['Cache-Control'] == 'no-store'
''')

    def test_connection_identity_rejects_other_database_or_server(self):
        self.run_isolated('''
from katyshop303.historical import verify_historical_connection
from django.core.exceptions import ImproperlyConfigured
expected = ('katyshop303_migracion', '127.0.0.1', 5432, '18.7')
for identity in (expected, ('katyshop303_local', *expected[1:]),
                 (expected[0], '192.0.2.1', *expected[2:]), (*expected[:3], '15.3')):
    connection = MagicMock(alias='default')
    connection.cursor.return_value.__enter__.return_value.fetchone.return_value = identity
    if identity == expected:
        verify_historical_connection(None, connection)
        connection.close.assert_not_called()
    else:
        try:
            verify_historical_connection(None, connection)
        except ImproperlyConfigured:
            connection.close.assert_called_once()
        else:
            raise AssertionError('Wrong identity accepted')
''')

    def test_test_runner_cannot_use_historical_database(self):
        with self.assertRaisesRegex(RuntimeError, 'postgres_test'):
            validate_cli_settings({'DJANGO_SETTINGS_MODULE': 'katyshop303.settings.dev',
                                   'KATYSHOP303_DEV_DATABASE': 'katyshop303_migracion'}, ['test'])
