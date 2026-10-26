from django.contrib import admin
from django import forms
from django.db import transaction
from applications.user.functions import create_html_mail
from applications.user.authentication import deliver_account_mail
from applications.user.account import safe_tracking_url
from .payment_service import retry_failed_notification, _notification
# imports models
from .models import (Order, OrderAddress, OrderItem, ShippingCompany, Tracking,
                     PaymentAttempt, PaymentEvent, PaymentNotification, PaymentOperation)
# Register your models here.

class OrderAddresAdmin(admin.StackedInline):
    model = OrderAddress
    extra = 0
    max_num = 1


class OrderItemAdmin(admin.TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False
    readonly_fields = ('product', 'product_name', 'amount', 'unit_price', 'subtotal')

    def has_add_permission(self, request, obj=None):
        return False


class TrackingAdmin(admin.TabularInline):
    model = Tracking
    extra = 0
    max_num = 1


class OrderAdmin(admin.ModelAdmin):
    inlines = [OrderAddresAdmin, OrderItemAdmin, TrackingAdmin]
    list_display = ('id', 'user', 'created', 'status', 'total')
    list_filter = ('status', 'payment_method')
    readonly_fields = ('created', 'status', 'subtotal', 'discount', 'total',
                       'points_to_redeem', 'points_to_earn', 'payment_method',
                       'transaction_id', 'checkout_key')

    def has_add_permission(self, request):
        return False

    def user(self, obj):
        return obj.id_user.name +' '+ obj.id_user.last_name

    def send_order_tracking_email(self, request, queryset):
        sent = 0
        for order in queryset:
            tracking = order.order_tracking.first()
            address = order.order_address.first()
            if tracking is None or address is None:
                self.message_user(request, f'Order {order.pk}: tracking or address unavailable.', level='error')
                continue
            # Send the email
            mail = create_html_mail(
                user_email=order.id_user.email,
                subject=f"Your Katy Shop 303 order is now complete",
                template_name='send_email/customer-order-tracking.html',
                context={
                    'id': order.id, 'created': order.created, 'status': order.status,
                    'tracking': tracking.tracking, 'shipping_date': tracking.shipping_date,
                    'shipping_company': tracking.shipping_company, 'tracking_link': safe_tracking_url(tracking.tracking_link),
                    'items': order.order_items.all, 'subtotal': order.subtotal, 
                    'discount': order.discount, 'payment_method': order.payment_method,
                    'total': order.total, 'name': order.order_address.first().name,
                    'state': order.order_address.first().state, 'country': order.order_address.first().country,
                    'city': order.order_address.first().city, 'address_1': order.order_address.first().address_1,
                    'address_2': order.order_address.first().address_2, 'postal_code': order.order_address.first().postal_code,
                    'user_email': order.id_user.email, 'user_name': order.id_user.name+" "+order.id_user.last_name
                }
            )
            if deliver_account_mail(mail):
                sent += 1
            else:
                self.message_user(request, f'Order {order.pk}: tracking email delivery unavailable.', level='error')

        if sent:
            self.message_user(request, f'Correos del tracking aceptados por el backend: {sent}.')
    
    def resend_order_email(self, request, queryset):
        for order in queryset:
            # Send the email
            mail = create_html_mail(
                user_email=order.id_user.email,
                subject=f"Order #{order.id} on Katy Shop 303",
                template_name='send_email/customer-order.html',
                context={
                    'id': order.id, 'created': order.created,
                    'items': order.order_items.all, 'subtotal': order.subtotal, 
                    'discount': order.discount, 'payment_method': order.payment_method,
                    'total': order.total, 'name': order.order_address.first().name,
                    'state': order.order_address.first().state, 'country': order.order_address.first().country,
                    'city': order.order_address.first().city, 'address_1': order.order_address.first().address_1,
                    'address_2': order.order_address.first().address_2, 'postal_code': order.order_address.first().postal_code,
                    'user_email': order.id_user.email, 'user_name': order.id_user.name+" "+order.id_user.last_name
                }
            )
            mail.send()

        self.message_user(request, "Los correos de las ordenes se han reenviado.")

    send_order_tracking_email.short_description = "Send order tracking by email"
    resend_order_email.short_description = "Resend orders by email"
    actions = [send_order_tracking_email]


class PaymentEventInline(admin.TabularInline):
    model = PaymentEvent
    extra = 0
    can_delete = False
    readonly_fields = ('provider', 'external_event_id', 'result', 'transaction_id',
                       'amount', 'currency', 'review_reason', 'received_at')

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(PaymentEvent)
class PaymentEventAdmin(admin.ModelAdmin):
    list_display = ('received_at', 'order_id', 'attempt', 'provider', 'result',
                    'external_event_id', 'transaction_id', 'amount', 'currency',
                    'review_reason')
    list_filter = ('result', 'provider', 'received_at')
    search_fields = ('attempt__order__id', 'attempt__id', 'external_event_id',
                     'transaction_id')
    readonly_fields = ('attempt', 'provider', 'external_event_id', 'result',
                       'transaction_id', 'amount', 'currency', 'review_reason',
                       'received_at')
    list_select_related = ('attempt',)

    @admin.display(description='Order', ordering='attempt__order_id')
    def order_id(self, obj):
        return obj.attempt.order_id

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class PaymentOperationInline(admin.TabularInline):
    model = PaymentOperation
    extra = 0
    can_delete = False
    readonly_fields = ('actor', 'action', 'note', 'created_at')

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(PaymentAttempt)
class PaymentAttemptAdmin(admin.ModelAdmin):
    list_display = ('id', 'order', 'buyer', 'provider', 'status', 'external_order_id',
                    'transaction_id', 'expected_total', 'currency', 'created_at')
    list_filter = ('status', 'provider', 'created_at')
    search_fields = ('id', 'order__id', 'order__id_user__email',
                     'external_order_id', 'transaction_id')
    readonly_fields = ('id', 'order', 'provider', 'status', 'external_order_id',
                       'transaction_id', 'expected_total', 'currency', 'paypal_invoice_id',
                       'review_reason',
                       'merchant_id', 'created_at', 'checkout_url',
                       'checkout_expires_at', 'coupon_id')
    inlines = (PaymentEventInline, PaymentOperationInline)

    def buyer(self, obj):
        return obj.order.id_user.email

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class PaymentOperationForm(forms.ModelForm):
    attempt = forms.ModelChoiceField(queryset=PaymentAttempt.objects.all(), required=True)
    action = forms.ChoiceField(choices=(
        ('note', 'Review note'),
        ('mail_verified_not_delivered', 'Mail delivery verified absent'),
    ))

    class Meta:
        model = PaymentOperation
        fields = ('attempt', 'action', 'note')


@admin.register(PaymentOperation)
class PaymentOperationAdmin(admin.ModelAdmin):
    form = PaymentOperationForm
    fields = ('attempt', 'action', 'note')
    list_display = ('created_at', 'order', 'attempt', 'actor', 'action', 'note')
    search_fields = ('order__id', 'attempt__id', 'actor__email')

    def save_model(self, request, obj, form, change):
        obj.order_id = obj.attempt.order_id
        obj.actor = request.user
        super().save_model(request, obj, form, change)

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PaymentNotification)
class PaymentNotificationAdmin(admin.ModelAdmin):
    list_display = ('order', 'status', 'attempts', 'sending_started_at', 'last_error')
    list_filter = ('status',)
    readonly_fields = ('order', 'status', 'attempts', 'sending_started_at', 'last_error')
    actions = ('retry_after_verified_absence',)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_recover_permission(self, request):
        return request.user.is_superuser or request.user.has_perm('order.change_paymentnotification')

    @admin.action(permissions=['recover'], description='Retry mail after a recorded delivery check')
    def retry_after_verified_absence(self, request, queryset):
        for selected in queryset:
            with transaction.atomic():
                notification = PaymentNotification.objects.select_for_update().get(pk=selected.pk)
                if notification.status == 'Pending' and notification.attempts == 0:
                    PaymentOperation.objects.create(
                        order_id=notification.order_id, actor=request.user,
                        action='mail_initial_dispatch', note='Initial delivery after interrupted commit.')
                    transaction.on_commit(lambda order_id=notification.order_id: _notification(order_id))
                    continue
                if notification.status not in ('Failed', 'Sending'):
                    continue
                checks = PaymentOperation.objects.filter(
                    order_id=notification.order_id,
                    action='mail_verified_not_delivered',
                )
                if notification.sending_started_at:
                    checks = checks.filter(created_at__gte=notification.sending_started_at)
                check = checks.order_by('-created_at').first()
                if not check or not check.note.strip():
                    self.message_user(request, f'Order {notification.order_id}: record delivery evidence first.',
                                      level='error')
                    continue
                if notification.status == 'Sending':
                    notification.status = 'Failed'
                    notification.save(update_fields=['status'])
                PaymentOperation.objects.create(
                    order_id=notification.order_id, actor=request.user,
                    action='mail_retry_requested',
                    note=f'Delivery check #{check.pk}: {check.note[:200]}')
                retry_failed_notification(notification.order_id, check.pk)

class ShippingCompanyAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'tracking_link')


admin.site.register(Order, OrderAdmin)
admin.site.register(ShippingCompany, ShippingCompanyAdmin)
