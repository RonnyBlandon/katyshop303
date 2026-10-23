"""Create and remove only this run's isolated PostgreSQL test database."""

import ipaddress
import secrets
from pathlib import Path
from unittest.mock import patch

import psycopg
from psycopg import sql
from django.conf import settings
from django.db import connection
from django.test.runner import DiscoverRunner


class IsolatedPostgresRunner(DiscoverRunner):
    test_name = 'test_katyshop303_f04'
    base_name = 'katyshop303_f04'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._created_oid = None
        self._run_marker = None
        self._marker_confirmed = False

    def _connect(self, database):
        config = settings.DATABASES['default']
        return psycopg.connect(
            host=config['HOST'], port=config['PORT'], dbname=database,
            user=config['USER'], password=config['PASSWORD'],
            connect_timeout=3, autocommit=True,
        )

    def _verify_cluster(self, database_connection, expected_database):
        with database_connection.cursor() as cursor:
            cursor.execute(
                "SELECT current_setting('server_version'), "
                "current_setting('data_directory'), "
                "current_setting('listen_addresses'), "
                "inet_server_addr()::text, inet_server_port(), "
                "current_database(), current_user"
            )
            version, directory, listeners, address, port, name, user = cursor.fetchone()
        if (
            version != '18.6'
            or Path(directory).resolve() != settings.CLUSTER.resolve()
            or listeners != '127.0.0.1'
            or ipaddress.ip_interface(address).ip != ipaddress.ip_address('127.0.0.1')
            or port != 55432
            or name != expected_database
            or user != 'katyshop303_owner'
        ):
            raise RuntimeError('La conexión no pertenece al clúster aislado esperado.')

    def _database_record(self, admin_connection):
        with admin_connection.cursor() as cursor:
            cursor.execute(
                "SELECT oid, shobj_description(oid, 'pg_database') "
                "FROM pg_database WHERE datname = %s",
                (self.test_name,),
            )
            return cursor.fetchone()

    def _preflight(self):
        config = settings.DATABASES['default']
        if (
            config['ENGINE'] != 'django.db.backends.postgresql'
            or config['NAME'] != self.base_name
            or config['TEST']['NAME'] != self.test_name
            or self.keepdb
            or self.parallel > 1
        ):
            raise RuntimeError('Configuración de pruebas PostgreSQL no autorizada.')
        with self._connect(self.base_name) as admin:
            self._verify_cluster(admin, self.base_name)
            if self._database_record(admin):
                raise RuntimeError('La base temporal ya existe; no se sobrescribirá.')

    def _create_test_database(self, verbosity, autoclobber, keepdb=False):
        if keepdb:
            raise RuntimeError('--keepdb no está permitido en el clúster aislado.')
        marker = 'katyshop303-f04-' + secrets.token_hex(16)
        with self._connect(self.base_name) as admin:
            self._verify_cluster(admin, self.base_name)
            if self._database_record(admin):
                raise RuntimeError('La base temporal apareció antes de crearla.')
            with admin.cursor() as cursor:
                cursor.execute(sql.SQL('CREATE DATABASE {}').format(
                    sql.Identifier(self.test_name)
                ))
            record = self._database_record(admin)
            if record is None or record[1] is not None:
                raise RuntimeError('No se pudo acreditar la creación de la base temporal.')
            self._created_oid, self._run_marker = record[0], marker
            with admin.cursor() as cursor:
                cursor.execute(sql.SQL('COMMENT ON DATABASE {} IS {}').format(
                    sql.Identifier(self.test_name), sql.Literal(marker)
                ))
            record = self._database_record(admin)
            if record != (self._created_oid, marker):
                raise RuntimeError('No se pudo acreditar la creación de la base temporal.')
            self._marker_confirmed = True

        # Django calls this hook before create_test_db() runs migrate.
        with self._connect(self.test_name) as test_database:
            self._verify_cluster(test_database, self.test_name)
            with test_database.cursor() as cursor:
                cursor.execute('CREATE EXTENSION pg_trgm')
                cursor.execute("SELECT extversion FROM pg_extension WHERE extname = 'pg_trgm'")
                if cursor.fetchone() is None:
                    raise RuntimeError('pg_trgm no quedó disponible antes de migrar.')
        return self.test_name

    def _restore_name(self):
        settings.DATABASES['default']['NAME'] = self.base_name
        connection.settings_dict['NAME'] = self.base_name

    def _remove_owned_test_database(self):
        if self._created_oid is None or self._run_marker is None:
            return
        connection.close()
        connection.close_pool()
        with self._connect(self.base_name) as admin:
            self._verify_cluster(admin, self.base_name)
            expected_marker = self._run_marker if self._marker_confirmed else None
            if self._database_record(admin) != (self._created_oid, expected_marker):
                raise RuntimeError('La base temporal cambió de identidad; no se eliminará.')
            with admin.cursor() as cursor:
                cursor.execute(sql.SQL('DROP DATABASE {}').format(
                    sql.Identifier(self.test_name)
                ))
            if self._database_record(admin) is not None:
                raise RuntimeError('La base temporal no se eliminó.')
        self._created_oid = None
        self._run_marker = None
        self._marker_confirmed = False

    def setup_databases(self, **kwargs):
        self._preflight()
        try:
            with patch.object(connection.creation, '_create_test_db',
                              self._create_test_database):
                return super().setup_databases(**kwargs)
        except BaseException:
            try:
                self._remove_owned_test_database()
            finally:
                self._restore_name()
            raise

    def teardown_databases(self, old_config, **kwargs):
        try:
            self._remove_owned_test_database()
        finally:
            self._restore_name()
