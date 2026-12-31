"""Checks that are safe to run without importing Django or using a database."""

import os
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from katyshop303.settings.guard import validate_cli_settings
from katyshop303.settings.secret_source import load_secret


ROOT = Path(__file__).resolve().parents[1]


class SettingsIsolationTests(unittest.TestCase):
    def test_original_mail_and_recaptcha_keys_remain_compatible_without_private_json(self):
        code = '''
from pathlib import Path
import sys
from unittest.mock import patch
def guard(event, arguments):
    if event == 'open' and isinstance(arguments[0], (str, bytes)):
        if Path(arguments[0]).resolve() == Path.cwd() / 'secret.json':
            raise AssertionError('Private JSON forbidden')
    if event in ('socket.connect', 'socket.getaddrinfo'):
        raise AssertionError('Network forbidden')
sys.addaudithook(guard)
fixture = {name: 'synthetic-' + name for name in (
    'SECRET_KEY', 'EMAIL', 'PASS_EMAIL', 'RECAPTCHA_PUBLIC_KEY', 'RECAPTCHA_PRIVATE_KEY',
    'DB_NAME', 'USER', 'PASSWORD', 'HOST', 'PORT')}
with patch('katyshop303.settings.secret_source.load_secret', return_value=fixture):
    from katyshop303.settings import prod
assert prod.MAILERS['default']['BACKEND'] == 'django.core.mail.backends.smtp.EmailBackend'
options = prod.MAILERS['default']['OPTIONS']
assert options == dict(host='smtp.gmail.com', port=587, username=fixture['EMAIL'],
                      password=fixture['PASS_EMAIL'], use_tls=True, timeout=10)
assert prod.RECAPTCHA_PUBLIC_KEY == fixture['RECAPTCHA_PUBLIC_KEY']
assert prod.RECAPTCHA_PRIVATE_KEY == fixture['RECAPTCHA_PRIVATE_KEY']
assert prod.RECAPTCHA_VERIFY_REQUEST_TIMEOUT == 10
assert not getattr(prod, 'SANDBOX_LOCAL_CAPTCHA', False)
'''
        environment = os.environ.copy()
        environment.update(DJANGO_SETTINGS_MODULE='katyshop303.settings.prod', PYTHONPATH=str(ROOT))
        result = subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT,
                                env=environment, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_production_stripe_is_retired_even_with_legacy_opt_in(self):
        # Import production in separate interpreters with a synthetic loader; never open secret.json.
        code = '''
import os
from unittest.mock import patch
fixture = {name: 'synthetic' for name in (
    'SECRET_KEY', 'EMAIL', 'PASS_EMAIL', 'RECAPTCHA_PUBLIC_KEY', 'RECAPTCHA_PRIVATE_KEY',
    'DB_NAME', 'USER', 'PASSWORD', 'HOST', 'PORT')}
with patch('katyshop303.settings.secret_source.load_secret', return_value=fixture):
    from katyshop303.settings import prod
assert prod.STRIPE_ENVIRONMENT == ''
assert prod.STRIPE_LIVE_ENABLED is False
assert prod.STRIPE_RETIRED is True
'''
        for value in (None, '', 'true', '1'):
            env = os.environ.copy()
            env.update(DJANGO_SETTINGS_MODULE='katyshop303.settings.prod',
                       KATYSHOP303_STRIPE_ENVIRONMENT='live', PYTHONPATH=str(ROOT))
            env.pop('KATYSHOP303_STRIPE_LIVE_ENABLED', None)
            if value is not None:
                env['KATYSHOP303_STRIPE_LIVE_ENABLED'] = value
            with self.subTest(value=value):
                result = subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT,
                                        env=env, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)


    def test_cli_needs_explicit_settings(self):
        with self.assertRaises(RuntimeError):
            validate_cli_settings({})
        with self.assertRaises(RuntimeError):
            validate_cli_settings({'DJANGO_SETTINGS_MODULE': 'katyshop303.settings.prod'})
        with self.assertRaises(RuntimeError):
            validate_cli_settings({'DJANGO_SETTINGS_MODULE': 'katyshop303.settings.test'})
        self.assertEqual(
            validate_cli_settings({'DJANGO_SETTINGS_MODULE': 'katyshop303.settings.postgres_test'}),
            'katyshop303.settings.postgres_test',
        )
        with self.assertRaises(RuntimeError):
            validate_cli_settings(
                {'DJANGO_SETTINGS_MODULE': 'katyshop303.settings.test'},
                ['check', '--settings=katyshop303.settings.prod'],
            )

    def test_local_secret_source_never_opens_real_file(self):
        for module in ('katyshop303.settings.postgres_test',):
            with self.subTest(module=module), patch('builtins.open') as open_file:
                values = load_secret(module, Path('never-opened.json'))
                open_file.assert_not_called()
                self.assertIn('synthetic', values['SECRET_KEY'])
                self.assertTrue(values['EMAIL'].endswith('.invalid'))
                self.assertNotIn('STRIPE_PRIVATE_KEY', values)
                self.assertNotIn('PAYPAL_CLIENT_ID', values)


    def test_unknown_and_missing_modules_never_open_files(self):
        for module in ('katyshop303.settings.unknown', None, ''):
            with self.subTest(module=module), patch('builtins.open') as open_file:
                with self.assertRaisesRegex(ValueError, 'Módulo de configuración no permitido'):
                    load_secret(module, Path('never-opened.json'))
                open_file.assert_not_called()

    def test_production_reads_only_a_temporary_json_fixture(self):
        fixture = {'SECRET_KEY': 'fixture-only', 'EMAIL': 'fixture@example.invalid'}
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            path = Path(directory) / 'fixture.json'
            path.write_text(json.dumps(fixture), encoding='utf-8')
            self.assertEqual(load_secret('katyshop303.settings.prod', path), fixture)

    def test_production_keeps_paypal_aliases_but_discards_all_stripe_keys(self):
        fixture = {'PAYPAL_CLIENT_ID': 'paypal-legacy-fixture',
                   'PAYPAL_CLIENT_SECRET': 'paypal-secret-fixture',
                   'STRIPE_PRIVATE_KEY': 'sk_live_legacy_fixture',
                   'STRIPE_LIVE_PRIVATE_KEY': 'sk_live_conflicting_fixture',
                   'STRIPE_ENDPOINT_SECRET': 'whsec_legacy_fixture',
                   'STRIPE_PUBLIC_KEY': 'pk_live_fixture',
                   'RECAPTCHA_PUBLIC_KEY': 'captcha-fixture',
                   'PASS_EMAIL': 'smtp-fixture'}
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            path = Path(directory) / 'synthetic.json'
            path.write_text(json.dumps(fixture), encoding='utf-8')
            for selector in ({}, {'KATYSHOP303_PAYPAL_ENVIRONMENT': 'live',
                                  'KATYSHOP303_STRIPE_ENVIRONMENT': 'live'}):
                with self.subTest(selector=selector), patch.dict(os.environ, selector, clear=True):
                    values = load_secret('katyshop303.settings.prod', path)
                    self.assertFalse(any(name.startswith('STRIPE_') for name in values))
                    self.assertEqual(values['PAYPAL_CLIENT_ID'], fixture['PAYPAL_CLIENT_ID'])
                    self.assertEqual(values['RECAPTCHA_PUBLIC_KEY'], 'captcha-fixture')
                    self.assertEqual(values['PASS_EMAIL'], 'smtp-fixture')
                    if selector:
                        self.assertEqual(values['PAYPAL_LIVE_CLIENT_ID'], fixture['PAYPAL_CLIENT_ID'])
                        self.assertEqual(values['PAYPAL_LIVE_CLIENT_SECRET'], fixture['PAYPAL_CLIENT_SECRET'])

    def test_conflicting_paypal_aliases_fail_without_selecting_a_credential(self):
        fixture = {'PAYPAL_CLIENT_ID': 'paypal-old-fixture',
                   'PAYPAL_LIVE_CLIENT_ID': 'paypal-new-fixture'}
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            path = Path(directory) / 'synthetic.json'
            path.write_text(json.dumps(fixture), encoding='utf-8')
            for mode in ('live', 'sandbox'):
                with patch.dict(os.environ, {'KATYSHOP303_PAYPAL_ENVIRONMENT': mode}, clear=True):
                    with self.assertRaisesRegex(Exception, 'Conflicting production credentials'):
                        load_secret('katyshop303.settings.prod', path)
            fixture['PAYPAL_LIVE_CLIENT_ID'] = fixture['PAYPAL_CLIENT_ID']
            path.write_text(json.dumps(fixture), encoding='utf-8')
            with patch.dict(os.environ, {'KATYSHOP303_PAYPAL_ENVIRONMENT': 'live'}, clear=True):
                values = load_secret('katyshop303.settings.prod', path)
                self.assertEqual(values['PAYPAL_LIVE_CLIENT_ID'], fixture['PAYPAL_CLIENT_ID'])

    def test_production_settings_import_with_only_synthetic_legacy_payment_names(self):
        fixture = {
            'SECRET_KEY': 'synthetic-production-import-fixture-only',
            'DB_NAME': 'synthetic', 'USER': 'synthetic',
            'PASSWORD': 'synthetic', 'HOST': '127.0.0.1', 'PORT': '1',
            'EMAIL': 'synthetic@example.invalid', 'PASS_EMAIL': 'synthetic',
            'RECAPTCHA_PUBLIC_KEY': 'synthetic',
            'RECAPTCHA_PRIVATE_KEY': 'synthetic',
            'PAYPAL_CLIENT_ID': 'paypal-legacy-fixture',
            'PAYPAL_CLIENT_SECRET': 'paypal-secret-fixture',
            'STRIPE_PRIVATE_KEY': 'sk_live_fixture',
            'STRIPE_ENDPOINT_SECRET': 'whsec_fixture',
            'STRIPE_PUBLIC_KEY': 'pk_live_fixture',
        }
        code = (
            'from django.conf import settings; '
            'from katyshop303.settings.base import get_secret, secret; '
            'assert settings.PAYPAL_ENVIRONMENT == "live"; '
            'assert settings.STRIPE_ENVIRONMENT == "" and settings.STRIPE_RETIRED; '
            'assert get_secret("PAYPAL_LIVE_CLIENT_ID") == get_secret("PAYPAL_CLIENT_ID"); '
            'assert not any(k.startswith("STRIPE_") for k in secret)'
        )
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            (Path(directory) / 'secret.json').write_text(json.dumps(fixture), encoding='utf-8')
            env = os.environ.copy()
            env.update(DJANGO_SETTINGS_MODULE='katyshop303.settings.prod',
                       KATYSHOP303_PAYPAL_ENVIRONMENT='live',
                       KATYSHOP303_STRIPE_ENVIRONMENT='live', PYTHONPATH=str(ROOT))
            result = subprocess.run([sys.executable, '-B', '-c', code], cwd=directory,
                                    env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_manage_refuses_production_before_importing_django(self):
        env = os.environ.copy()
        env['DJANGO_SETTINGS_MODULE'] = 'katyshop303.settings.prod'
        env.pop('KATYSHOP303_ALLOW_PRODUCTION_COMMANDS', None)
        result = subprocess.run(
            [sys.executable, str(ROOT / 'manage.py'), 'check'],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('KATYSHOP303_ALLOW_PRODUCTION_COMMANDS', result.stderr)
        self.assertNotIn('No module named', result.stderr)


if __name__ == '__main__':
    unittest.main()
