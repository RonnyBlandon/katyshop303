import unittest
from tests import test_config_local_commercial as harness


class AdminIntegrityTests(unittest.TestCase):
    def test_protected_order_and_ledger_permissions(self):
        harness.LocalCommercialTests().isolated('''
from types import SimpleNamespace
from unittest.mock import Mock
from django.contrib import admin
from applications.order.models import Order, Tracking, OrderAddress
from applications.order.admin import TrackingAdmin, OrderAddresAdmin
from applications.points.models import UserPoint, PointsHistory
request=SimpleNamespace(user=SimpleNamespace(has_perm=lambda *args: True, is_superuser=True))
orders=admin.site._registry[Order]
for status in ('On hold','Shipped','Refunded','Review'):
    obj=SimpleNamespace(status=status, transaction_id='', payment_attempts=Mock())
    assert not orders.has_delete_permission(request,obj)
assert 'id_user' in orders.get_readonly_fields(request)
tracking=TrackingAdmin(Order,admin.site)
assert not tracking.has_add_permission(request,SimpleNamespace(status='Pending'))
assert tracking.has_add_permission(request,SimpleNamespace(status='On hold'))
assert not tracking.can_delete
assert not OrderAddresAdmin(Order,admin.site).can_delete
history=admin.site._registry[PointsHistory]
assert not history.has_add_permission(request) and not history.has_change_permission(request) and not history.has_delete_permission(request)
assert not admin.site._registry[UserPoint].has_delete_permission(request)
''')

    def test_unpaid_tracking_never_generates_mail(self):
        harness.LocalCommercialTests().isolated('''
from types import SimpleNamespace
from unittest.mock import patch
from django.contrib import admin
from applications.order.models import Order
model=admin.site._registry[Order]
with patch.object(model,'message_user') as report, patch('applications.order.admin.create_html_mail') as mail:
    model.send_order_tracking_email(None,[SimpleNamespace(pk=123,status='Pending')])
    mail.assert_not_called()
    assert report.call_args.kwargs['level']=='error'
''')
