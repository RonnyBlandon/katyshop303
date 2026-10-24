from decimal import Decimal

from .integrity import apply_discount, merge_guest_cart


class ShoppingCartCookies:
    """Compatibility wrapper for the login flow."""

    def __init__(self, request):
        self.request = request

    def cookie_cart_to_database(self, id_user):
        from applications.user.models import User
        return merge_guest_cart(User.objects.get(pk=id_user),
                                self.request.COOKIES.get('cart'))


def calculate_cart(cart):
    return apply_discount(cart)
