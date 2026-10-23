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
