from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _
from django.views.generic import View

from applications.cart.integrity import apply_discount, available_limit
from applications.cart.models import Cart
from .models import PointsSetting, UserPoint


class PointsView(LoginRequiredMixin, View):
    login_url = reverse_lazy('user_app:user_login')
    http_method_names = ['post', 'options']

    def post(self, request, *args, **kwargs):
        with transaction.atomic():
            cart = Cart.objects.select_for_update().filter(id_user=request.user).first()
            balance = UserPoint.objects.select_for_update().filter(id_user=request.user).first()
            settings_rows = list(PointsSetting.objects.order_by('pk')[:2])
            setting = settings_rows[0] if len(settings_rows) == 1 else None
            if not cart or not cart.cart_items.exists() or not balance or not setting or setting.redemption_rate <= 0:
                return JsonResponse({'error': 'Points or cart are unavailable.'}, status=400)
            items = list(cart.cart_items.select_related('product'))
            if len({item.product_id for item in items}) != len(items) or any(
                item.amount <= 0 or item.amount > available_limit(item.product) for item in items
            ):
                return JsonResponse({'error': 'Cart contains unavailable items.'}, status=400)
            points = kwargs['points']
            if points < setting.redemption_rate or points > balance.points:
                return JsonResponse({'error': 'Invalid points amount.'}, status=400)
            apply_discount(cart, requested_points=points)
            if cart.discount <= Decimal('0.00'):
                return JsonResponse({'error': 'No eligible discount.'}, status=400)
            return JsonResponse({'discount': str(cart.discount), 'total': str(cart.total),
                                 'user_points': balance.points,
                                 'points_to_redeem': cart.points_to_redeem})


class RemoveDiscountView(LoginRequiredMixin, View):
    login_url = reverse_lazy('user_app:user_login')
    http_method_names = ['post', 'options']

    def post(self, request, *args, **kwargs):
        with transaction.atomic():
            cart = Cart.objects.select_for_update().filter(id_user=request.user).first()
            if not cart:
                return JsonResponse({'error': 'Cart is unavailable.'}, status=400)
            apply_discount(cart, requested_points=0)
        if kwargs['page'] == 'checkout':
            balance = UserPoint.objects.filter(id_user=request.user).first()
            return JsonResponse({'total': str(cart.total),
                                 'user_points': balance.points if balance else 0})
        messages.success(request, _('Discount removed.'))
        return redirect('cart_app:cart')
