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
from katyshop303.settings.secret_source import load_secret, sandbox_recaptcha_keys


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

    def test_production_stripe_live_gate_is_off_by_default_and_requires_exact_opt_in(self):
        # Import production in separate interpreters with a synthetic loader; never open secret.json.
        code = '''
import os
from unittest.mock import patch
fixture = {name: 'synthetic' for name in (
    'SECRET_KEY', 'EMAIL', 'PASS_EMAIL', 'RECAPTCHA_PUBLIC_KEY', 'RECAPTCHA_PRIVATE_KEY',
    'DB_NAME', 'USER', 'PASSWORD', 'HOST', 'PORT')}
with patch('katyshop303.settings.secret_source.load_secret', return_value=fixture):
    from katyshop303.settings import prod
assert prod.STRIPE_ENVIRONMENT == 'live'
assert prod.STRIPE_LIVE_ENABLED is (os.environ.get('KATYSHOP303_STRIPE_LIVE_ENABLED') == '1')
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

    def test_dedicated_stripe_settings_do_not_open_json_until_opted_in(self):
        module = 'katyshop303.settings.postgres_stripe_test'
        with patch.dict(os.environ, {}, clear=True), patch('builtins.open') as source:
            values = load_secret(module, Path('never-opened.json'))
            source.assert_not_called()
            self.assertNotIn('STRIPE_TEST_PRIVATE_KEY', values)
        with patch.dict(os.environ, {'KATYSHOP303_STRIPE_ENVIRONMENT': 'live'}, clear=True), patch('builtins.open') as source:
            with self.assertRaisesRegex(Exception, 'require Test mode'):
                load_secret(module, Path('never-opened.json'))
            source.assert_not_called()

    def test_dedicated_stripe_settings_load_only_test_pair_without_paypal(self):
        fixture = {'STRIPE_TEST_PRIVATE_KEY': 'sk_test_fixture',
                   'STRIPE_TEST_ENDPOINT_SECRET': 'whsec_test_fixture',
                   'STRIPE_PRIVATE_KEY': 'sk_live_fixture',
                   'PAYPAL_CLIENT_SECRET': 'synthetic-not-allowed'}
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            path = Path(directory) / 'synthetic.json'
            path.write_text(json.dumps(fixture), encoding='utf-8')
            with patch.dict(os.environ, {'KATYSHOP303_SANDBOX_STRIPE_TEST': '1'}, clear=True):
                values = load_secret('katyshop303.settings.postgres_stripe_test', path)
            self.assertEqual(values['STRIPE_TEST_PRIVATE_KEY'], 'sk_test_fixture')
            self.assertNotIn('STRIPE_PRIVATE_KEY', values)
            self.assertNotIn('PAYPAL_CLIENT_SECRET', values)

    def test_dedicated_stripe_commands_require_opt_in_and_reject_test_runner(self):
        module = 'katyshop303.settings.postgres_stripe_test'
        with self.assertRaisesRegex(RuntimeError, 'ALLOW_STRIPE_TEST_COMMANDS'):
            validate_cli_settings({'DJANGO_SETTINGS_MODULE': module}, ['check'])
        environment = {'DJANGO_SETTINGS_MODULE': module, 'KATYSHOP303_ALLOW_STRIPE_TEST_COMMANDS': '1'}
        self.assertEqual(validate_cli_settings(environment, ['check']), module)
        with self.assertRaisesRegex(RuntimeError, 'postgres_test'):
            validate_cli_settings(environment, ['test'])

    def test_stripe_test_json_keys_require_opt_in_and_never_load_live_values(self):
        fixture = {'PAYPAL_SANDBOX_CLIENT_ID': 'synthetic-client',
                   'PAYPAL_SANDBOX_CLIENT_SECRET': 'synthetic-secret',
                   'PAYPAL_SANDBOX_MERCHANT_ID': 'synthetic-merchant',
                   'STRIPE_TEST_PRIVATE_KEY': 'sk_test_synthetic',
                   'STRIPE_TEST_ENDPOINT_SECRET': 'whsec_test_synthetic',
                   'STRIPE_PRIVATE_KEY': 'sk_live_synthetic',
                   'STRIPE_ENDPOINT_SECRET': 'whsec_live_synthetic'}
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            path = Path(directory) / 'synthetic.json'
            path.write_text(json.dumps(fixture), encoding='utf-8')
            with patch.dict(os.environ, {}, clear=True):
                self.assertNotIn('STRIPE_TEST_PRIVATE_KEY', load_secret(
                    'katyshop303.settings.postgres_sandbox', path))
            with patch.dict(os.environ, {'KATYSHOP303_SANDBOX_STRIPE_TEST': '1',
                                        'STRIPE_TEST_PRIVATE_KEY': 'sk_live_ignored'}, clear=True):
                values = load_secret('katyshop303.settings.postgres_sandbox', path)
            self.assertEqual(values['STRIPE_TEST_PRIVATE_KEY'], 'sk_test_synthetic')
            self.assertEqual(values['STRIPE_TEST_ENDPOINT_SECRET'], 'whsec_test_synthetic')
            self.assertNotIn('STRIPE_PRIVATE_KEY', values)
            self.assertNotIn('STRIPE_ENDPOINT_SECRET', values)

    def test_stripe_test_json_never_falls_back_for_missing_or_live_keys(self):
        from katyshop303.settings.secret_source import sandbox_stripe_test_keys
        with patch.dict(os.environ, {'KATYSHOP303_SANDBOX_STRIPE_TEST': '1'}, clear=True):
            for source in ({'STRIPE_PRIVATE_KEY': 'sk_live_fixture'},
                           {'STRIPE_TEST_PRIVATE_KEY': 'sk_live_fixture',
                            'STRIPE_TEST_ENDPOINT_SECRET': 'whsec_fixture'},
                           {'STRIPE_TEST_PRIVATE_KEY': 'sk_test_fixture'},
                           {'STRIPE_TEST_PRIVATE_KEY': 'sk_test_fixture',
                            'STRIPE_TEST_ENDPOINT_SECRET': 'invalid'}):
                with self.subTest(source=source), self.assertRaisesRegex(Exception, 'Stripe Test credential'):
                    sandbox_stripe_test_keys(source)

    def test_stripe_test_webhook_secret_cannot_reuse_known_live_secret(self):
        from katyshop303.settings.secret_source import sandbox_stripe_test_keys
        with patch.dict(os.environ, {'KATYSHOP303_SANDBOX_STRIPE_TEST': '1'}, clear=True):
            for live_name in ('STRIPE_ENDPOINT_SECRET', 'STRIPE_LIVE_ENDPOINT_SECRET'):
                with self.subTest(name=live_name), self.assertRaisesRegex(Exception, 'differ from Live'):
                    sandbox_stripe_test_keys({'STRIPE_TEST_PRIVATE_KEY': 'sk_test_fixture',
                                             'STRIPE_TEST_ENDPOINT_SECRET': 'whsec_same',
                                             live_name: 'whsec_same'})

    def test_public_sandbox_requires_separate_recaptcha_keys(self):
        keys = {
            'RECAPTCHA_PUBLIC_KEY': 'synthetic-site-fixture',
            'RECAPTCHA_PRIVATE_KEY': 'synthetic-secret-fixture',
        }
        self.assertIsNone(sandbox_recaptcha_keys('', keys))
        self.assertEqual(sandbox_recaptcha_keys('shop.example.test', keys),
                         ('synthetic-site-fixture', 'synthetic-secret-fixture'))
        for incomplete in ({},
                           {'RECAPTCHA_PUBLIC_KEY':
                            'synthetic-site-fixture'},
                           {'RECAPTCHA_PRIVATE_KEY':
                            'synthetic-secret-fixture'}):
            with self.subTest(incomplete=incomplete):
                with self.assertRaisesRegex(Exception, 'both reCAPTCHA keys'):
                    sandbox_recaptcha_keys('shop.example.test', incomplete)

    def test_cli_needs_explicit_settings(self):
        with self.assertRaises(RuntimeError):
            validate_cli_settings({})
        with self.assertRaises(RuntimeError):
            validate_cli_settings({'DJANGO_SETTINGS_MODULE': 'katyshop303.settings.prod'})
        self.assertEqual(
            validate_cli_settings({'DJANGO_SETTINGS_MODULE': 'katyshop303.settings.test'}),
            'katyshop303.settings.test',
        )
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
        for module in ('katyshop303.settings.dev', 'katyshop303.settings.test',
                       'katyshop303.settings.postgres_test'):
            with self.subTest(module=module), patch('builtins.open') as open_file:
                values = load_secret(module, Path('never-opened.json'))
                open_file.assert_not_called()
                self.assertIn('synthetic', values['SECRET_KEY'])
                self.assertTrue(values['EMAIL'].endswith('.invalid'))
                self.assertNotIn('STRIPE_PRIVATE_KEY', values)
                self.assertNotIn('PAYPAL_CLIENT_ID', values)

    def test_sandbox_secret_source_reads_only_allowed_keys_from_temporary_json(self):
        module = 'katyshop303.settings.postgres_sandbox'
        fixture = {
            'PAYPAL_SANDBOX_CLIENT_ID': 'synthetic-client',
            'PAYPAL_SANDBOX_CLIENT_SECRET': 'synthetic-secret',
            'PAYPAL_SANDBOX_MERCHANT_ID': 'synthetic-merchant',
            'PAYPAL_CLIENT_ID': 'live-must-not-be-used',
            'PAYPAL_CLIENT_SECRET': 'live-secret-must-not-be-used',
            'STRIPE_PRIVATE_KEY': 'sk_live_must_not_be_used',
            'STRIPE_ENDPOINT_SECRET': 'whsec_live_must_not_be_used',
        }
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            path = Path(directory) / 'secret.json'
            path.write_text(json.dumps(fixture), encoding='utf-8')
            with patch.dict(os.environ, {
                    'KATYSHOP303_PAYPAL_SANDBOX_CLIENT_ID': 'ignored-environment-value',
                    'KATYSHOP303_PAYPAL_SANDBOX_MERCHANT_ID': 'ignored-merchant',
            }, clear=True):
                values = load_secret(module, path)
            for name in ('PAYPAL_SANDBOX_CLIENT_ID', 'PAYPAL_SANDBOX_CLIENT_SECRET',
                         'PAYPAL_SANDBOX_MERCHANT_ID'):
                self.assertEqual(values[name], fixture[name])
            for name in ('PAYPAL_CLIENT_ID', 'PAYPAL_CLIENT_SECRET',
                         'STRIPE_PRIVATE_KEY', 'STRIPE_ENDPOINT_SECRET'):
                self.assertNotIn(name, values)
            for name in ('PAYPAL_SANDBOX_CLIENT_ID', 'PAYPAL_SANDBOX_CLIENT_SECRET',
                         'PAYPAL_SANDBOX_MERCHANT_ID'):
                with self.subTest(missing=name):
                    incomplete = dict(fixture)
                    incomplete.pop(name)
                    path.write_text(json.dumps(incomplete), encoding='utf-8')
                    with patch.dict(os.environ, {}, clear=True):
                        with self.assertRaisesRegex(Exception, name):
                            load_secret(module, path)
            path.write_text(json.dumps(fixture), encoding='utf-8')
            with patch.dict(os.environ, {
                    'KATYSHOP303_SANDBOX_PUBLIC_HOST': 'shop.example.test',
            }, clear=True):
                with self.assertRaisesRegex(Exception, 'both reCAPTCHA keys'):
                    load_secret(module, path)
                public_fixture = dict(fixture, RECAPTCHA_PUBLIC_KEY='site-fixture',
                                      RECAPTCHA_PRIVATE_KEY='secret-fixture')
                path.write_text(json.dumps(public_fixture), encoding='utf-8')
                values = load_secret(module, path)
                self.assertEqual(values['RECAPTCHA_PUBLIC_KEY'], 'site-fixture')
        with patch.dict(os.environ, {
                'KATYSHOP303_STRIPE_LIVE_PRIVATE_KEY': 'synthetic-live-placeholder',
        }, clear=True), patch('builtins.open') as open_file:
            with self.assertRaisesRegex(Exception, 'Live payment credentials'):
                load_secret(module, Path('never-opened.json'))
            open_file.assert_not_called()
        with patch.dict(os.environ, {'KATYSHOP303_PAYPAL_ENVIRONMENT': 'live'},
                        clear=True), patch('builtins.open') as open_file:
            with self.assertRaisesRegex(Exception, 'Sandbox requires'):
                load_secret(module, Path('never-opened.json'))
            open_file.assert_not_called()

    def test_sandbox_management_requires_explicit_flag_and_disallows_test_runner(self):
        module = 'katyshop303.settings.postgres_sandbox'
        with self.assertRaisesRegex(RuntimeError, 'SANDBOX_COMMANDS'):
            validate_cli_settings({'DJANGO_SETTINGS_MODULE': module}, ['check'])
        environment = {'DJANGO_SETTINGS_MODULE': module,
                       'KATYSHOP303_ALLOW_SANDBOX_COMMANDS': '1'}
        self.assertEqual(validate_cli_settings(environment, ['check']), module)
        with self.assertRaisesRegex(RuntimeError, 'postgres_test'):
            validate_cli_settings(environment, ['test'])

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

    def test_legacy_live_names_resolve_only_for_explicit_production_modes(self):
        fixture = {
            'PAYPAL_CLIENT_ID': 'paypal-legacy-fixture',
            'PAYPAL_CLIENT_SECRET': 'paypal-secret-fixture',
            'STRIPE_PRIVATE_KEY': 'sk_live_legacy_fixture',
            'STRIPE_ENDPOINT_SECRET': 'whsec_legacy_fixture',
            'STRIPE_PUBLIC_KEY': 'pk_live_fixture',
            'RECAPTCHA_PUBLIC_KEY': 'captcha-fixture',
            'PASS_EMAIL': 'smtp-fixture',
            'PAYPAL_SANDBOX_CLIENT_ID': 'sandbox-fixture',
        }
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            path = Path(directory) / 'synthetic.json'
            path.write_text(json.dumps(fixture), encoding='utf-8')
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(load_secret('katyshop303.settings.prod', path), fixture)
            with patch.dict(os.environ, {'KATYSHOP303_PAYPAL_ENVIRONMENT': 'live'},
                            clear=True):
                values = load_secret('katyshop303.settings.prod', path)
                self.assertEqual(values['PAYPAL_LIVE_CLIENT_ID'], fixture['PAYPAL_CLIENT_ID'])
                self.assertEqual(values['PAYPAL_LIVE_CLIENT_SECRET'], fixture['PAYPAL_CLIENT_SECRET'])
                self.assertNotIn('STRIPE_LIVE_PRIVATE_KEY', values)
                self.assertEqual(values['PAYPAL_SANDBOX_CLIENT_ID'], 'sandbox-fixture')
            with patch.dict(os.environ, {'KATYSHOP303_STRIPE_ENVIRONMENT': 'live'},
                            clear=True):
                values = load_secret('katyshop303.settings.prod', path)
                self.assertEqual(values['STRIPE_LIVE_PRIVATE_KEY'], fixture['STRIPE_PRIVATE_KEY'])
                self.assertEqual(values['STRIPE_LIVE_ENDPOINT_SECRET'], fixture['STRIPE_ENDPOINT_SECRET'])
                self.assertNotIn('PAYPAL_LIVE_CLIENT_ID', values)
                self.assertEqual(values['STRIPE_PUBLIC_KEY'], 'pk_live_fixture')
                self.assertEqual(values['RECAPTCHA_PUBLIC_KEY'], 'captcha-fixture')
                self.assertEqual(values['PASS_EMAIL'], 'smtp-fixture')

    def test_conflicting_live_names_fail_instead_of_selecting_a_credential(self):
        fixture = {'STRIPE_PRIVATE_KEY': 'sk_live_old_fixture',
                   'STRIPE_LIVE_PRIVATE_KEY': 'sk_live_new_fixture',
                   'PAYPAL_CLIENT_ID': 'paypal-old-fixture',
                   'PAYPAL_LIVE_CLIENT_ID': 'paypal-new-fixture'}
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            path = Path(directory) / 'synthetic.json'
            path.write_text(json.dumps(fixture), encoding='utf-8')
            for selector, names in (
                    ('KATYSHOP303_STRIPE_ENVIRONMENT', 'STRIPE_LIVE_PRIVATE_KEY'),
                    ('KATYSHOP303_PAYPAL_ENVIRONMENT', 'PAYPAL_LIVE_CLIENT_ID')):
                scoped = dict(fixture)
                scoped.pop('PAYPAL_LIVE_CLIENT_ID' if 'STRIPE' in selector
                           else 'STRIPE_LIVE_PRIVATE_KEY')
                path.write_text(json.dumps(scoped), encoding='utf-8')
                with self.subTest(selector=selector), patch.dict(
                        os.environ, {selector: 'live'}, clear=True):
                    with self.assertRaisesRegex(Exception, names):
                        load_secret('katyshop303.settings.prod', path)
            path.write_text(json.dumps(fixture), encoding='utf-8')
            with patch.dict(os.environ, {'KATYSHOP303_STRIPE_ENVIRONMENT': 'test',
                                        'KATYSHOP303_PAYPAL_ENVIRONMENT': 'sandbox'},
                            clear=True):
                with self.assertRaisesRegex(Exception, 'Conflicting production credentials'):
                    load_secret('katyshop303.settings.prod', path)
            matching = dict(fixture, STRIPE_LIVE_PRIVATE_KEY='sk_live_old_fixture',
                            PAYPAL_LIVE_CLIENT_ID='paypal-old-fixture')
            path.write_text(json.dumps(matching), encoding='utf-8')
            with patch.dict(os.environ, {'KATYSHOP303_STRIPE_ENVIRONMENT': 'live',
                                        'KATYSHOP303_PAYPAL_ENVIRONMENT': 'live'},
                            clear=True):
                values = load_secret('katyshop303.settings.prod', path)
                self.assertEqual(values['STRIPE_LIVE_PRIVATE_KEY'], fixture['STRIPE_PRIVATE_KEY'])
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
            'from katyshop303.settings.base import get_secret; '
            'assert settings.PAYPAL_ENVIRONMENT == "live"; '
            'assert settings.STRIPE_ENVIRONMENT == "live"; '
            'assert get_secret("PAYPAL_LIVE_CLIENT_ID") == get_secret("PAYPAL_CLIENT_ID"); '
            'assert get_secret("STRIPE_LIVE_PRIVATE_KEY") == get_secret("STRIPE_PRIVATE_KEY")'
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

    def test_postgres_settings_require_explicit_local_parameters(self):
        env = os.environ.copy()
        env['DJANGO_SETTINGS_MODULE'] = 'katyshop303.settings.postgres_test'
        for key in tuple(env):
            if key.startswith('KATYSHOP303_PG_'):
                env.pop(key)
        result = subprocess.run(
            [sys.executable, str(ROOT / 'manage.py'), 'check'],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=10,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('KATYSHOP303_PG_HOST', result.stderr)
        self.assertNotIn('psycopg.OperationalError', result.stderr)


if __name__ == '__main__':
    unittest.main()
