"""Run separately on the existing local PostgreSQL 5432, never commercial DBs."""

import secrets
import unittest
from unittest.mock import MagicMock, patch

import django
from django.conf import settings
from django.db import connection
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
                cursor.execute(sql.SQL('CREATE DATABASE {} WITH TEMPLATE template0').format(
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
        with patch('katyshop303.settings.postgres_test_runner.verify_local_postgres',
                   side_effect=RuntimeError('servidor local incorrecto')):
            with self.assertRaisesRegex(RuntimeError, 'servidor local'):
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

    def test_protected_and_unexpected_names_rejected_before_connection_or_cleanup(self):
        for name in ('katyshop303_local', 'katyshop303_migracion', 'unexpected_database'):
            for field in ('test_name', 'base_name'):
                with self.subTest(name=name, field=field), patch.object(self.runner, field, name), patch(
                        'psycopg.connect', side_effect=AssertionError('No connection permitted')):
                    with self.assertRaisesRegex(RuntimeError, 'Nombre de base'):
                        self.runner.setup_databases()
                    with self.assertRaisesRegex(RuntimeError, 'Nombre de base'):
                        self.runner._remove_owned_test_database()
            for key in ('NAME',):
                with patch.dict(settings.DATABASES['default'], {key: name}), patch(
                        'psycopg.connect', side_effect=AssertionError('No connection permitted')):
                    with self.assertRaisesRegex(RuntimeError, 'no autorizada'):
                        self.runner.setup_databases()
            with patch.dict(settings.DATABASES['default']['TEST'], NAME=name), patch(
                    'psycopg.connect', side_effect=AssertionError('No connection permitted')):
                with self.assertRaisesRegex(RuntimeError, 'no autorizada'):
                    self.runner.setup_databases()

    def test_keepdb_parallel_wrong_host_port_and_template_fail_before_connecting(self):
        for option, value in (('keepdb', True), ('parallel', 2)):
            with patch.object(self.runner, option, value), patch('psycopg.connect') as connect:
                with self.assertRaises(RuntimeError):
                    self.runner.setup_databases()
                connect.assert_not_called()
        for field, value in (('HOST', 'remote.invalid'), ('PORT', '5433')):
            with patch.dict(settings.DATABASES['default'], {field: value}), patch('psycopg.connect') as connect:
                with self.assertRaises(RuntimeError):
                    self.runner.setup_databases()
                connect.assert_not_called()
        for template in ('katyshop303_local', 'katyshop303_migracion', 'template1'):
            with patch.dict(settings.DATABASES['default']['TEST'], TEMPLATE=template), patch('psycopg.connect') as connect:
                with self.assertRaises(RuntimeError):
                    self.runner.setup_databases()
                connect.assert_not_called()
        with patch.dict(settings.DATABASES['default']['TEST'], MIRROR='default'), patch('psycopg.connect') as connect:
            with self.assertRaises(RuntimeError):
                self.runner.setup_databases()
            connect.assert_not_called()
        with patch.dict(settings.DATABASES, other={'NAME': 'katyshop303_local'}), patch('psycopg.connect') as connect:
            with self.assertRaises(RuntimeError):
                self.runner.setup_databases()
            connect.assert_not_called()

    def test_actual_server_identity_rejects_each_wrong_destination(self):
        from katyshop303.settings.local_postgres import verify_local_postgres
        expected = ('180006', '127.0.0.1', 5432, 'postgres', settings.LOCAL_POSTGRES_TEST_USER)
        for index, wrong in enumerate(('150003', '192.0.2.1', 5433, 'katyshop303_local', 'wrong-role')):
            identity = list(expected); identity[index] = wrong
            server = MagicMock()
            server.cursor.return_value.__enter__.return_value.fetchone.return_value = tuple(identity)
            with self.assertRaisesRegex(RuntimeError, 'servidor local'):
                verify_local_postgres(server, 'postgres', expected[-1])

    def test_new_database_is_empty_and_created_from_template0(self):
        self.runner._preflight()
        with patch.object(connection.creation, '_execute_create_test_db',
                          wraps=connection.creation._execute_create_test_db) as create:
            self.runner._create_test_database(verbosity=0, autoclobber=False)
        self.assertEqual(create.call_args.args[1]['suffix'], 'WITH TEMPLATE template0')
        with self.runner._connect(self.runner.test_name) as database:
            self.runner._verify_cluster(database, self.runner.test_name)
            with database.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")
                self.assertEqual(cursor.fetchone(), (0,))

    def test_missing_createdb_permission_fails_without_creating_or_changing_roles(self):
        server = MagicMock()
        server.cursor.return_value.__enter__.return_value.fetchone.return_value = (False,)
        with patch.object(self.runner, '_connect') as connect, patch.object(self.runner, '_verify_cluster'):
            connect.return_value.__enter__.return_value = server
            with self.assertRaisesRegex(RuntimeError, 'permiso CREATEDB'):
                self.runner.setup_databases()
        statements = [call.args[0] for call in server.cursor.return_value.__enter__.return_value.execute.call_args_list]
        self.assertEqual(statements, ['SELECT rolcreatedb OR rolsuper FROM pg_roles WHERE rolname = current_user'])


if __name__ == '__main__':
    unittest.main()
