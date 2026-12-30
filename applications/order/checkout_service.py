from decimal import Decimal

from django.core.exceptions import ValidationError
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from applications.cart.integrity import apply_discount, available_limit
from applications.cart.models import Cart, CartItem
from applications.points.models import PointsSetting, UserPoint
from applications.product.models import Product
from applications.user.models import Country, State
from applications.user.models import User
from .models import Order, OrderAddress, OrderItem, PaymentAttempt, PAYMENT_METHODS


def _verify_existing_checkout(order, shipment, payment_method, country, state, user):
    """Accept only an exact repeat of the persisted commercial snapshot."""
    if order.payment_method != payment_method or order.notes != (shipment.get('additional_info') or '').strip():
        raise ValidationError('Checkout details changed. Use the order payment flow.')
    addresses = list(order.order_address.all()[:2])
    expected_address = (f"{shipment['name']} {shipment['last_name']}", country.pk,
                        state.pk if state else None, shipment['city'],
                        shipment['address_1'], shipment.get('address_2') or '',
                        shipment['postal_code'])
    if len(addresses) != 1 or (
            addresses[0].name, addresses[0].country_id, addresses[0].state_id,
            addresses[0].city, addresses[0].address_1,
            addresses[0].address_2 or '', addresses[0].postal_code) != expected_address:
        raise ValidationError('Checkout details changed. Use the order payment flow.')
    carts = list(Cart.objects.select_for_update().filter(id_user=user).order_by('pk')[:2])
    if len(carts) != 1:
        raise ValidationError('Cart changed. Reload checkout before paying.')
    cart = carts[0]
    cart_items = list(CartItem.objects.filter(id_cart=cart).order_by('product_id', 'pk'))
    original_items = list(order.order_items.order_by('product_id', 'pk'))
    # Fulfillment removes purchased items; a lost response after payment is safe to replay.
    fulfilled_empty = order.status in ('On hold', 'Shipped', 'Refunded') and not cart_items
    if not fulfilled_empty:
        if len(cart_items) != len(original_items):
            raise ValidationError('Cart changed. Reload checkout before paying.')
        products = Product.objects.select_for_update().in_bulk(
            sorted(item.product_id for item in cart_items))
        for current, original in zip(cart_items, original_items):
            product = products.get(current.product_id)
            if (product is None or original.product_id != current.product_id or
                    original.amount != current.amount or current.amount <= 0 or
                    original.unit_price != product.price or
                    original.subtotal != product.price * current.amount or
                    current.subtotal != original.subtotal):
                raise ValidationError('Cart changed. Reload checkout before paying.')
        if (cart.points_to_redeem != order.points_to_redeem or
                cart.subtotal != order.subtotal or cart.discount != order.discount or
                cart.total != order.total):
            raise ValidationError('Cart totals changed. Reload checkout before paying.')
    elif cart.points_to_redeem or cart.discount or cart.subtotal or cart.total:
        raise ValidationError('Cart changed. Reload checkout before paying.')
    attempts = list(order.payment_attempts.order_by('created_at', 'pk')[:1])
    if (not attempts or attempts[0].expected_total != order.total or
            attempts[0].currency != 'USD' or
            sum((item.subtotal for item in original_items), Decimal('0.00')) != order.subtotal or
            order.subtotal - order.discount != order.total):
        raise ValidationError('Order totals need review before payment.')


