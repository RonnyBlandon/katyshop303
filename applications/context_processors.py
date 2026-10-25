from decimal import Decimal, ROUND_DOWN
from django.db.models import Prefetch, prefetch_related_objects

from applications.cart.integrity import available_limit, validated_guest_items
from applications.cart.models import Cart
from applications.points.models import PointsSetting, UserPoint
from applications.product.models import ProductImage


def user_cart(request):
    if request.user.is_authenticated:
        cart = Cart.objects.filter(id_user=request.user).order_by('pk').first()
        items = list(cart.cart_items.select_related('product').prefetch_related(
            Prefetch('product__product_image', queryset=ProductImage.objects.order_by('pk'),
                     to_attr='display_images')).order_by('-id')) if cart else []
        identifiers = [item.product_id for item in items]
        cart_can_checkout = bool(items) and len(identifiers) == len(set(identifiers)) and all(
            0 < item.amount <= available_limit(item.product) for item in items)
        for item in items:
            if item.amount > 0:
                item.subtotal = item.product.price * item.amount
        display_subtotal = sum((item.subtotal for item in items if item.amount > 0), Decimal('0.00'))
        display_discount = min(cart.discount if cart else Decimal('0.00'),
                               max(Decimal('0.00'), display_subtotal - Decimal('5.00')))
        display_total = display_subtotal - display_discount
        settings_rows = list(PointsSetting.objects.order_by('pk')[:2])
        setting = settings_rows[0] if len(settings_rows) == 1 else None
        rate = setting.redemption_rate if setting and setting.redemption_rate > 0 else 0
        earning_rate = setting.earning_points_rate if setting and setting.earning_points_rate > 0 else 0
        balance = UserPoint.objects.filter(id_user=request.user).first()
        available_points = balance.points if balance else 0
        max_discount = (Decimal(available_points) / Decimal(rate)).quantize(
            Decimal('0.01'), rounding=ROUND_DOWN) if rate else Decimal('0.00')
        return {'cart_id': cart.pk if cart else None, 'cart_subtotal': display_subtotal,
                'cart_discount': display_discount, 'cart_total': display_total,
                'cart_items': items, 'quantity_items': sum(item.amount for item in items),
                'cart_can_checkout': cart_can_checkout,
                'cart_points_to_redeem': cart.points_to_redeem if cart else 0,
                'order_points': round(display_total * earning_rate),
                'user_points': available_points, 'max_discount': max_discount,
                'point_redemption_rate': rate, 'earning_points_rate': earning_rate}

    items = validated_guest_items(request.COOKIES.get('cart'))
    if not items:
        return {}
    prefetch_related_objects(
        [product for product, _ in items.values()],
        Prefetch('product_image', queryset=ProductImage.objects.order_by('pk'),
                 to_attr='display_images'),
    )
    products = []
    subtotal = Decimal('0.00')
    quantity = 0
    for product, amount in items.values():
        product.amount = amount
        product.accumulated = product.price * amount
        products.append(product)
        subtotal += product.accumulated
        quantity += amount
    return {'cart_subtotal': subtotal, 'cart_total': subtotal,
            'cart_items': products, 'quantity_items': quantity,
            'cart_can_checkout': bool(products), 'cart_points_to_redeem': 0}
