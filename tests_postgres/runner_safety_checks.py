"""Run separately with unittest against the exclusive local PostgreSQL cluster."""

import secrets
import unittest
from pathlib import Path
from unittest.mock import patch

import django
from django.conf import settings
from psycopg import sql


django.setup()

from katyshop303.settings.postgres_test_runner import IsolatedPostgresRunner  # noqa: E402


class RunnerSafetyChecks(unittest.TestCase):
    def setUp(self):
        self.runner = IsolatedPostgresRunner(verbosity=0)
        self.fixture = None
        with self.runner._connect(self.runner.base_name) as admin:
            self.runner._verify_cluster(admin, self.runner.base_name)
            self.assertIsNone(self.runner._database_record(admin))

    def tearDown(self):
        if self.runner._created_oid is not None:
            self.runner._remove_owned_test_database()
            self.runner._restore_name()
        if self.fixture is not None:
            oid, marker = self.fixture
            with self.runner._connect(self.runner.base_name) as admin:
                self.runner._verify_cluster(admin, self.runner.base_name)
                self.assertEqual(self.runner._database_record(admin), (oid, marker))
                with admin.cursor() as cursor:
                    cursor.execute(sql.SQL('DROP DATABASE {}').format(
                        sql.Identifier(self.runner.test_name)
                    ))

    def test_preexisting_database_is_rejected_and_untouched(self):
        marker = 'f04b-fixture-' + secrets.token_hex(16)
        with self.runner._connect(self.runner.base_name) as admin:
            self.runner._verify_cluster(admin, self.runner.base_name)
            with admin.cursor() as cursor:
                cursor.execute(sql.SQL('CREATE DATABASE {}').format(
                    sql.Identifier(self.runner.test_name)
                ))
                cursor.execute(sql.SQL('COMMENT ON DATABASE {} IS {}').format(
                    sql.Identifier(self.runner.test_name), sql.Literal(marker)
                ))
            self.fixture = self.runner._database_record(admin)
            self.assertEqual(self.fixture[1], marker)
        with self.assertRaisesRegex(RuntimeError, 'ya existe'):
            self.runner.setup_databases()
        with self.runner._connect(self.runner.base_name) as admin:
            self.assertEqual(self.runner._database_record(admin), self.fixture)

    def test_wrong_cluster_identity_is_rejected_before_creation(self):
        with patch.object(settings, 'CLUSTER', Path(r'C:\wrong-pg-cluster')):
            with self.assertRaisesRegex(RuntimeError, 'clúster aislado'):
                self.runner.setup_databases()
        with self.runner._connect(self.runner.base_name) as admin:
            self.assertIsNone(self.runner._database_record(admin))

    def test_migration_failure_cleans_up_and_next_run_succeeds(self):
        observed = []

        def fail_migration(command, *args, **kwargs):
            self.assertEqual(command, 'migrate')
            with self.runner._connect(self.runner.test_name) as test_database:
                self.runner._verify_cluster(test_database, self.runner.test_name)
                with test_database.cursor() as cursor:
                    cursor.execute(
                        "SELECT extversion FROM pg_extension WHERE extname = 'pg_trgm'"
                    )
                    observed.append(cursor.fetchone()[0])
            raise RuntimeError('Fallo sintético después de crear pg_trgm')

        with patch('django.core.management.call_command', side_effect=fail_migration):
            with self.assertRaisesRegex(RuntimeError, 'Fallo sintético'):
                self.runner.setup_databases()
        self.assertEqual(len(observed), 1)
        with self.runner._connect(self.runner.base_name) as admin:
            self.assertIsNone(self.runner._database_record(admin))

        old_config = self.runner.setup_databases()
        self.runner.teardown_databases(old_config)
        with self.runner._connect(self.runner.base_name) as admin:
            self.assertIsNone(self.runner._database_record(admin))

    def test_unknown_database_identity_is_never_deleted(self):
        self.runner._preflight()
        self.runner._create_test_database(verbosity=0, autoclobber=False)
        actual_oid = self.runner._created_oid
        marker = self.runner._run_marker
        with self.runner._connect(self.runner.base_name) as admin:
            with admin.cursor() as cursor:
                cursor.execute(sql.SQL('COMMENT ON DATABASE {} IS {}').format(
                    sql.Identifier(self.runner.test_name),
                    sql.Literal('foreign-marker'),
                ))
        try:
            with self.assertRaisesRegex(RuntimeError, 'cambió de identidad'):
                self.runner._remove_owned_test_database()
        finally:
            with self.runner._connect(self.runner.base_name) as admin:
                with admin.cursor() as cursor:
                    cursor.execute(sql.SQL('COMMENT ON DATABASE {} IS {}').format(
                        sql.Identifier(self.runner.test_name), sql.Literal(marker),
                    ))
        self.runner._created_oid = actual_oid + 1
        try:
            with self.assertRaisesRegex(RuntimeError, 'cambió de identidad'):
                self.runner._remove_owned_test_database()
            with self.runner._connect(self.runner.base_name) as admin:
                self.assertEqual(self.runner._database_record(admin)[0], actual_oid)
        finally:
            self.runner._created_oid = actual_oid


if __name__ == '__main__':
    unittest.main()
