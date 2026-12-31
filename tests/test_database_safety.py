"""Database runner checks without creating additional databases."""
from unittest import TestCase
from unittest.mock import patch

from katyshop303.settings.postgres_test_runner import IsolatedPostgresRunner


class RunnerSafetyTests(TestCase):
    def test_runner_rejects_commercial_names_before_connecting(self):
        runner = IsolatedPostgresRunner(verbosity=0)
        for name in ('katyshop303_local', 'katyshop303_migracion', 'unknown'):
            with self.subTest(name=name), patch.object(runner, 'test_name', name), \
                    patch('katyshop303.settings.postgres_test_runner.psycopg.connect') as connect:
                with self.assertRaises(RuntimeError):
                    runner._connect(name)
                connect.assert_not_called()

    def test_runner_rejects_existing_database_without_creating_or_removing_it(self):
        runner = IsolatedPostgresRunner(verbosity=0)
        with patch.object(runner, '_connect') as connect, \
                patch.object(runner, '_verify_cluster'), \
                patch.object(runner, '_database_record', return_value=(123, 'existing')):
            admin = connect.return_value.__enter__.return_value
            admin.cursor.return_value.__enter__.return_value.fetchone.return_value = (True,)
            from django.conf import settings
            with patch('katyshop303.settings.postgres_test_runner.connection') as db:
                db.settings_dict = {'NAME': 'postgres'}
                with patch.dict(settings.DATABASES['default'], {'NAME': 'postgres'}):
                    with self.assertRaisesRegex(RuntimeError, 'ya existe'):
                        runner._preflight()
