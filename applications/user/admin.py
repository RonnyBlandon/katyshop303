from django.contrib import admin
from django.db.models import Q
# Import models
from .models import User, Address, Country, State
from applications.order.models import Order, OrderAddress
from applications.points.models import UserPoint
# Register your models here.

class AddressAdmin(admin.StackedInline):
    model = Address
    extra = 0
    max_num = 1


class User_Admin(admin.ModelAdmin):
    inlines = [AddressAdmin,]

    list_display = (
        'id',
        'name',
        'last_name',
        'email',
        'is_active',
        'created',
        'modified',
    )

    exclude = ('groups', 'user_permissions',)
    readonly_fields = ('password', 'created', 'modified', 'validation_code', 'id_customer_stripe')

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if not request.user.is_superuser:
            fields += ('is_superuser', 'is_staff', 'email')
        return fields

    def has_add_permission(self, request):
        return request.user.is_superuser and super().has_add_permission(request)

    def has_change_permission(self, request, obj=None):
        if obj is not None and (obj.is_staff or obj.is_superuser) and not request.user.is_superuser:
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and (obj.is_staff or obj.is_superuser or
                Order.objects.filter(id_user=obj).exists() or
                UserPoint.objects.filter(id_user=obj, points__gt=0).exists() or
                UserPoint.objects.filter(id_user=obj, points_history__isnull=False).exists()):
            return False
        return super().has_delete_permission(request, obj)
    # We added a search engine by name, surname and email
    search_fields = ['name', 'last_name', 'email']
    list_filter = ('is_active',)

admin.site.register(User, User_Admin)
class CountryAdmin(admin.ModelAdmin):
    def has_delete_permission(self, request, obj=None):
        if obj is not None and OrderAddress.objects.filter(Q(country=obj) | Q(state__country=obj)).exists():
            return False
        return super().has_delete_permission(request, obj)


class StateAdmin(admin.ModelAdmin):
    def has_delete_permission(self, request, obj=None):
        if obj is not None and OrderAddress.objects.filter(state=obj).exists():
            return False
        return super().has_delete_permission(request, obj)


admin.site.register(Country, CountryAdmin)
admin.site.register(State, StateAdmin)
