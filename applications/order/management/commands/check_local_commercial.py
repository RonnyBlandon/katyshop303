"""Read-only preflight, with separate explicit provider/email probes."""

from uuid import uuid4

from django.conf import settings
from django.core.mail import EmailMessage
from django.core.management.base import BaseCommand, CommandError
from django.db.migrations.executor import MigrationExecutor
from django.db import connection

from applications.cart.integrity import available_limit
from applications.product.models import Product
from applications.user.models import User
from katyshop303.local_commercial import TEST_EMAIL, require_local_commercial_database


class Command(BaseCommand):
    help = 'Comprueba la copia local; --paypal-auth y --send-email contactan proveedores explícitamente.'

    def add_arguments(self, parser):
        parser.add_argument('--paypal-auth', action='store_true')
        parser.add_argument('--send-email', action='store_true')

    def handle(self, *args, **options):
        try:
            require_local_commercial_database()
            executor = MigrationExecutor(connection)
            if executor.migration_plan(executor.loader.graph.leaf_nodes()):
                raise CommandError('Hay migraciones pendientes; no se aplican automáticamente.')
            self.stdout.write('Identidad verificada: PostgreSQL 18.6 / katyshop303_local / 127.0.0.1:5432.')
            users = User.objects.filter(email=TEST_EMAIL)
            self.stdout.write(f'Cuenta autorizada: {users.count()}; activa: {users.filter(is_active=True).exists()}.')
            products = list(Product.objects.all())
            self.stdout.write(f'Productos: {len(products)}; disponibles: {sum(available_limit(p) > 0 for p in products)}.')
            self.stdout.write(f'PayPal Sandbox: {getattr(settings, "LOCAL_PAYPAL_SANDBOX_ENABLED", False)}; '
                              f'Stripe Test: {getattr(settings, "LOCAL_STRIPE_TEST_ENABLED", False)}; '
                              f'SMTP protegido: {getattr(settings, "LOCAL_TEST_SMTP_ENABLED", False)}.')
            if options['paypal_auth']:
                from applications.order.paypal import Paypal
                Paypal()._token()
                self.stdout.write('PayPal Sandbox OAuth: aceptado. No se creó ni capturó una orden.')
            if options['send_email']:
                if getattr(settings, 'LOCAL_TEST_SMTP_ENABLED', False) is not True:
                    raise CommandError('Active SMTP de prueba explícitamente antes de enviar.')
                marker = uuid4().hex[:12]
                message = EmailMessage(
                    subject=f'KatyShop303 prueba SMTP local [{marker}]',
                    body='Mensaje sintético de diagnóstico. No contiene datos de clientes ni pedidos.\n'
                         f'Código de comprobación: {marker}\n'
                         'Compruebe recepción en Gmail y spam; aceptación SMTP no acredita recepción.',
                    from_email=settings.MAILERS['default']['OPTIONS']['username'], to=[TEST_EMAIL])
                message.local_test_source_email = TEST_EMAIL
                if message.send() != 1:
                    raise CommandError('El backend no confirmó aceptación SMTP.')
                self.stdout.write(f'Gmail SMTP: mensaje aceptado [{marker}]. Recepción pendiente de comprobar en el buzón.')
        except CommandError:
            raise
        except Exception as error:
            # Provider exceptions can contain tokens/SMTP replies. Print category only.
            raise CommandError(f'Comprobación interrumpida ({type(error).__name__}); no se muestran detalles privados.') from None
