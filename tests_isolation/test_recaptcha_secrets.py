"""Environment selection with synthetic JSON only, without Django setup or a DB."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import mock_open, patch

from django.core.exceptions import ImproperlyConfigured

from katyshop303.settings.secret_source import load_secret


def fixture():
    return dict(DB_NAME='katyshop303_local', USER='fixture-user',
                PASSWORD='fixture-password', HOST='localhost', PORT='5432',
                EMAIL='fixture@example.invalid', PASS_EMAIL='fixture-smtp',
                RECAPTCHA_PUBLIC_KEY='production-public-fixture',
                RECAPTCHA_PRIVATE_KEY='production-private-fixture',
                RECAPTCHA_TEST_PUBLIC_KEY='development-public-fixture',
                RECAPTCHA_TEST_PRIVATE_KEY='development-private-fixture',
                PAYPAL_SANDBOX_CLIENT_ID='synthetic-client',
                PAYPAL_SANDBOX_CLIENT_SECRET='synthetic-secret',
                PAYPAL_SANDBOX_MERCHANT_ID='synthetic-merchant')


class RecaptchaSecretTests(unittest.TestCase):
    def load(self, module, values):
        with patch.dict(os.environ, {}, clear=True), patch(
                'builtins.open', mock_open(read_data=json.dumps(values))):
            return load_secret('katyshop303.settings.' + module, 'synthetic.json')

    def test_dev_maps_only_test_pair_and_preserves_local_database_and_mail(self):
        source = fixture()
        values = self.load('dev', source)
        for suffix in ('PUBLIC_KEY', 'PRIVATE_KEY'):
            self.assertEqual(values['RECAPTCHA_' + suffix], source['RECAPTCHA_TEST_' + suffix])
            self.assertNotIn('RECAPTCHA_TEST_' + suffix, values)
        for name in ('DB_NAME', 'USER', 'PASSWORD', 'HOST', 'PORT', 'EMAIL', 'PASS_EMAIL'):
            self.assertEqual(values[name], source[name])
        self.assertNotIn('STRIPE_PRIVATE_KEY', values)
        self.assertNotIn('PAYPAL_CLIENT_ID', values)

    def test_prod_keeps_original_pair_even_with_test_keys(self):
        for include_test in (True, False):
            source = fixture()
            if not include_test:
                source = {key: value for key, value in source.items() if not key.startswith('RECAPTCHA_TEST_')}
            values = self.load('prod', source)
            for suffix in ('PUBLIC_KEY', 'PRIVATE_KEY'):
                self.assertEqual(values['RECAPTCHA_' + suffix], source['RECAPTCHA_' + suffix])

    def test_dev_does_not_require_production_pair(self):
        source = fixture()
        del source['RECAPTCHA_PUBLIC_KEY'], source['RECAPTCHA_PRIVATE_KEY']
        self.assertEqual(self.load('dev', source)['RECAPTCHA_PUBLIC_KEY'],
                         source['RECAPTCHA_TEST_PUBLIC_KEY'])

    def test_missing_or_invalid_dev_keys_fail_without_fallback_or_disclosure(self):
        for name in ('RECAPTCHA_TEST_PUBLIC_KEY', 'RECAPTCHA_TEST_PRIVATE_KEY'):
            for invalid in (None, '', ' \t', 123, False, []):
                with self.subTest(name=name, invalid=invalid):
                    source = fixture()
                    if invalid is None:
                        source.pop(name)
                    else:
                        source[name] = invalid
                    with self.assertRaisesRegex(ImproperlyConfigured, name) as caught:
                        self.load('dev', source)
                    for value in fixture().values():
                        self.assertNotIn(value, str(caught.exception))

    def test_isolated_suites_never_open_json_or_resolve_environment_keys(self):
        for module in ('test', 'postgres_test', 'postgres_stripe_test'):
            with self.subTest(module=module), patch.dict(os.environ, fixture(), clear=True), patch(
                    'builtins.open', side_effect=AssertionError('No private JSON')):
                values = load_secret('katyshop303.settings.' + module, 'never-opened.json')
            self.assertEqual(values['RECAPTCHA_PUBLIC_KEY'], 'synthetic-local-only')
            self.assertEqual(values['RECAPTCHA_PRIVATE_KEY'], 'synthetic-local-only')
            self.assertTrue(values['EMAIL'].endswith('.invalid'))

    def test_dev_database_restriction_remains(self):
        for name, value in (('DB_NAME', 'other'), ('HOST', 'remote.invalid'), ('PORT', '5433')):
            with self.subTest(name=name), self.assertRaisesRegex(ImproperlyConfigured, 'solo permite'):
                self.load('dev', {**fixture(), name: value})

    def test_real_settings_forms_and_widget_use_same_environment_pair(self):
        code = '''
import sys
from pathlib import Path
from unittest.mock import mock_open, patch
def guard(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo'):
        raise AssertionError('Network forbidden')
    if event == 'open' and isinstance(args[0], (str, bytes)) and Path(args[0]).name == 'secret.json':
        raise AssertionError('Private JSON forbidden')
sys.addaudithook(guard)
import json, django
from tests_isolation.test_recaptcha_secrets import fixture
source = dict(fixture(), SECRET_KEY='synthetic-settings-key')
with patch('katyshop303.settings.secret_source.open', mock_open(read_data=json.dumps(source)), create=True):
    django.setup()
from django.conf import settings
from django_recaptcha.client import RecaptchaResponse
from applications.user.forms import UserLoginForm, UserRegisterForm, UserProfileForm
from applications.home.forms import ContactForm
prefix = 'RECAPTCHA_TEST_' if settings.SETTINGS_MODULE.endswith('.dev') else 'RECAPTCHA_'
assert settings.RECAPTCHA_PUBLIC_KEY == source[prefix + 'PUBLIC_KEY']
assert settings.RECAPTCHA_PRIVATE_KEY == source[prefix + 'PRIVATE_KEY']
for form, action in ((UserLoginForm(), 'login'), (UserRegisterForm(), 'register'),
                     (UserProfileForm(id_user=1), 'profile'), (ContactForm(), 'contact')):
    field = form.fields['captcha']
    html = str(field.widget.render('captcha', None))
    assert settings.RECAPTCHA_PUBLIC_KEY in html
    assert settings.RECAPTCHA_PRIVATE_KEY not in html
    other = 'RECAPTCHA_' if prefix == 'RECAPTCHA_TEST_' else 'RECAPTCHA_TEST_'
    assert source[other + 'PUBLIC_KEY'] not in html
    assert 'grecaptcha.execute' in html and 'action: ' in html and action in html
    assert field.widget.action == action and field.widget.required_score == 0.5
    result = RecaptchaResponse(True, action=action, extra_data={'score': .9, 'hostname': settings.ALLOWED_HOSTS[0]})
    with patch('django_recaptcha.client.submit', return_value=result) as submit:
        assert field.clean('synthetic-token') == 'synthetic-token'
        assert submit.call_args.kwargs['private_key'] == settings.RECAPTCHA_PRIVATE_KEY
'''
        root = Path(__file__).resolve().parents[1]
        for module in ('dev', 'prod'):
            env = os.environ.copy()
            env['DJANGO_SETTINGS_MODULE'] = 'katyshop303.settings.' + module
            with self.subTest(module=module):
                result = subprocess.run([sys.executable, '-B', '-c', code], cwd=root,
                                        env=env, capture_output=True, text=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr)
