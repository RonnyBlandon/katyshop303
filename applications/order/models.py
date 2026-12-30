from django.db import models
from django.utils.translation import gettext_lazy as _
import uuid
from django.db.models import Q
# import models
from applications.product.models import Product
from applications.user.models import User, Country, State
#import managers
from .managers import OrderManager, OrderAddressManager, OrderItemManager

# Create your models here.

ORDER_STATUS = (('Pending', _('Pending')), ('On hold', _('On hold')), ('Review', _('Review')), ('Shipped', _('Shipped')), ('Cancelled', _('Cancelled')), ('Refunded', _('Refunded')), ('Failed', _('Failed')))
PAYMENT_METHODS = (('Paypal', 'Paypal'), ('Stripe', 'Stripe'))

# Order Models
class Order(models.Model):
    created = models.DateTimeField('Fecha de creación')
    status = models.CharField('Estado', max_length=12, choices=ORDER_STATUS)
    id_user = models.ForeignKey(User, verbose_name='ID del usuario', on_delete=models.CASCADE)
    subtotal = models.DecimalField('Subtotal', max_digits=8, decimal_places=2)
    discount = models.DecimalField('Descuento por puntos', max_digits=8, decimal_places=2, default=0.00)
    total = models.DecimalField('Total', max_digits=8, decimal_places=2)
    points_to_redeem = models.PositiveIntegerField(default=0)
    points_to_earn = models.PositiveIntegerField(default=0)
    payment_method = models.CharField('Metodo de Pago', max_length=20, blank=True, null=True, choices=PAYMENT_METHODS)
    transaction_id = models.CharField('ID Transacción', max_length=50, blank=True, null=True)
    checkout_key = models.UUIDField(null=True, blank=True, unique=True, editable=False)
    notes = models.TextField(blank=True, default='', max_length=1000)
    
    objects = OrderManager()

    def __str__(self):
        return str(self.id) +' '+ str(self.id_user)

    @property
    def payment_attempt(self):
        """Latest attempt for legacy display code; processing always uses an explicit ID."""
        return self.payment_attempts.order_by('-created_at', '-pk').first()


class OrderAddress(models.Model):
    name = models.CharField('Nombre del destinatario', max_length=60)
    country = models.ForeignKey(Country, verbose_name='Pais', on_delete=models.CASCADE)
    state = models.ForeignKey(State, verbose_name='Estado', on_delete=models.CASCADE, blank=True, null=True)
    city = models.CharField('Ciudad', max_length=30)
    # This address_1 is street address
    address_1 = models.CharField('Dirección de calle', max_length=60)
    # This address_2 is apt, suite, unit, building, floor, etc.
    address_2 = models.CharField('Numero de edificio, casa etc.', max_length=60, blank=True, null=True) 
    postal_code = models.CharField('Codigo Postal', max_length=10)
    id_order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='order_address')

    objects = OrderAddressManager()

    class Meta:
        verbose_name_plural = 'Addresses'

    def __str__(self):
        return str(self.id) +' '+ self.city +' '+ str(self.state) +' '+ str(self.country) +' '+ str(self.id_order)


class OrderItem(models.Model):
    id_order = models.ForeignKey(Order, verbose_name='ID del pedido', on_delete=models.CASCADE, related_name='order_items')
    product = models.ForeignKey(Product, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name='order_items')
    product_name = models.CharField(verbose_name='Producto', max_length=100)
    amount = models.IntegerField('Cantidad')
    unit_price = models.DecimalField('Precio unitario', max_digits=8, decimal_places=2)
    subtotal = models.DecimalField('Subtotal', max_digits=8, decimal_places=2)

    objects = OrderItemManager()

    def __str__(self):
        return str(self.id) +' '+ str(self.product_name)


