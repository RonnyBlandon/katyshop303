from django.contrib import admin
from django.utils.html import format_html
# import models
from .models import Category, Product, ProductImage
from applications.cart.models import Cart
# import functions
from applications.cart.shopping_cart import calculate_cart
# Register your models here.

class CategoryAdmin(admin.ModelAdmin):
    list_display = ('id', 'name')
    # We added a search engine by category name
    search_fields = ['name']


class ProductImageAdmin(admin.StackedInline):
    model = ProductImage
    extra = 0


class ProductAdmin(admin.ModelAdmin):
    inlines = [ProductImageAdmin,]
    list_display = (
        'id',
        'product_image',
        'name',
        'price',
        'stock',
        'amount_stock',
        'active'
    )

    list_filter = ('category', 'stock', 'active')

    # We added a search engine by product name
    search_fields = ['name']

    def product_image(self, obj):
        first_image = obj.product_image.first()

        # Si el producto no tiene imagen, muestra un texto
        if not first_image or not first_image.image:
            return format_html(
                '<span style="color: #999; font-size: 0.8rem;">Sin imagen</span>'
            )

        return format_html(
            '<a href="{}" target="_blank">'
            '<img src="{}" style="width: 5rem; height: 5rem; object-fit: contain;"/>'
            '</a>',
            first_image.image.url,
            first_image.image.url
        )
    product_image.short_description = 'Product Image'

    def save_model(self, request, obj, form, change):
        if change and 'description' not in form.changed_data:
            # Do not rewrite legacy HTML when an admin edits another field.
            obj.description = Product.objects.only('description').get(pk=obj.pk).description
        if change:  # Check if an existing object is being edited
            if form.has_changed():
                if 'price' in form.changed_data:
                    # The carts of all users who have this product are updated with the new price.
                    cart_list = Cart.objects.filter(cart_items__product=obj.id)
                    for cart in cart_list:
                        cart_item = cart.cart_items.filter(product=obj.id).first()
                        cart_item.subtotal = form.cleaned_data["price"] * cart_item.amount
                        cart_item.save()
                        calculate_cart(cart)

        super().save_model(request, obj, form, change)


admin.site.register(Category, CategoryAdmin)
admin.site.register(Product, ProductAdmin)
