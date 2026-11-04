"""Guard Django's disposable test DB on the existing local PostgreSQL server."""

import secrets
from unittest.mock import patch

import psycopg
from psycopg import sql
from django.conf import settings
from django.db import connection
from django.test.runner import DiscoverRunner
from .local_postgres import verify_local_postgres


class IsolatedPostgresRunner(DiscoverRunner):
    test_name = 'test_katyshop303'
    base_name = 'postgres'

    def _validate_names(self):
        if self.test_name != 'test_katyshop303' or self.base_name != 'postgres':
            raise RuntimeError('Nombre de base no autorizado; las bases comerciales están protegidas.')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._created_oid = None
        self._run_marker = None
        self._marker_confirmed = False

    def _connect(self, database):
        self._validate_names()
        config = settings.DATABASES['default']
        if database not in (self.base_name, self.test_name) or set(settings.DATABASES) != {'default'}:
            raise RuntimeError('Destino PostgreSQL de pruebas no autorizado.')
        for effective in (config, connection.settings_dict):
            if (effective.get('ENGINE') != 'django.db.backends.postgresql' or
                    effective.get('HOST') != '127.0.0.1' or str(effective.get('PORT')) != '5432' or
                    effective.get('NAME') not in (self.base_name, self.test_name) or
                    effective.get('TEST', {}).get('MIRROR')):
                raise RuntimeError('Destino PostgreSQL de pruebas no autorizado.')
        return psycopg.connect(
            host=config['HOST'], port=config['PORT'], dbname=database,
            user=config['USER'], password=config['PASSWORD'],
            connect_timeout=3, autocommit=True,
        )

    def _verify_cluster(self, database_connection, expected_database):
        self._validate_names()
        if expected_database not in (self.base_name, self.test_name):
            raise RuntimeError('Nombre de base PostgreSQL no autorizado.')
        verify_local_postgres(database_connection, expected_database, settings.LOCAL_POSTGRES_TEST_USER)

    def _database_record(self, admin_connection):
        with admin_connection.cursor() as cursor:
            cursor.execute(
                "SELECT oid, shobj_description(oid, 'pg_database') "
                "FROM pg_database WHERE datname = %s",
                (self.test_name,),
            )
            return cursor.fetchone()

    def _preflight(self):
        self._validate_names()
        config = settings.DATABASES['default']
        if (
            config['ENGINE'] != 'django.db.backends.postgresql'
            or config['NAME'] != self.base_name
            or config['TEST']['NAME'] != self.test_name
            or config['TEST'].get('TEMPLATE') != 'template0'
            or config['TEST'].get('MIRROR')
            or connection.settings_dict.get('NAME') != self.base_name
            or self.keepdb
            or self.parallel > 1
        ):
            raise RuntimeError('Configuración de pruebas PostgreSQL no autorizada.')
        with self._connect(self.base_name) as admin:
            self._verify_cluster(admin, self.base_name)
            with admin.cursor() as cursor:
                cursor.execute('SELECT rolcreatedb OR rolsuper FROM pg_roles WHERE rolname = current_user')
                if cursor.fetchone() != (True,):
                    raise RuntimeError('El rol local no tiene permiso CREATEDB; no se modifican permisos.')
            if self._database_record(admin):
                raise RuntimeError('La base temporal ya existe; no se sobrescribirá.')

    def _create_test_database(self, verbosity, autoclobber, keepdb=False):
        self._validate_names()
        if keepdb:
            raise RuntimeError('--keepdb no está permitido para la base desechable.')
        marker = 'katyshop303-django-tests-' + secrets.token_hex(16)
        with self._connect(self.base_name) as admin:
            self._verify_cluster(admin, self.base_name)
            if self._database_record(admin):
                raise RuntimeError('La base temporal apareció antes de crearla.')
            with admin.cursor() as cursor:
                # Use Django's standard PostgreSQL CREATE DATABASE operation,
                # without its destructive duplicate-database fallback.
                connection.creation._execute_create_test_db(cursor, {
                    'dbname': connection.ops.quote_name(self.test_name),
                    'suffix': 'WITH TEMPLATE template0',
                }, keepdb=False)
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
        self._validate_names()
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
