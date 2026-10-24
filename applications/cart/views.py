from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST
from django.views.generic import TemplateView

from applications.product.models import Product
from applications.user.models import User
from .integrity import (apply_discount, available_limit, guest_payload,
                        positive_quantity, validated_guest_items)
from .models import Cart, CartItem


class CartView(TemplateView):
    template_name = 'cart/cart.html'


def _destination(request):
    candidate = request.POST.get('next', '')
    if url_has_allowed_host_and_scheme(candidate, {request.get_host()},
                                       require_https=request.is_secure()):
        return candidate
    return reverse('cart_app:cart')


def _error(request, message, page):
    if page in ('cart', 'mini-cart'):
        return JsonResponse({'success': False, 'error': str(message)}, status=400)
    messages.error(request, message)
    return redirect(_destination(request))


def _response(request, page, cart, item=None, quantity=0, removed=False):
    if page in ('store', 'product'):
        messages.success(request, _('Cart updated.'))
        return redirect(_destination(request))
    if page == 'delete-cart':
        messages.success(request, _('Product successfully removed.'))
        return redirect('cart_app:cart')
    if isinstance(cart, Cart):
        data = {'success': True, 'item_amount': item.amount if item else 0,
                'item_subtotal': str(item.subtotal) if item else '0.00',
                'cart_subtotal': str(cart.subtotal), 'cart_total': str(cart.total),
                'cart_discount': str(cart.discount), 'quantity_items': quantity}
    else:
        subtotal = sum((product.price * count for product, count in cart.values()), 0)
        data = {'success': True, 'item_amount': item[1] if item else 0,
                'item_subtotal': str(item[0].price * item[1]) if item else '0.00',
                'cart_subtotal': str(subtotal), 'cart_total': str(subtotal),
                'cart_discount': '0.00', 'quantity_items': quantity}
    if removed:
        data['delete_product'] = True
    return JsonResponse(data)


def _mutate(request, product_id, page, action):
    try:
        added = positive_quantity(request.POST.get('quantity-product')) if page == 'product' else 1
    except ValidationError as exc:
        return _error(request, exc.messages[0], page)
    if request.user.is_authenticated:
        with transaction.atomic():
            User.objects.select_for_update().get(pk=request.user.pk)
            carts = list(Cart.objects.select_for_update().filter(id_user=request.user).order_by('pk')[:2])
            if len(carts) > 1:
                return _error(request, _('Cart needs review.'), page)
            cart = carts[0] if carts else None
            if cart is None:
                cart = Cart.objects.create(id_user=request.user)
            product = Product.objects.select_for_update().filter(pk=product_id).first()
            existing = list(CartItem.objects.filter(id_cart=cart, product_id=product_id).order_by('pk'))
            if action != 'delete' and (product is None or available_limit(product) == 0):
                return _error(request, _('Product is unavailable.'), page)
            if action == 'subtract' and not existing:
                return _error(request, _('Product is not in the cart.'), page)
            if action == 'add' and added > available_limit(product):
                return _error(request, _('Quantity exceeds available stock.'), page)
            current = sum(max(0, entry.amount) for entry in existing)
            if action == 'add':
                amount = current + added
                if amount > available_limit(product):
                    return _error(request, _('Quantity exceeds available stock.'), page)
            elif action == 'subtract':
                amount = max(1, current - 1)
            else:
                amount = 0
            CartItem.objects.filter(pk__in=[entry.pk for entry in existing[1:]]).delete()
            item = existing[0] if existing else None
            if amount == 0:
                if item:
                    item.delete()
                item = None
            elif item:
                item.amount = amount
                item.subtotal = product.price * amount
                item.save(update_fields=['amount', 'subtotal'])
            else:
                item = CartItem.objects.create(id_cart=cart, product=product, amount=amount,
                                               subtotal=product.price * amount)
            quantity = apply_discount(cart, lock_points=True)
        return _response(request, page, cart, item, quantity, action == 'delete')
    items = validated_guest_items(request.COOKIES.get('cart'))
    product = Product.objects.filter(pk=product_id).first()
    if action != 'delete' and (product is None or available_limit(product) == 0):
        return _error(request, _('Product is unavailable.'), page)
    current = items.get(product_id, (product, 0))[1]
    if action == 'add':
        amount = current + added
        if amount > available_limit(product):
            return _error(request, _('Quantity exceeds available stock.'), page)
    elif action == 'subtract':
        if current == 0:
            return _error(request, _('Product is not in the cart.'), page)
        amount = max(1, current - 1)
    else:
        amount = 0
    if amount:
        items[product_id] = (product, amount)
    else:
        items.pop(product_id, None)
    response = _response(request, page, items, items.get(product_id),
                         sum(count for _, count in items.values()), action == 'delete')
    response.set_cookie('cart', guest_payload(items), max_age=2592000, samesite='Lax')
    return response


@require_POST
def AddCartProductView(request, product_id):
    return _mutate(request, product_id, 'product', 'add')


@require_POST
def AddCartStoreView(request, product_id, page):
    return _mutate(request, product_id, page, 'add')


@require_POST
def SubtractProductCartView(request, product_id):
    return _mutate(request, product_id, 'cart', 'subtract')


@require_POST
def DeleteProductCartView(request, product_id, page):
    return _mutate(request, product_id, 'delete-cart' if page == 'cart' else page, 'delete')
