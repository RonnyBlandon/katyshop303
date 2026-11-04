"""Local DB credential selection and retired settings, with no network/private IO."""

import importlib
import json
import unittest
from unittest.mock import mock_open, patch

from django.core.exceptions import ImproperlyConfigured
from katyshop303.settings.local_postgres import local_postgres_credentials
from katyshop303.settings.guard import validate_cli_settings


class LocalPostgresSettingsTests(unittest.TestCase):
    def test_existing_credentials_select_database_fields_only_and_require_loopback_5432(self):
        fixture = dict(DB_NAME='katyshop303_local', HOST='localhost', PORT='5432',
                       USER='synthetic-user', PASSWORD='synthetic-password',
                       PAYPAL_SANDBOX_CLIENT_SECRET='forbidden', EMAIL='forbidden')
        with patch('pathlib.Path.open', mock_open(read_data=json.dumps(fixture))):
            self.assertEqual(local_postgres_credentials(), dict(HOST='127.0.0.1', PORT='5432',
                USER='synthetic-user', PASSWORD='synthetic-password'))
        for field, value in (('HOST', 'remote.invalid'), ('PORT', '5433'),
                             ('DB_NAME', 'other'), ('USER', ''), ('PASSWORD', None)):
            with self.subTest(field=field), patch('pathlib.Path.open', mock_open(
                    read_data=json.dumps({**fixture, field: value}))):
                with self.assertRaises(ImproperlyConfigured):
                    local_postgres_credentials()

    def test_retired_operational_settings_fail_before_credentials_or_connection(self):
        for name in ('postgres_sandbox', 'postgres_stripe_test', 'test'):
            with self.subTest(module=name), patch('psycopg.connect') as connect, patch('pathlib.Path.open') as opener:
                with self.assertRaisesRegex(ImproperlyConfigured, 'retirada'):
                    importlib.import_module('katyshop303.settings.' + name)
                connect.assert_not_called()
                opener.assert_not_called()

    def test_maintenance_database_commands_cannot_migrate_flush_or_open_shell(self):
        env = {'DJANGO_SETTINGS_MODULE': 'katyshop303.settings.postgres_test'}
        for args in (['test'], ['check'], ['makemigrations', '--check', '--dry-run']):
            self.assertEqual(validate_cli_settings(env, args), env['DJANGO_SETTINGS_MODULE'])
        for args in (['migrate'], ['flush'], ['shell'], ['runserver'], ['makemigrations'],
                     ['makemigrations', '--check'], ['makemigrations', '--dry-run']):
            with self.subTest(args=args), self.assertRaises(RuntimeError):
                validate_cli_settings(env, args)
