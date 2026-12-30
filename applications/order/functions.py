"""Create branded purchase receipts for the buyer and store administrator."""
from email.message import MIMEPart
from smtplib import SMTPException

from django.conf import settings
from django.urls import reverse
from django.utils.translation import get_language

from applications.user.functions import create_html_mail
from katyshop303.settings.base import get_secret


def _attach_receipt_logo(mail):
    logo = MIMEPart()
    logo.set_content((settings.BASE_DIR / 'static' / 'img' / 'logo.png').read_bytes(),
                     maintype='image', subtype='png', disposition='inline', cid='<katyshop-logo>')
    mail.attach(logo)


def order_receipt(order, *, admin=False):
    address = order.order_address.first()
    if address is None:
        raise ValueError('Order shipping address unavailable.')
    spanish = (get_language() or 'en').startswith('es')
    locale = {
        'order': 'Pedido', 'method': 'Método de pago', 'items': 'Productos',
        'quantity': 'Cantidad', 'subtotal': 'Subtotal', 'discount': 'Descuento',
        'total': 'Total pagado', 'points': 'puntos ganados', 'shipping': 'Dirección de envío',
        'notes': 'Comentarios del pedido', 'customer': 'Cliente', 'reference': 'Referencia de pago',
        'footer': 'Comprobante de pago. No constituye una factura fiscal.',
        'help': '¿Necesitas ayuda?', 'contact': 'Contáctanos',
    } if spanish else {
        'order': 'Order', 'method': 'Payment method', 'items': 'Items',
        'quantity': 'Quantity', 'subtotal': 'Subtotal', 'discount': 'Discount',
        'total': 'Total paid', 'points': 'points earned', 'shipping': 'Shipping address',
        'notes': 'Order notes', 'customer': 'Customer', 'reference': 'Payment reference',
        'footer': 'Payment receipt. This is not a tax invoice.',
        'help': 'Need help?', 'contact': 'Contact us',
    }
    origin = ('http://localhost:8001' if settings.SETTINGS_MODULE == 'katyshop303.settings.dev'
              else 'https://katyshop303.com')
    heading = (('Nuevo pedido pagado' if admin else '¡Gracias por tu compra!') if spanish else
               ('New paid order' if admin else 'Thank you for your purchase!'))
    introduction = (
        ('Se recibió un nuevo pedido. Revisa los detalles para preparar el envío.' if admin
         else 'Confirmamos tu pago. Estamos preparando tu pedido.') if spanish else
        ('A new order has been paid. Review its details to prepare shipment.' if admin
         else 'Your payment is confirmed. Your order is awaiting processing.')
    )
    path = (reverse('admin:order_order_change', args=[order.pk]) if admin
            else reverse('user_app:order_details', args=[order.pk]))
    context = {
        'spanish': spanish, 'is_admin': admin, 'labels': locale,
        'heading': heading, 'introduction': introduction,
        'badge': 'PAGO CONFIRMADO' if spanish else 'PAYMENT CONFIRMED',
        'button': ('Gestionar pedido' if admin else 'Ver mi pedido') if spanish else ('Manage order' if admin else 'View my order'),
        'id': order.pk, 'created': order.created, 'items': order.order_items.all(),
        'subtotal': order.subtotal, 'discount': order.discount, 'total': order.total,
        'points_to_earn': order.points_to_earn, 'payment_method': 'PayPal' if order.payment_method == 'Paypal' else order.payment_method,
        'transaction_id': order.transaction_id, 'notes': order.notes,
        'name': address.name, 'state': address.state, 'country': address.country,
        'city': address.city, 'address_1': address.address_1,
        'address_2': address.address_2, 'postal_code': address.postal_code,
        'user_email': order.id_user.email, 'user_name': f'{order.id_user.name} {order.id_user.last_name}',
        'absolute_url': origin + path, 'contact_url': origin + reverse('home_app:contact'),
    }
    subject = (f'[Katy Shop 303]: New order #{order.pk}' if admin else f'Order #{order.pk} on Katy Shop 303')
    if spanish:
        subject = f'KatyShop303 · {"Nuevo pedido pagado" if admin else "Comprobante de pago"} #{order.pk}'
    mail = create_html_mail(
        user_email=get_secret('EMAIL') if admin else order.id_user.email,
        source_email=order.id_user.email, subject=subject,
        template_name='send_email/admin-order.html' if admin else 'send_email/customer-order.html',
        context=context,
    )
    lines = [heading, introduction, f"{locale['order']} #{order.pk}", "",
             *[f"{item.product_name} | {locale['quantity']}: {item.amount} | {item.subtotal:.2f} USD"
               for item in context['items']],
             f"{locale['subtotal']}: {order.subtotal:.2f} USD",
             f"{locale['discount']}: {order.discount:.2f} USD",
             f"{locale['total']}: {order.total:.2f} USD",
             f"{locale['method']}: {context['payment_method']}", "",
             locale['shipping'] + ':', address.name, address.address_1]
    if address.address_2:
        lines.append(address.address_2)
    lines.append(f"{address.city}, {address.state or ''} {address.country} {address.postal_code}")
    if order.notes:
        lines.extend(("", locale['notes'] + ':', order.notes))
    if admin:
        lines.extend(("", f"{locale['customer']}: {context['user_name']} ({context['user_email']})"))
    if order.transaction_id:
        lines.append(f"{locale['reference']}: {order.transaction_id}")
    if order.points_to_earn:
        lines.append(f"+{order.points_to_earn} {locale['points']}")
    lines.extend(("", context['absolute_url'], locale['footer'], context['contact_url']))
    mail.body = '\n'.join(lines)
    _attach_receipt_logo(mail)
    if admin:
        mail.local_test_kind = 'order_admin'
        mail.local_test_order_id = order.pk
    return mail


