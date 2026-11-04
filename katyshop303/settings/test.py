"""Retired SQLite settings: all database suites require local PostgreSQL."""

from django.core.exceptions import ImproperlyConfigured

raise ImproperlyConfigured(
    'Configuración retirada: use katyshop303.settings.postgres_test en 127.0.0.1:5432. '
    'SQLite no está autorizado para las suites actuales.')
