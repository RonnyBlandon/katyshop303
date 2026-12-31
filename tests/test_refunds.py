import unittest
from tests import test_config_local_commercial as harness


class RefundTests(unittest.TestCase):
    def test_amount_and_capture_link_validation(self):
        harness.LocalCommercialTests().isolated('''
from applications.order.refund_service import amount_value, _capture_id
from applications.order.payment_service import PaymentValidationError
from decimal import Decimal
assert amount_value('12.34') == Decimal('12.34')
for value in ('0','-1','1.001','NaN','Infinity',None):
    try: amount_value(value)
    except PaymentValidationError: pass
    else: raise AssertionError(value)
assert _capture_id({'links':[{'rel':'up','href':'https://api-m.sandbox.paypal.com/v2/payments/captures/TEST123'}]})=='TEST123'
for url in ('https://attacker.invalid/v2/payments/captures/TEST123','https://api-m.paypal.com/v2/payments/captures/../../OTHER','http://api-m.paypal.com/v2/payments/captures/TEST123'):
    try: _capture_id({'links':[{'rel':'up','href':url}]})
    except PaymentValidationError: pass
    else: raise AssertionError(url)
''')

    def test_refund_request_uses_fixed_amount_and_idempotency(self):
        harness.LocalCommercialTests().isolated('''
from uuid import uuid4
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from applications.order.paypal import Paypal
with patch('katyshop303.local_commercial.require_local_commercial_database'):
    provider=Paypal()
    r=SimpleNamespace(pk=uuid4(), amount=Decimal('12.34'), currency='USD',reason='Test refund',
                      attempt=SimpleNamespace(transaction_id='CAPTURE-1',merchant_id=provider.merchant_id))
    with patch.object(provider,'_token',return_value='test-token'), patch.object(provider,'_request') as request:
        request.return_value.json.return_value={'id':'REFUND-1'}
        assert provider.refund_capture(r)=='REFUND-1'
        assert request.call_args.args==('post','/v2/payments/captures/CAPTURE-1/refund')
        kw=request.call_args.kwargs
        assert kw['headers']['PayPal-Request-Id']==str(r.pk)
        assert kw['json']['amount']=={'currency_code':'USD','value':'12.34'}
        assert kw['json']['invoice_id']=='K303R-'+r.pk.hex
''')

    def test_refund_webhook_requires_signature_and_uses_reconciliation(self):
        harness.LocalCommercialTests().isolated('''
import json
from django.test import RequestFactory,override_settings
from unittest.mock import patch,Mock
from applications.order.views import WebhookPaypalView
rf=RequestFactory()
headers=dict(HTTP_PAYPAL_AUTH_ALGO='algo',HTTP_PAYPAL_CERT_URL='https://example.invalid/cert',
             HTTP_PAYPAL_TRANSMISSION_ID='id',HTTP_PAYPAL_TRANSMISSION_SIG='sig',HTTP_PAYPAL_TRANSMISSION_TIME='time')
payload={'id':'WH-R','event_type':'PAYMENT.CAPTURE.REFUNDED','resource':{'id':'REFUND-1'}}
with override_settings(SETTINGS_MODULE='katyshop303.settings.dev', PAYPAL_WEBHOOK_ID='registered'),patch('applications.order.views.Paypal') as paypal,patch('applications.order.refund_service.reconcile_refund') as reconcile:
    paypal.return_value.verify_webhook.return_value=False
    r=WebhookPaypalView(rf.post('/webhook-paypal/',json.dumps(payload),content_type='application/json',**headers))
    assert r.status_code==401; reconcile.assert_not_called()
    paypal.return_value.verify_webhook.return_value=True; reconcile.return_value=Mock(status='Completed')
    r=WebhookPaypalView(rf.post('/webhook-paypal/',json.dumps(payload),content_type='application/json',**headers))
    assert r.status_code==200
    reconcile.assert_called_once_with('REFUND-1',provider=paypal.return_value)
''')
