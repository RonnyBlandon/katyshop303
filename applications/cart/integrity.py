"""Server-owned cart quantities and monetary calculations."""

import json
from decimal import Decimal, ROUND_DOWN, ROUND_UP

from django.core.exceptions import ValidationError
from django.db import transaction

from applications.cart.models import Cart, CartItem
from applications.points.models import PointsSetting, UserPoint
from applications.product.models import Product
from applications.user.models import User

CENT = Decimal('0.01')
ZERO = Decimal('0.00')
MINIMUM_TOTAL_WITH_DISCOUNT = Decimal('5.00')


def available_limit(product):
    if not product.active or not product.stock or product.price < 0:
        return 0
    if product.amount_stock is None:
        return 10
    return max(0, product.amount_stock)


def positive_quantity(value):
    try:
        quantity = int(value)
    except (TypeError, ValueError, OverflowError):
        raise ValidationError('Quantity must be a positive integer.') from None
    if str(value).strip() != str(quantity) or quantity <= 0:
        raise ValidationError('Quantity must be a positive integer.')
    return quantity


def validated_guest_items(raw_cookie):
    """Ignore all client prices and totals; discard invalid cookie entries."""
    try:
        payload = json.loads(raw_cookie or '{}')
        entries = payload.get('cart_items', {})
        if not isinstance(entries, dict) or len(entries) > 100:
            return {}
    except (TypeError, ValueError, AttributeError):
        return {}
    ids = []
    for key in entries:
        if not str(key).isdecimal() or len(str(key)) > 18:
            continue
        identifier = int(key)
        if identifier > 0:
            ids.append(identifier)
    products = Product.objects.in_bulk(ids)
    result = {}
    for key, value in entries.items():
        if not str(key).isdecimal() or len(str(key)) > 18 or not isinstance(value, dict):
            continue
        product = products.get(int(key))
        if product is None or available_limit(product) == 0:
            continue
        try:
            quantity = positive_quantity(value.get('amount'))
        except ValidationError:
            continue
        result[product.pk] = (product, min(quantity, available_limit(product)))
    return result


def guest_payload(items):
    entries = {str(pk): {'amount': quantity} for pk, (_, quantity) in items.items()}
    subtotal = sum((product.price * quantity for product, quantity in items.values()), ZERO)
    return json.dumps({'cart_items': entries, 'subtotal': str(subtotal), 'total': str(subtotal)})


def apply_discount(cart, requested_points=None, *, lock_points=False):
    """Reprice an authenticated cart and cap a requested redemption."""
    items = list(cart.cart_items.select_related('product'))
    subtotal = ZERO
    for item in items:
        if item.amount <= 0 or available_limit(item.product) == 0:
            continue
        current = item.product.price * item.amount
        if item.subtotal != current:
            item.subtotal = current
            item.save(update_fields=['subtotal'])
        subtotal += current
    cart.subtotal = subtotal
    points = cart.points_to_redeem if requested_points is None else requested_points
    cart.discount = ZERO
    cart.points_to_redeem = 0
    if points > 0 and subtotal > MINIMUM_TOTAL_WITH_DISCOUNT:
        settings_rows = list(PointsSetting.objects.order_by('pk')[:2])
        settings = settings_rows[0] if len(settings_rows) == 1 else None
        balance_query = UserPoint.objects
        if lock_points:
            balance_query = balance_query.select_for_update()
        balance = balance_query.filter(id_user=cart.id_user).first()
        if settings and settings.redemption_rate > 0 and balance and balance.points > 0:
            rate = Decimal(settings.redemption_rate)
            usable = min(points, balance.points)
            requested = (Decimal(usable) / rate).quantize(CENT, rounding=ROUND_DOWN)
            cart.discount = min(requested, subtotal - MINIMUM_TOTAL_WITH_DISCOUNT)
            cart.points_to_redeem = int((cart.discount * rate).to_integral_value(rounding=ROUND_UP))
    cart.total = subtotal - cart.discount
    cart.save(update_fields=['subtotal', 'discount', 'total', 'points_to_redeem'])
    return sum(item.amount for item in items if item.amount > 0)


def merge_guest_cart(user, raw_cookie):
    guest_items = validated_guest_items(raw_cookie)
    with transaction.atomic():
        User.objects.select_for_update().get(pk=user.pk)
        carts = list(Cart.objects.select_for_update().filter(id_user=user).order_by('pk')[:2])
        if len(carts) > 1:
            raise ValidationError('Cart needs review.')
        cart = carts[0] if carts else None
        if cart is None:
            cart = Cart.objects.create(id_user=user)
        for pk, (_, quantity) in sorted(guest_items.items()):
            product = Product.objects.select_for_update().get(pk=pk)
            limit = available_limit(product)
            if not limit:
                continue
            existing = list(CartItem.objects.filter(id_cart=cart, product=product).order_by('pk'))
            merged = min(sum(item.amount for item in existing if item.amount > 0) + quantity, limit)
            if existing:
                keeper = existing[0]
                CartItem.objects.filter(pk__in=[item.pk for item in existing[1:]]).delete()
                keeper.amount = merged
                keeper.subtotal = product.price * merged
                keeper.save(update_fields=['amount', 'subtotal'])
            else:
                CartItem.objects.create(id_cart=cart, product=product, amount=merged,
                                        subtotal=product.price * merged)
        apply_discount(cart, lock_points=True)
    return cart