class PaymentAttempt(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name='payment_attempts')
    provider = models.CharField(max_length=10, choices=PAYMENT_METHODS)
    external_order_id = models.CharField(max_length=128, null=True, blank=True)
    transaction_id = models.CharField(max_length=128, null=True, blank=True)
    expected_total = models.DecimalField(max_digits=8, decimal_places=2)
    currency = models.CharField(max_length=3, default='USD')
    status = models.CharField(max_length=12, default='Pending')
    coupon_id = models.CharField(max_length=128, null=True, blank=True)
    checkout_url = models.URLField(max_length=2048, blank=True)
    checkout_expires_at = models.DateTimeField(null=True, blank=True)
    merchant_id = models.CharField(max_length=128, blank=True)
    paypal_invoice_id = models.CharField(max_length=127, null=True, blank=True, unique=True)
    review_reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['provider', 'external_order_id'],
                                    condition=Q(external_order_id__isnull=False),
                                    name='payment_provider_external_unique'),
            models.UniqueConstraint(fields=['provider', 'transaction_id'],
                                    condition=Q(transaction_id__isnull=False),
                                    name='payment_provider_transaction_unique'),
            models.CheckConstraint(condition=Q(expected_total__gte=0),
                                   name='payment_expected_total_nonnegative'),
        ]


class PaymentEvent(models.Model):
    attempt = models.ForeignKey(PaymentAttempt, on_delete=models.PROTECT, related_name='events')
    provider = models.CharField(max_length=10, choices=PAYMENT_METHODS)
    external_event_id = models.CharField(max_length=128, null=True, blank=True)
    result = models.CharField(max_length=20)
    transaction_id = models.CharField(max_length=128, blank=True)
    amount = models.CharField(max_length=64, blank=True)
    currency = models.CharField(max_length=16, blank=True)
    review_reason = models.CharField(max_length=200, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['provider', 'external_event_id'],
                                               name='payment_provider_event_unique')]


class PaymentNotification(models.Model):
    order = models.OneToOneField(Order, on_delete=models.PROTECT, related_name='payment_notification')
    status = models.CharField(max_length=12, default='Pending')
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.CharField(max_length=200, blank=True)
    sending_started_at = models.DateTimeField(null=True, blank=True)


class PaymentOperation(models.Model):
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name='payment_operations')
    attempt = models.ForeignKey(PaymentAttempt, null=True, blank=True,
                                on_delete=models.PROTECT, related_name='operations')
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    action = models.CharField(max_length=40)
    note = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


# Shipping Provider Models
class ShippingCompany(models.Model):
    name = models.CharField('Empresa de envio', max_length=30)
    tracking_link = models.URLField('Enlace para el tracking', max_length=200, blank=True)

    def __str__(self):
        return str(self.id) +' '+ str(self.name)
    

class Tracking(models.Model):
    shipping_company = models.ForeignKey(ShippingCompany, verbose_name='Empresa de envio', on_delete=models.CASCADE)
    id_order = models.ForeignKey(Order, verbose_name='ID Orden', on_delete=models.CASCADE, related_name='order_tracking')
    tracking = models.CharField('Tracking', max_length=50)
    shipping_date = models.DateField('Fecha de envio')
    tracking_link = models.URLField('Enlace del tracking', max_length=200, blank=True)

    def __str__(self):
        return str(self.id) +' '+ str(self.tracking) +' '+str(self.tracking_link)

class PaymentRefund(models.Model):
    """One immutable commercial refund, keyed by its own request and PayPal ID."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    attempt = models.ForeignKey(PaymentAttempt, on_delete=models.PROTECT, related_name='refunds')
    actor = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True)
    amount = models.DecimalField(max_digits=8, decimal_places=2)
    currency = models.CharField(max_length=3, default='USD')
    reason = models.CharField(max_length=255)
    status = models.CharField(max_length=12, default='Requested', db_index=True)
    provider_refund_id = models.CharField(max_length=128, null=True, blank=True, unique=True)
    stock_returns = models.JSONField(default=dict, blank=True)
    points_restored = models.PositiveIntegerField(default=0)
    points_revoked = models.PositiveIntegerField(default=0)
    points_unrecovered = models.PositiveIntegerField(default=0)
    review_note = models.CharField(max_length=255, blank=True)
    customer_mail = models.CharField(max_length=12, default='Pending')
    admin_mail = models.CharField(max_length=12, default='Pending')
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ('created_at', 'pk')
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name='refund_positive_amount')]

    def __str__(self):
        return f'{self.attempt.order_id} / {self.amount} {self.currency} / {self.status}'
