"""PayPal Orders v2 creation and capture for a persisted local attempt."""

import os
import requests
from django.conf import settings
from katyshop303.settings.base import get_secret


class Paypal:
    URLS = {'sandbox': 'https://api-m.sandbox.paypal.com',
            'live': 'https://api-m.paypal.com'}

    def __init__(self):
        if getattr(settings, 'HISTORICAL_DATA', False):
            raise ValueError('PayPal is disabled while using historical data.')
        self._verify_local_mode()
        environment = getattr(settings, 'PAYPAL_ENVIRONMENT', '')
        if environment not in self.URLS:
            raise ValueError('PayPal environment must be selected explicitly.')
        if (settings.SETTINGS_MODULE != 'katyshop303.settings.prod' and
                environment != 'sandbox'):
            raise ValueError('Live PayPal is forbidden outside production settings.')
        if os.environ.get('KATYSHOP303_PAYPAL_API_URL'):
            raise ValueError('Custom PayPal API URLs are forbidden.')
        if (settings.SETTINGS_MODULE == 'katyshop303.settings.postgres_sandbox' and
                os.environ.get('KATYSHOP303_SANDBOX_PROVIDER_CALLS') != '1'):
            raise ValueError('Sandbox provider calls require an explicit local enable flag.')
        self.environment = environment
        self.base_url = self.URLS[environment]
        names = ({'sandbox': ('PAYPAL_SANDBOX_CLIENT_ID',
                              'PAYPAL_SANDBOX_CLIENT_SECRET',
                              'PAYPAL_SANDBOX_MERCHANT_ID'),
                  'live': ('PAYPAL_CLIENT_ID', 'PAYPAL_CLIENT_SECRET',
                           'PAYPAL_LIVE_MERCHANT_ID')})[environment]
        self.client_id, self.client_secret, self.merchant_id = (
            get_secret(name) for name in names)
        if not all(isinstance(value, str) and value.strip() for value in (
                self.client_id, self.client_secret)):
            raise ValueError('PayPal client credentials are incomplete.')
        if not isinstance(self.merchant_id, str) or not self.merchant_id.strip():
            raise ValueError('PayPal merchant ID is not configured for the selected environment.')

    def _verify_local_mode(self):
        if settings.SETTINGS_MODULE == 'katyshop303.settings.dev':
            from katyshop303.local_commercial import require_local_commercial_database
            from katyshop303.settings.secret_source import dev_commercial_flags

            if (getattr(settings, 'LOCAL_PAYPAL_SANDBOX_ENABLED', False) is not True or
                    not dev_commercial_flags()[0] or
                    settings.PAYPAL_ENVIRONMENT != 'sandbox'):
                raise ValueError('Local PayPal Sandbox is disabled.')
            require_local_commercial_database()

    def _request(self, method, path, **kwargs):
        self._verify_local_mode()
        if (settings.SETTINGS_MODULE == 'katyshop303.settings.dev' and
                self.base_url != 'https://api-m.sandbox.paypal.com'):
            raise ValueError('Local PayPal requires the fixed Sandbox endpoint.')
        response = getattr(requests, method)(
            self.base_url + path, allow_redirects=False, timeout=10, **kwargs)
        if (settings.SETTINGS_MODULE == 'katyshop303.settings.dev' and
                300 <= response.status_code < 400):
            raise ValueError('PayPal API redirects are forbidden.')
        return response

    def _token(self):
        response = self._request('post', '/v1/oauth2/token',
            auth=(self.client_id, self.client_secret),
            data={'grant_type': 'client_credentials'})
        response.raise_for_status()
        token = response.json().get('access_token')
        if not token:
            raise ValueError('PayPal authorization returned no token.')
        return token

    def _headers(self, request_id):
        return {'Authorization': 'Bearer ' + self._token(),
                'Content-Type': 'application/json',
                'Prefer': 'return=representation',
                'PayPal-Request-Id': request_id}

    def verify_webhook(self, headers, event, webhook_id):
        # The certificate URL is forwarded to PayPal's fixed verification API;
        # this application never fetches an attacker-supplied URL.
        fields = {'auth_algo': 'PAYPAL-AUTH-ALGO', 'cert_url': 'PAYPAL-CERT-URL',
                  'transmission_id': 'PAYPAL-TRANSMISSION-ID',
                  'transmission_sig': 'PAYPAL-TRANSMISSION-SIG',
                  'transmission_time': 'PAYPAL-TRANSMISSION-TIME'}
        payload = {field: headers.get(header) for field, header in fields.items()}
        if not all(isinstance(value, str) and value.strip() for value in payload.values()):
            return False
        payload.update(webhook_id=webhook_id, webhook_event=event)
        response = self._request('post', '/v1/notifications/verify-webhook-signature',
            headers={'Authorization': 'Bearer ' + self._token(), 'Content-Type': 'application/json'},
            json=payload)
        response.raise_for_status()
        return response.json().get('verification_status') == 'SUCCESS'

    def create_order(self, order, attempt, return_url, cancel_url):
        if attempt.external_order_id:
            raise ValueError('PayPal order already has an external identity.')
        invoice_id = attempt.paypal_invoice_id or f'K303-{order.pk}-{attempt.pk.hex}'
        if not attempt.paypal_invoice_id:
            attempt.paypal_invoice_id = invoice_id
            attempt.save(update_fields=['paypal_invoice_id'])
        items = [{
            'name': item.product_name,
            'quantity': str(item.amount),
            'unit_amount': {'currency_code': 'USD', 'value': str(item.unit_price)},
        } for item in order.order_items.all()]
        body = {
            'intent': 'CAPTURE',
            'purchase_units': [{
                'reference_id': str(order.pk),
                'custom_id': str(attempt.pk),
                'invoice_id': invoice_id,
                'payee': {'merchant_id': self.merchant_id},
                'amount': {'currency_code': 'USD', 'value': str(order.total),
                           'breakdown': {
                               'item_total': {'currency_code': 'USD', 'value': str(order.subtotal)},
                               'discount': {'currency_code': 'USD', 'value': str(order.discount)},
                           }},
                'items': items,
            }],
            'payment_source': {'paypal': {'experience_context': {
                'brand_name': 'Katyshop303',
                'shipping_preference': 'NO_SHIPPING',
                'user_action': 'PAY_NOW',
                'return_url': return_url,
                'cancel_url': cancel_url,
            }}},
        }
        response = self._request('post', '/v2/checkout/orders',
            headers=self._headers(f'k303-create-{attempt.pk}'),
            json=body)
        response.raise_for_status()
        data = response.json()
        if data.get('status') not in ('CREATED', 'PAYER_ACTION_REQUIRED', 'APPROVED'):
            raise ValueError('PayPal did not create an approvable order.')
        external_id = data.get('id')
        links = data.get('links') or []
        approval_url = next((entry.get('href') for entry in links
                             if entry.get('rel') in ('payer-action', 'approve')), None)
        if not external_id or not approval_url:
            raise ValueError('PayPal order has no identity or approval URL.')
        units = data.get('purchase_units') or []
        if units:
            unit = units[0]
            amount = unit.get('amount') or {}
            payee = unit.get('payee') or {}
            if (len(units) != 1 or amount.get('value') != str(order.total) or
                    amount.get('currency_code') != 'USD' or
                    payee.get('merchant_id') != self.merchant_id):
                raise ValueError('PayPal order does not match the local snapshot.')
        attempt.merchant_id = self.merchant_id
        attempt.save(update_fields=['merchant_id'])
        return external_id, approval_url

    def capture_order(self, attempt):
        external_id = attempt.external_order_id
        if not external_id:
            raise ValueError('PayPal order ID is missing.')
        url = '/v2/checkout/orders/' + external_id
        response = self._request('post', url + '/capture',
            headers=self._headers(f'k303-capture-{attempt.pk}'),
            json={})
        if response.status_code == 422:
            details = response.json().get('details') or []
            if any(entry.get('issue') == 'ORDER_ALREADY_CAPTURED' for entry in details):
                response = self._request('get',
                    url, headers=self._headers(f'k303-show-{attempt.pk}'))
        response.raise_for_status()
        return response.json()

    def resume_order(self, attempt):
        """Read provider state before reusing an approval link."""
        if not attempt.external_order_id:
            raise ValueError('PayPal order ID is missing.')
        response = self._request('get', '/v2/checkout/orders/' + attempt.external_order_id,
            headers=self._headers(f'k303-show-{attempt.pk}'))
        response.raise_for_status()
        data = response.json()
        units = data.get('purchase_units') or []
        if data.get('id') != attempt.external_order_id or len(units) != 1:
            raise ValueError('PayPal order identity differs from the local attempt.')
        unit = units[0]
        money = unit.get('amount') or {}
        payee = unit.get('payee') or {}
        if (unit.get('reference_id') != str(attempt.order_id) or
                unit.get('custom_id') != str(attempt.pk) or
                unit.get('invoice_id') != invoice_id_for_attempt(attempt) or
                money.get('value') != str(attempt.expected_total) or
                money.get('currency_code') != attempt.currency or
                payee.get('merchant_id') != attempt.merchant_id):
            raise ValueError('PayPal order snapshot differs from the local attempt.')
        status = data.get('status')
        if status == 'COMPLETED':
            return status, data
        if status == 'APPROVED':
            return status, None
        if status not in ('CREATED', 'PAYER_ACTION_REQUIRED'):
            raise ValueError('PayPal order is no longer awaiting payer action.')
        link = next((entry.get('href') for entry in data.get('links') or []
                     if entry.get('rel') in ('payer-action', 'approve')), None)
        if not link:
            raise ValueError('PayPal order has no current approval link.')
        return status, link


    def refund_capture(self, refund):
        """Issue exactly the persisted amount, with a stable PayPal request ID."""
        capture_id = refund.attempt.transaction_id
        if not valid_paypal_id(capture_id) or refund.attempt.merchant_id != self.merchant_id:
            raise ValueError('Capture merchant or identity is unavailable.')
        response = self._request('post', '/v2/payments/captures/' + capture_id + '/refund',
            headers=self._headers(str(refund.pk)), json={
                'amount': {'currency_code': refund.currency, 'value': str(refund.amount)},
                'invoice_id': 'K303R-' + refund.pk.hex,
                'note_to_payer': refund.reason,
            })
        response.raise_for_status()
        data = response.json()
        if not valid_paypal_id(data.get('id')):
            raise ValueError('Refund identity is unavailable.')
        return data['id']

    def refund_details(self, refund_id):
        if not valid_paypal_id(refund_id):
            raise ValueError('Invalid refund identity.')
        response = self._request('get', '/v2/payments/refunds/' + refund_id,
            headers=self._headers('k303-r-' + refund_id[:30]))
        response.raise_for_status()
        data = response.json()
        if data.get('id') != refund_id:
            raise ValueError('Refund identity differs from the request.')
        return data

    def verify_refund_capture(self, attempt):
        # The existing Orders read validates the order, invoice, amount and merchant.
        if attempt.merchant_id != self.merchant_id or not valid_paypal_id(attempt.transaction_id):
            raise ValueError('Refund capture merchant or identity differs.')
        status, data = self.resume_order(attempt)
        if status != 'COMPLETED' or not isinstance(data, dict):
            raise ValueError('Original payment is not confirmed.')
        payments = data['purchase_units'][0].get('payments') or {}
        captures = [c for c in payments.get('captures', []) if c.get('id') == attempt.transaction_id]
        if len(captures) != 1:
            raise ValueError('Original capture is unavailable.')
        capture = captures[0]
        if (capture.get('status') not in ('COMPLETED', 'PARTIALLY_REFUNDED', 'REFUNDED') or
                capture.get('amount', {}).get('currency_code') != attempt.currency or
                capture.get('amount', {}).get('value') != str(attempt.expected_total)):
            raise ValueError('Original capture amount or state differs.')
        return capture, payments.get('refunds') or []


