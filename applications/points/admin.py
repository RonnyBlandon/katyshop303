from django.contrib import admin
from django import forms
from django.db import transaction
from django.utils import timezone
from applications.user.models import User
# import models
from .models import UserPoint, PointsHistory, PointsSetting
# Register your models here.

class PointsSettingForm(forms.ModelForm):
    class Meta:
        model = PointsSetting
        fields = '__all__'

    def clean(self):
        cleaned = super().clean()
        for field in ('earning_points_rate', 'redemption_rate'):
            if cleaned.get(field) is not None and cleaned[field] < 0:
                self.add_error(field, 'The rate cannot be negative.')
        return cleaned


class PointsSettingAdmin(admin.ModelAdmin):
    form = PointsSettingForm
    list_display = ('earning_points_rate', 'redemption_rate')
    # There should only be one record that saves the configurations of the application of the points, 
    # so we remove the permissions to add and delete records in the admin.
    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

class PointsHistoryAdmin(admin.ModelAdmin):
    def order_id(self, obj):
        if obj.id_order:
            return obj.id_order.id
    list_display = ['points', 'event', 'order_id', 'date', 'user_points']

    readonly_fields = ('points', 'event', 'id_order', 'date', 'user_points')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class UserPointForm(forms.ModelForm):
    class Meta:
        model = UserPoint
        fields = '__all__'

    def clean_points(self):
        points = self.cleaned_data['points']
        if points < 0:
            raise forms.ValidationError('Points cannot be negative.')
        return points


class UserPointAdmin(admin.ModelAdmin):
    form = UserPointForm

    def get_readonly_fields(self, request, obj=None):
        return ('id_user',) if obj is not None else ()

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        with transaction.atomic():
            User.objects.select_for_update().get(pk=obj.id_user_id)
            previous = UserPoint.objects.select_for_update().filter(pk=obj.pk).first() if change else None
            delta = obj.points - (previous.points if previous else 0)
            super().save_model(request, obj, form, change)
            if delta:
                PointsHistory.objects.create(points=delta, event='Adjusted Points', id_order=None,
                                             date=timezone.now(), user_points=obj)


admin.site.register(UserPoint, UserPointAdmin)
admin.site.register(PointsHistory, PointsHistoryAdmin)
admin.site.register(PointsSetting, PointsSettingAdmin)
