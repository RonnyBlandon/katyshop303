"""Read only existing local DB credentials, without loading provider secrets."""

import json
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


def local_postgres_credentials():
    path = Path(__file__).resolve().parents[2] / 'secret.json'
    with path.open(encoding='utf-8') as source:
        values = json.load(source)
    names = ('DB_NAME', 'USER', 'PASSWORD', 'HOST', 'PORT')
    if (not isinstance(values, dict) or any(
            not isinstance(values.get(name), str) or not values[name].strip() for name in names) or
            values['DB_NAME'] not in {'katyshop303_local', 'katyshop303_migracion'} or
            values['HOST'] not in {'localhost', '127.0.0.1'} or values['PORT'] != '5432'):
        raise ImproperlyConfigured('Se requieren las credenciales PostgreSQL locales existentes en 5432.')
    return {'HOST': '127.0.0.1', 'PORT': '5432', 'USER': values['USER'],
            'PASSWORD': values['PASSWORD']}


def verify_local_postgres(database_connection, database, user):
    with database_connection.cursor() as cursor:
        cursor.execute("SELECT current_setting('server_version_num'), host(inet_server_addr()), "
                       "inet_server_port(), current_database(), current_user")
        identity = cursor.fetchone()
    if identity != ('180006', '127.0.0.1', 5432, database, user):
        raise RuntimeError('La conexión no identifica el servidor local PostgreSQL 18.6 en 5432 y su destino.')