def valid_paypal_id(value):
    import re
    return isinstance(value, str) and bool(re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value))

def invoice_id_for_attempt(attempt):
    # Existing external orders used the order-only invoice ID; preserve it.
    return attempt.paypal_invoice_id or f'K303-{attempt.order_id}'


def parse_capture(data, attempt):
    """Read the Orders v2 response without treating order status as capture status."""
    if data.get('id') != attempt.external_order_id:
        raise ValueError('PayPal response belongs to another order.')
    units = data.get('purchase_units') or []
    if len(units) != 1:
        raise ValueError('PayPal response has ambiguous purchase units.')
    unit = units[0]
    if (unit.get('reference_id') != str(attempt.order_id) or
            unit.get('custom_id') != str(attempt.pk) or
            unit.get('invoice_id') != invoice_id_for_attempt(attempt)):
        raise ValueError('PayPal purchase unit belongs to another local order.')
    captures = (unit.get('payments') or {}).get('captures') or []
    if data.get('status') != 'COMPLETED' and captures:
        raise ValueError('PayPal order and capture statuses disagree.')
    if data.get('status') == 'COMPLETED' and not captures:
        raise ValueError('Completed PayPal order has no capture evidence.')
    if data.get('status') != 'COMPLETED' or not captures:
        outcome = 'cancelled' if data.get('status') in ('VOIDED', 'CANCELLED') else 'pending'
        return {'outcome': outcome, 'transaction_id': '', 'amount': None,
                'currency': 'USD', 'merchant_id': (unit.get('payee') or {}).get('merchant_id')}
    if len(captures) != 1:
        raise ValueError('PayPal response has ambiguous captures.')
    capture = captures[0]
    money = capture.get('amount') or {}
    capture_status = capture.get('status')
    outcome = 'paid' if capture_status == 'COMPLETED' else (
        'failed' if capture_status in ('DECLINED', 'DENIED', 'FAILED') else 'pending')
    return {'outcome': outcome,
            'transaction_id': capture.get('id') or '', 'amount': money.get('value'),
            'currency': money.get('currency_code'),
            'merchant_id': (unit.get('payee') or {}).get('merchant_id')}