def prepare_order(user, shipment, payment_method, checkout_key=None):
    """Create a consistent pending snapshot; provider calls happen after commit."""
    if payment_method == 'Stripe' and getattr(settings, 'STRIPE_RETIRED', True):
        raise ValidationError('Stripe is no longer an available payment method.')
    if not user.is_authenticated or not user.is_active:
        raise ValidationError('A valid buyer is required.')
    if settings.SETTINGS_MODULE == 'katyshop303.settings.dev':
        from katyshop303.local_commercial import (TEST_EMAIL, local_payment_enabled,
                                                 require_local_commercial_database)
        if not local_payment_enabled(payment_method) or user.email != TEST_EMAIL:
            raise ValidationError('Local checkout requires the authorized Sandbox test buyer.')
        require_local_commercial_database()
    if payment_method not in dict(PAYMENT_METHODS):
        raise ValidationError('Payment method is unavailable.')
    country = Country.objects.filter(name=shipment.get('country')).first()
    if country is None:
        raise ValidationError('Shipping country is invalid.')
    state_name = shipment.get('state')
    state = State.objects.filter(name=state_name, country=country).first() if state_name else None
    if country.name == 'United States' and state is None:
        raise ValidationError('Shipping state is invalid.')
    for field in ('name', 'last_name', 'city', 'address_1', 'postal_code'):
        if not str(shipment.get(field) or '').strip():
            raise ValidationError('Shipping address is incomplete.')
    if len(f"{shipment['name']} {shipment['last_name']}") > OrderAddress._meta.get_field('name').max_length:
        raise ValidationError('Shipping recipient name is too long.')

    notes = (shipment.get('additional_info') or '').strip()
    if len(notes) > 1000:
        raise ValidationError('Order notes must contain at most 1000 characters.')
    with transaction.atomic():
        User.objects.select_for_update().get(pk=user.pk)
        if checkout_key is not None:
            previous = Order.objects.select_for_update().filter(checkout_key=checkout_key).first()
            if previous:
                if previous.id_user_id != user.pk:
                    raise ValidationError('Checkout identity belongs to another buyer.')
                _verify_existing_checkout(previous, shipment, payment_method, country, state, user)
                return previous
        carts = list(Cart.objects.select_for_update().filter(id_user=user).order_by('pk')[:2])
        if len(carts) > 1:
            raise ValidationError('Cart needs review.')
        cart = carts[0] if carts else None
        if cart is None:
            raise ValidationError('Cart is unavailable.')
        items = list(CartItem.objects.filter(id_cart=cart).order_by('product_id', 'pk'))
        if not items:
            raise ValidationError('Cart is empty.')
        ids = [item.product_id for item in items]
        if len(ids) != len(set(ids)):
            raise ValidationError('Cart contains duplicate products.')
        products = Product.objects.select_for_update().in_bulk(sorted(ids))
        subtotal = Decimal('0.00')
        for item in items:
            product = products.get(item.product_id)
            if product is None or item.amount <= 0 or item.amount > available_limit(product):
                raise ValidationError('Cart contains an unavailable quantity.')
            item.subtotal = product.price * item.amount
            item.save(update_fields=['subtotal'])
            subtotal += item.subtotal
        if subtotal > Decimal('999999.99'):
            raise ValidationError('Cart amount exceeds supported total.')
        requested = cart.points_to_redeem
        if requested:
            settings_rows = list(PointsSetting.objects.order_by('pk')[:2])
            setting = settings_rows[0] if len(settings_rows) == 1 else None
            balance = UserPoint.objects.select_for_update().filter(id_user=user).first()
            if not setting or setting.redemption_rate <= 0 or not balance or requested > balance.points:
                raise ValidationError('Requested points are unavailable.')
        apply_discount(cart, requested_points=requested)
        if cart.subtotal != subtotal or cart.discount < 0 or cart.discount > subtotal or cart.total < 0:
            raise ValidationError('Cart totals are invalid.')
        if cart.total <= 0:
            raise ValidationError('Payment total must be positive.')
        settings_rows = list(PointsSetting.objects.order_by('pk')[:2])
        earning_rate = settings_rows[0].earning_points_rate if len(settings_rows) == 1 else 0
        if earning_rate < 0:
            raise ValidationError('Points configuration is invalid.')
        points_to_earn = round(cart.total * earning_rate)
        if points_to_earn > 2147483647:
            raise ValidationError('Points amount exceeds supported balance.')
        order = Order.objects.create(
            created=timezone.now(), status='Pending', id_user=user,
            subtotal=cart.subtotal, discount=cart.discount, total=cart.total,
            points_to_redeem=cart.points_to_redeem,
            points_to_earn=points_to_earn,
            payment_method=payment_method,
            checkout_key=checkout_key, notes=notes,
        )
        OrderAddress.objects.create(
            name=f"{shipment['name']} {shipment['last_name']}",
            country=country, state=state, city=shipment['city'],
            address_1=shipment['address_1'], address_2=shipment.get('address_2') or '',
            postal_code=shipment['postal_code'], id_order=order,
        )
        OrderItem.objects.bulk_create([
            OrderItem(id_order=order, product=products[item.product_id],
                      product_name=products[item.product_id].name, amount=item.amount,
                      unit_price=products[item.product_id].price, subtotal=item.subtotal)
            for item in items
        ])
        PaymentAttempt.objects.create(order=order, provider=payment_method,
                                      expected_total=order.total, currency='USD')
    return order
