"""Purchase email layout and order note regression, with no database or network."""
import unittest
from tests import test_config_local_commercial as harness


class ReceiptDesignTests(unittest.TestCase):
    def test_customer_and_admin_receipts_include_notes_and_safe_links(self):
        harness.LocalCommercialTests().isolated("""
from types import SimpleNamespace as NS
from decimal import Decimal
from datetime import datetime, timezone
from django.utils.translation import override
from applications.order.functions import order_receipt, send_order_to_user
from unittest.mock import patch
note = 'Please ring bell <script>alert(1)</script>\\nLeave at desk'
item = NS(product_name='Coffee & tea',amount=2,unit_price=Decimal('10.00'),subtotal=Decimal('20.00'))
address = NS(name='Demo Buyer',state='Illinois',country='USA',city='Springfield',address_1='Example Street', address_2='',postal_code='62701')
order = NS(pk=42,created=datetime.now(timezone.utc),id_user=NS(email=TEST_EMAIL,name='Demo',last_name='Buyer'),order_address=NS(first=lambda:address),
           order_items=NS(all=lambda:[item]),subtotal=Decimal('20.00'),discount=Decimal('2.00'),total=Decimal('18.00'),
           points_to_earn=18,payment_method='Paypal',transaction_id='demo-ref',notes=note)
with override('es'):
    buyer,admin=order_receipt(order),order_receipt(order,admin=True)
    for msg in (buyer,admin):
        html=msg.alternatives[0].content
        assert 'Comentarios del pedido' in html and 'Leave at desk' in html
        assert '&lt;script&gt;' in html and '<script>' not in html
        assert '18,00' in html or '18.00' in html
        assert 'No constituye una factura fiscal' in html
        assert 'cid:katyshop-logo' in html and 'max-width:600px' in html
        assert 'Content-ID: <katyshop-logo>' in msg.message().as_string()
        assert 'Leave at desk' in msg.body
    assert 'http://127.0.0.1:8000/my-account/orders/42/' in buyer.body
    assert 'http://127.0.0.1:8000/admin/order/order/42/change/' in admin.body
    assert admin.local_test_order_id==42 and admin.local_test_kind=='order_admin'
    with patch('django.core.mail.EmailMultiAlternatives.send',return_value=1) as send:
        send_order_to_user(order)
        assert send.call_count == 2
order.notes=''
with override('en'):
    html=order_receipt(order).alternatives[0].content
    assert 'Order notes' not in html and 'This is not a tax invoice' in html
""")
