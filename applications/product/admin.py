from django.contrib import admin
from django import forms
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


class ProductAdminForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = '__all__'

    def clean(self):
        cleaned = super().clean()
        price = cleaned.get('price')
        count = cleaned.get('amount_stock')
        if price is not None and price < 0:
            self.add_error('price', 'Price cannot be negative.')
        if count is not None and count < 0:
            self.add_error('amount_stock', 'Stock cannot be negative.')
        elif count == 0 and cleaned.get('stock'):
            self.add_error('stock', 'An item with zero units cannot be available.')
        return cleaned


class ProductAdmin(admin.ModelAdmin):
    form = ProductAdminForm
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
        if change:
            # Do not overwrite live inventory or legacy HTML when editing unrelated fields.
            current = Product.objects.select_for_update().get(pk=obj.pk)
            for field in ('description', 'stock', 'amount_stock', 'price'):
                if field not in form.changed_data:
                    setattr(obj, field, getattr(current, field))
            if obj.amount_stock == 0:
                obj.stock = False
        super().save_model(request, obj, form, change)
        if change and 'price' in form.changed_data:
            # Repricing reads Product from the database; persist the new price first.
            # Django's admin change view wraps the product and cart writes in atomic().
            for cart in Cart.objects.filter(cart_items__product=obj.pk).distinct():
                calculate_cart(cart)


admin.site.register(Category, CategoryAdmin)
admin.site.register(Product, ProductAdmin)
