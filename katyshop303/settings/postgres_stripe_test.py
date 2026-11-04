"""Retired F-04 Stripe rehearsal; no cluster, credentials or provider is opened."""

from django.core.exceptions import ImproperlyConfigured

raise ImproperlyConfigured(
    'Configuración retirada: use postgres_test en 5432 con proveedores simulados. '
    'La tienda local solo habilita PayPal Sandbox mediante settings.dev.')
