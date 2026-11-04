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
        super().save_model(request, obj, form, change)
        if change and 'price' in form.changed_data:
            # Repricing reads Product from the database; persist the new price first.
            # Django's admin change view wraps the product and cart writes in atomic().
            for cart in Cart.objects.filter(cart_items__product=obj.pk).distinct():
                calculate_cart(cart)


admin.site.register(Category, CategoryAdmin)
admin.site.register(Product, ProductAdmin)
