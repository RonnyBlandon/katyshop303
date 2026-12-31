import unittest
from tests import test_config_local_commercial as harness


class PayPalWebhookTests(unittest.TestCase):
    def test_signature_verification_uses_fixed_api_and_registered_id(self):
        harness.LocalCommercialTests().isolated('''
from applications.order.paypal import Paypal
from unittest.mock import MagicMock, patch
headers = {'PAYPAL-AUTH-ALGO':'SHA256withRSA', 'PAYPAL-CERT-URL':'https://api-m.sandbox.paypal.com/v1/notifications/certs/test',
           'PAYPAL-TRANSMISSION-ID':'transmission', 'PAYPAL-TRANSMISSION-SIG':'signature',
           'PAYPAL-TRANSMISSION-TIME':'2026-12-29T00:00:00Z'}
event = {'id':'WH-SYNTHETIC','event_type':'CHECKOUT.ORDER.APPROVED'}
with patch('katyshop303.local_commercial.require_local_commercial_database'):
    provider = Paypal()
    with patch.object(provider, '_token', return_value='synthetic-token'), patch.object(provider, '_request') as req:
        req.return_value.json.return_value = {'verification_status':'SUCCESS'}
        assert provider.verify_webhook(headers,event,'registered-test-id')
        req.assert_called_once()
        assert req.call_args.args == ('post','/v1/notifications/verify-webhook-signature')
        assert req.call_args.kwargs['json']['webhook_id']=='registered-test-id'
        assert req.call_args.kwargs['json']['webhook_event']==event
        req.return_value.json.return_value = {'verification_status':'FAILURE'}
        assert not provider.verify_webhook(headers,event,'registered-test-id')
        req.reset_mock()
        assert not provider.verify_webhook({},event,'registered-test-id')
        req.assert_not_called()
''')

    def test_invalid_or_disabled_webhook_never_reads_orders(self):
        harness.LocalCommercialTests().isolated('''
from django.test import RequestFactory, override_settings
from applications.order.views import WebhookPaypalView
from unittest.mock import patch
import json
rf=RequestFactory()
body=json.dumps({'id':'WH-TEST','event_type':'CHECKOUT.ORDER.APPROVED','resource':{'id':'ORDER-TEST'}})
headers=dict(HTTP_PAYPAL_AUTH_ALGO='algo', HTTP_PAYPAL_CERT_URL='https://example.invalid/cert',
             HTTP_PAYPAL_TRANSMISSION_ID='id', HTTP_PAYPAL_TRANSMISSION_SIG='sig',
             HTTP_PAYPAL_TRANSMISSION_TIME='time')
with patch('applications.order.views.PaymentAttempt.objects.select_related',side_effect=AssertionError('DB forbidden')), patch('applications.order.views.Paypal') as provider:
    with override_settings(SETTINGS_MODULE='katyshop303.settings.dev', PAYPAL_WEBHOOK_ID=''):
        assert WebhookPaypalView(rf.post('/webhook-paypal/',body,content_type='application/json',**headers)).status_code==503
        provider.assert_not_called()
    with override_settings(SETTINGS_MODULE='katyshop303.settings.dev', PAYPAL_WEBHOOK_ID='registered'):
        assert WebhookPaypalView(rf.post('/webhook-paypal/',body,content_type='application/json')).status_code==400
        assert WebhookPaypalView(rf.post('/webhook-paypal/','not json',content_type='application/json',**headers)).status_code==400
        provider.assert_not_called()
        provider.return_value.verify_webhook.return_value=False
        assert WebhookPaypalView(rf.post('/webhook-paypal/',body,content_type='application/json',**headers)).status_code==401
        provider.return_value.verify_webhook.side_effect=OSError('failure')
        assert WebhookPaypalView(rf.post('/webhook-paypal/',body,content_type='application/json',**headers)).status_code==503
''')

    def test_verified_approval_and_completion_share_work_and_busy_retry(self):
        harness.LocalCommercialTests().isolated('''
from django.test import RequestFactory, override_settings
from applications.order.views import WebhookPaypalView
from types import SimpleNamespace
from unittest.mock import patch
import json
rf=RequestFactory()
headers=dict(HTTP_PAYPAL_AUTH_ALGO='algo', HTTP_PAYPAL_CERT_URL='https://example.invalid/cert',
             HTTP_PAYPAL_TRANSMISSION_ID='id', HTTP_PAYPAL_TRANSMISSION_SIG='sig',
             HTTP_PAYPAL_TRANSMISSION_TIME='time')
def post(event):
    return WebhookPaypalView(rf.post('/webhook-paypal/',json.dumps(event),content_type='application/json',**headers))
with override_settings(SETTINGS_MODULE='katyshop303.settings.dev', PAYPAL_WEBHOOK_ID='registered'), patch('applications.order.views.Paypal') as provider, patch('applications.order.views.PaymentAttempt.objects.select_related') as select, patch('applications.order.views._require_local_test_attempt'), patch('applications.order.views._capture_paypal_attempt') as process:
    merchant='merchant-synthetic'
    provider.return_value.merchant_id=merchant
    provider.return_value.verify_webhook.return_value=True
    attempt=SimpleNamespace(merchant_id=merchant)
    select.return_value.filter.return_value.first.return_value=attempt
    process.return_value=True
    approved={'id':'WH-APPROVED','event_type':'CHECKOUT.ORDER.APPROVED','resource':{'id':'ORDER-TEST'}}
    completed={'id':'WH-COMPLETED','event_type':'PAYMENT.CAPTURE.COMPLETED','resource':{'id':'CAPTURE-TEST','supplementary_data':{'related_ids':{'order_id':'ORDER-TEST'}}}}
    assert post(approved).status_code==200
    assert process.call_args.kwargs['allow_capture'] is True
    assert post(completed).status_code==200
    assert process.call_args.kwargs['allow_capture'] is False
    assert process.call_args.kwargs['capture_id']=='CAPTURE-TEST'
    assert process.call_args.kwargs['require_paid'] is True
    assert select.return_value.filter.call_args.kwargs==dict(provider='Paypal',external_order_id='ORDER-TEST')
    process.return_value=False
    assert post(completed).status_code==503
    process.reset_mock()
    attempt.merchant_id='foreign'
    assert post(approved).status_code==403
    process.assert_not_called()
    select.return_value.filter.return_value.first.return_value=None
    assert post(approved).status_code==200
    process.assert_not_called()
''')
