"""Retired F-04 operational settings; historical reports remain in docs."""

from django.core.exceptions import ImproperlyConfigured

raise ImproperlyConfigured(
    'Configuración retirada: use settings.dev con katyshop303_local en 5432 para PayPal Sandbox; '
    'use postgres_test para regresiones sintéticas. No se abre ningún clúster adicional.')