def send_order_to_user(order):
    if order_receipt(order).send() != 1:
        raise SMTPException('Customer email was not accepted by the backend.')
    if order_receipt(order, admin=True).send() != 1:
        raise SMTPException('Administrator email was not accepted by the backend.')

def refund_receipt(refund, *, admin=False):
    order = refund.attempt.order
    spanish = (get_language() or 'en').startswith('es')
    origin = 'http://localhost:8001' if settings.SETTINGS_MODULE == 'katyshop303.settings.dev' else 'https://katyshop303.com'
    path = (reverse('admin:order_order_refund', args=[order.pk]) if admin
            else reverse('user_app:order_details', args=[order.pk]))
    heading = ('Reembolso confirmado' if spanish else 'Refund confirmed')
    subject = f'KatyShop303 — {heading} #{order.pk}'
    context = {
        'spanish': spanish, 'heading': heading, 'refund': refund, 'order': order,
        'is_admin': admin, 'absolute_url': origin + path,
        'contact_url': origin + reverse('home_app:contact'),
    }
    mail = create_html_mail(user_email=get_secret('EMAIL') if admin else order.id_user.email,
        source_email=order.id_user.email, subject=subject,
        template_name='send_email/refund-receipt.html', context=context)
    mail.body = '\n'.join([
        heading, f'#{order.pk}', f'{refund.amount:.2f} {refund.currency}',
        ('Motivo: ' if spanish else 'Reason: ') + refund.reason,
        ('Referencia PayPal: ' if spanish else 'PayPal reference: ') + refund.provider_refund_id,
        ('Puntos devueltos: ' if spanish else 'Points restored: ') + str(refund.points_restored),
        ('Puntos descontados: ' if spanish else 'Points reversed: ') + str(refund.points_revoked),
        context['absolute_url'], context['contact_url'],
    ])
    _attach_receipt_logo(mail)
    if admin:
        mail.local_test_kind = 'order_admin'
        mail.local_test_order_id = order.pk
    return mail
