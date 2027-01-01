"""Commercial gates with synthetic JSON; no sockets and no databases."""

import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import mock_open, patch

from katyshop303.settings.guard import validate_cli_settings
from katyshop303.settings.secret_source import load_secret


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = dict(DB_NAME='katyshop303_local', USER='synthetic', PASSWORD='synthetic',
               HOST='localhost', PORT='5432', EMAIL='sender@example.invalid', PASS_EMAIL='synthetic',
               LOCAL_SMTP_RECIPIENT='buyer@example.invalid',
               RECAPTCHA_TEST_PUBLIC_KEY='synthetic-public', RECAPTCHA_TEST_PRIVATE_KEY='synthetic-private',
               PAYPAL_SANDBOX_CLIENT_ID='synthetic-client', PAYPAL_SANDBOX_CLIENT_SECRET='synthetic-secret',
               PAYPAL_SANDBOX_MERCHANT_ID='synthetic-merchant', PAYPAL_LIVE_CLIENT_SECRET='forbidden-live',
               STRIPE_PRIVATE_KEY='forbidden-live', STRIPE_TEST_PRIVATE_KEY='sk_test_synthetic',
               STRIPE_TEST_ENDPOINT_SECRET='whsec_test_synthetic')


class LocalCommercialTests(unittest.TestCase):
    def load(self, **env):
        with patch.dict(os.environ, env, clear=True), patch('builtins.open', mock_open(
                read_data=json.dumps(FIXTURE))):
            return load_secret('katyshop303.settings.dev', 'synthetic.json')

    def isolated(self, code, *, fixture=None, **flags):
        preamble = '''
import json, sys
from pathlib import Path
from unittest.mock import patch, mock_open, MagicMock
def guard(event, args):
    if event == 'open' and isinstance(args[0], (str, bytes)) and Path(args[0]).resolve() == Path.cwd() / 'secret.json':
        raise AssertionError('Private JSON forbidden')
    if event in ('socket.connect', 'socket.getaddrinfo'):
        raise AssertionError('Network forbidden')
sys.addaudithook(guard)
'''
        preamble += 'fixture = ' + repr(FIXTURE if fixture is None else fixture) + '''
with patch('katyshop303.settings.secret_source.open', mock_open(read_data=json.dumps(fixture)), create=True):
    import django
    django.setup()
from django.conf import settings
from django.core.mail import EmailMessage, get_connection
from smtplib import SMTPException
from katyshop303.local_commercial import TEST_EMAIL
'''
        env = {key: value for key, value in os.environ.items() if not key.startswith('KATYSHOP303_')}
        env.update(DJANGO_SETTINGS_MODULE='katyshop303.settings.dev', PYTHONPATH=str(ROOT), **flags)
        result = subprocess.run([sys.executable, '-B', '-c', preamble + code], cwd=ROOT,
                                env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_default_uses_sandbox_and_restricted_mail(self):
        values = self.load()
        self.assertEqual(values['PAYPAL_SANDBOX_CLIENT_ID'], FIXTURE['PAYPAL_SANDBOX_CLIENT_ID'])
        self.assertNotIn('PAYPAL_LIVE_CLIENT_SECRET', values)
        self.assertFalse(any('STRIPE' in name for name in values))
        self.isolated('''
assert settings.MAILERS['default']['BACKEND'] == 'katyshop303.local_mail.EmailBackend'
assert settings.LOCAL_PAYPAL_SANDBOX_ENABLED and settings.LOCAL_TEST_SMTP_ENABLED
assert settings.RECAPTCHA_PRIVATE_KEY == fixture['RECAPTCHA_TEST_PRIVATE_KEY']
from applications.order.forms import CheckoutForm
assert CheckoutForm().initial['payment_method'] == 'Paypal'
assert CheckoutForm().fields['terms_and_conditions'].required
''')
        self.assertFalse(any('PAYPAL' in name or 'STRIPE' in name for name in
                             self.load(KATYSHOP303_DEV_PAYPAL_SANDBOX='0')))

    def test_missing_smtp_recipient_does_not_disable_sandbox(self):
        fixture = {name: value for name, value in FIXTURE.items() if name != 'LOCAL_SMTP_RECIPIENT'}
        self.isolated("""
assert settings.LOCAL_PAYPAL_SANDBOX_ENABLED
assert not settings.LOCAL_TEST_SMTP_ENABLED
assert settings.MAILERS['default']['BACKEND'] == 'django.core.mail.backends.locmem.EmailBackend'
""", fixture=fixture)

    def test_opt_in_loads_only_sandbox_keys(self):
        values = self.load(KATYSHOP303_DEV_PAYPAL_SANDBOX='1')
        for name in FIXTURE:
            if name.startswith('PAYPAL_SANDBOX_'):
                self.assertEqual(values[name], FIXTURE[name])
        self.assertNotIn('PAYPAL_LIVE_CLIENT_SECRET', values)
        self.assertNotIn('STRIPE_PRIVATE_KEY', values)

    def test_missing_sandbox_credentials_fail_without_disclosure(self):
        for name in ('PAYPAL_SANDBOX_CLIENT_ID', 'PAYPAL_SANDBOX_CLIENT_SECRET', 'PAYPAL_SANDBOX_MERCHANT_ID'):
            for value in (None, '', ' ', 123):
                fixture = dict(FIXTURE, **{name: value})
                with self.subTest(name=name, value=value), patch.dict(os.environ, {
                        'KATYSHOP303_DEV_PAYPAL_SANDBOX': '1'}, clear=True), patch(
                        'builtins.open', mock_open(read_data=json.dumps(fixture))):
                    with self.assertRaisesRegex(Exception, name):
                        load_secret('katyshop303.settings.dev', 'synthetic.json')

    def test_historical_live_custom_endpoint_and_invalid_flags_fail_before_json(self):
        variants = [dict(KATYSHOP303_DEV_DATABASE='katyshop303_migracion'),
                    dict(KATYSHOP303_PAYPAL_ENVIRONMENT='live'),
                    dict(KATYSHOP303_STRIPE_ENVIRONMENT='live'),
                    dict(KATYSHOP303_PAYPAL_API_URL='https://api-m.paypal.com'),
                    dict(KATYSHOP303_PAYPAL_LIVE_CLIENT_ID='synthetic'),
                    dict(KATYSHOP303_STRIPE_LIVE_ENABLED='1'),
                    dict(KATYSHOP303_DEV_SMTP_TEST='true')]
        for enable in ('KATYSHOP303_DEV_PAYPAL_SANDBOX', 'KATYSHOP303_DEV_SMTP_TEST'):
            for variant in variants:
                with self.subTest(enable=enable, variant=variant), patch.dict(
                        os.environ, {enable: '1', **variant}, clear=True), patch('builtins.open') as opener:
                    with self.assertRaises(Exception):
                        load_secret('katyshop303.settings.dev', 'synthetic.json')
                    opener.assert_not_called()

    def test_manage_test_cannot_select_either_existing_database(self):
        for database in ('katyshop303_local', 'katyshop303_migracion'):
            with self.subTest(database=database), self.assertRaisesRegex(RuntimeError, 'postgres_test'):
                validate_cli_settings({'DJANGO_SETTINGS_MODULE': 'katyshop303.settings.dev',
                                       'KATYSHOP303_DEV_DATABASE': database}, ['test'])

    def test_identity_checks_effective_connection_and_actual_server(self):
        self.isolated('''
from katyshop303.local_commercial import verify_local_commercial_connection
from django.core.exceptions import ImproperlyConfigured
expected = ('katyshop303_local', '127.0.0.1', 5432, '180007')
for index, wrong in enumerate(('katyshop303_migracion', '192.0.2.1', 5433, '150003')):
    identity = list(expected); identity[index] = wrong
    conn = MagicMock(alias='default', vendor='postgresql', settings_dict=settings.DATABASES['default'])
    conn.cursor.return_value.__enter__.return_value.fetchone.return_value = tuple(identity)
    try: verify_local_commercial_connection(None, conn)
    except ImproperlyConfigured: conn.close.assert_called_once()
    else: raise AssertionError('Wrong server accepted')
conn = MagicMock(alias='default', vendor='postgresql', settings_dict=settings.DATABASES['default'])
conn.cursor.return_value.__enter__.return_value.fetchone.return_value = expected
verify_local_commercial_connection(None, conn)
conn.settings_dict = dict(settings.DATABASES['default'], NAME='test_katyshop303_local')
try: verify_local_commercial_connection(None, conn)
except ImproperlyConfigured: pass
else: raise AssertionError('Wrong effective database accepted')
''')

    def test_disabled_paypal_fails_before_database_or_http(self):
        self.isolated('''
from applications.order.paypal import Paypal
with patch('katyshop303.local_commercial.require_local_commercial_database', side_effect=AssertionError('DB forbidden')):
    try: Paypal()
    except ValueError: pass
    else: raise AssertionError('Explicitly disabled PayPal accepted')
''', KATYSHOP303_DEV_PAYPAL_SANDBOX='0')

    def test_smtp_requires_authorized_recipients_and_provenance_for_entire_batch(self):
        self.isolated('''
backend = get_connection()
allowed = EmailMessage('synthetic', 'synthetic', fixture['EMAIL'], [TEST_EMAIL])
allowed.local_test_source_email = TEST_EMAIL
variants = [dict(to=['other@example.invalid']), dict(cc=['other@example.invalid']),
            dict(bcc=['other@example.invalid']), dict(to=[TEST_EMAIL.upper()]),
            dict(to=['Name <' + TEST_EMAIL + '>']), dict(to=[]),
            dict(headers={'To':'other@example.invalid'}), dict(headers={'Bcc':TEST_EMAIL})]
with patch('katyshop303.local_mail.SMTPBackend.open', side_effect=AssertionError('SMTP forbidden')):
    for values in variants:
        kwargs = dict(subject='synthetic', body='synthetic', from_email=fixture['EMAIL'], to=[TEST_EMAIL])
        kwargs.update(values)
        denied = EmailMessage(**kwargs); denied.local_test_source_email = TEST_EMAIL
        try: backend.send_messages([allowed, denied])
        except SMTPException: pass
        else: raise AssertionError('Forbidden recipient accepted')
    for source in (None, 'other@example.invalid'):
        allowed.local_test_source_email = source
        try: backend.send_messages([allowed])
        except SMTPException: pass
        else: raise AssertionError('Foreign/unclassified data accepted')
''', KATYSHOP303_DEV_SMTP_TEST='1')

    def test_account_auth_alias_only(self):
        self.isolated('''
from katyshop303.local_mail import TEST_ACCOUNT_EMAIL
from applications.user.functions import create_html_mail
backend = get_connection()
with patch('katyshop303.local_mail.SMTPBackend.send_messages', return_value=1) as send:
    allowed = create_html_mail(TEST_ACCOUNT_EMAIL, 'synthetic',
                               'send_email/email-verification-user.html', {})
    assert backend.send_messages([allowed]) == 1
    send.assert_called_once()
    for kind, source, target in (
            ('order_admin', TEST_ACCOUNT_EMAIL, TEST_ACCOUNT_EMAIL),
            ('order_admin', TEST_ACCOUNT_EMAIL, TEST_EMAIL),
            ('', TEST_ACCOUNT_EMAIL, TEST_ACCOUNT_EMAIL),
            ('account_auth', TEST_EMAIL, TEST_ACCOUNT_EMAIL),
            ('account_auth', TEST_ACCOUNT_EMAIL, TEST_EMAIL),
            ('account_auth', TEST_ACCOUNT_EMAIL, 'other@example.invalid')):
        denied = EmailMessage('synthetic', 'synthetic', fixture['EMAIL'], [target])
        denied.local_test_kind = kind
        denied.local_test_source_email = source
        try: backend.send_messages([denied])
        except SMTPException: pass
        else: raise AssertionError('Alias policy accepted forbidden message')
    allowed.cc = ['other@example.invalid']
    try: backend.send_messages([allowed])
    except SMTPException: pass
    else: raise AssertionError('Alias CC accepted')
    send.assert_called_once()
''')

    def test_authorized_mail_preserves_recipients_and_uses_gmail_tls(self):
        self.isolated('''
backend = get_connection()
message = EmailMessage('synthetic', 'synthetic', fixture['EMAIL'], [TEST_EMAIL], cc=[TEST_EMAIL], bcc=[TEST_EMAIL])
message.local_test_source_email = TEST_EMAIL
smtp = MagicMock()
with patch('katyshop303.local_mail.require_local_commercial_database') as identity, patch('smtplib.SMTP', return_value=smtp):
    assert backend.send_messages([message]) == 1
    identity.assert_called_once()
    smtp.starttls.assert_called_once()
    smtp.login.assert_called_once_with(fixture['EMAIL'], fixture['PASS_EMAIL'])
    assert smtp.sendmail.call_args.args[1] == [TEST_EMAIL, TEST_EMAIL, TEST_EMAIL]
''', KATYSHOP303_DEV_SMTP_TEST='1')

    def test_smtp_rejects_wrong_database_disabled_flag_and_custom_transport(self):
        self.isolated('''
from django.test import override_settings
from django.core.exceptions import ImproperlyConfigured
message = EmailMessage('synthetic', 'synthetic', fixture['EMAIL'], [TEST_EMAIL])
message.local_test_source_email = TEST_EMAIL
with patch('smtplib.SMTP', side_effect=AssertionError('SMTP forbidden')):
    with patch('katyshop303.local_mail.require_local_commercial_database', side_effect=ImproperlyConfigured('wrong DB')):
        try: get_connection().send_messages([message])
        except ImproperlyConfigured: pass
        else: raise AssertionError('Wrong DB accepted')
    with override_settings(LOCAL_TEST_SMTP_ENABLED=False):
        try: get_connection().send_messages([message])
        except SMTPException: pass
        else: raise AssertionError('Disabled SMTP accepted')
    with patch('katyshop303.local_mail.require_local_commercial_database'):
        for kwargs in (dict(host='remote.invalid'), dict(port=465), dict(use_tls=False)):
            try: get_connection(**kwargs).send_messages([message])
            except SMTPException: pass
            else: raise AssertionError('Custom SMTP accepted')
''', KATYSHOP303_DEV_SMTP_TEST='1')

    def test_admin_signals_and_plain_mail_fail_closed_without_customer_provenance(self):
        self.isolated('''
from applications.user.functions import notification_admin_by_mail, create_html_mail
from django.core.mail import send_mail
fixture['EMAIL'] = TEST_EMAIL
with patch('applications.user.functions.get_secret', return_value=TEST_EMAIL), patch('smtplib.SMTP', side_effect=AssertionError('SMTP forbidden')):
    assert notification_admin_by_mail('synthetic', 'Foreign customer data') is False
    try: send_mail('synthetic', 'unclassified', TEST_EMAIL, [TEST_EMAIL])
    except SMTPException: pass
    else: raise AssertionError('Unclassified message sent')
    message = create_html_mail(TEST_EMAIL, 'synthetic', 'send_email/email-verification-user.html', {}, source_email='other@example.invalid')
    try: message.send()
    except SMTPException: pass
    else: raise AssertionError('Foreign customer template sent')
''', KATYSHOP303_DEV_SMTP_TEST='1')

    def test_paypal_opt_in_preserves_form_captcha_and_stripe_gate(self):
        self.isolated('''
from applications.order.forms import CheckoutForm
from applications.order.stripe import stripe_calls_enabled
from applications.user.forms import UserLoginForm
assert list(CheckoutForm().fields['payment_method'].choices) == [('Paypal', 'Paypal')]
assert not stripe_calls_enabled()
assert UserLoginForm().fields['captcha'].widget.action == 'login'
assert UserLoginForm().fields['captcha'].widget.required_score == .5
''', KATYSHOP303_DEV_PAYPAL_SANDBOX='1')

    def test_paypal_local_transport_rejects_wrong_database_live_and_redirect(self):
        self.isolated('''
from applications.order.paypal import Paypal
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings
with patch('katyshop303.local_commercial.require_local_commercial_database', side_effect=ImproperlyConfigured('wrong DB')):
    try: Paypal()
    except ImproperlyConfigured: pass
    else: raise AssertionError('Wrong DB accepted')
with patch('katyshop303.local_commercial.require_local_commercial_database'):
    with override_settings(PAYPAL_ENVIRONMENT='live'):
        try: Paypal()
        except ValueError: pass
        else: raise AssertionError('Live accepted')
    provider = Paypal()
    provider.base_url = 'https://api-m.paypal.com'
    try: provider._token()
    except ValueError: pass
    else: raise AssertionError('Production endpoint accepted')
    provider.base_url = 'https://api-m.sandbox.paypal.com'
    with patch('requests.post', return_value=MagicMock(status_code=302)) as post:
        try: provider._token()
        except ValueError: pass
        else: raise AssertionError('Redirect accepted')
        assert post.call_args.kwargs['allow_redirects'] is False
''', KATYSHOP303_DEV_PAYPAL_SANDBOX='1')
