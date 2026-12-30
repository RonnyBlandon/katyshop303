"""Stripe retirement in the actual development profile: no DB or provider I/O."""
import json
import os
import unittest
from unittest.mock import mock_open, patch
from katyshop303.settings.secret_source import load_secret
from tests_isolation import test_local_commercial as commercial


class LocalStripeTests(unittest.TestCase):
    def test_legacy_opt_in_is_rejected_before_reading_credentials(self):
        for value in ('1', 'true'):
            with self.subTest(value=value), patch.dict(os.environ, {
                    'KATYSHOP303_DEV_STRIPE_TEST': value}, clear=True), patch('builtins.open') as opener:
                with self.assertRaises(Exception):
                    load_secret('katyshop303.settings.dev', 'synthetic.json')
                opener.assert_not_called()

    def test_retired_stripe_credentials_are_never_loaded(self):
        with patch.dict(os.environ, {'KATYSHOP303_DEV_PAYPAL_SANDBOX': '1',
                                    'KATYSHOP303_DEV_STRIPE_WEBHOOK_SECRET': 'whsec_fixture'},
                        clear=True), patch('builtins.open', mock_open(read_data=json.dumps(commercial.FIXTURE))):
            values = load_secret('katyshop303.settings.dev', 'synthetic.json')
        self.assertFalse(any(name.startswith('STRIPE_') for name in values))
        self.assertIn('PAYPAL_SANDBOX_CLIENT_ID', values)

    def test_checkout_retry_and_webhook_never_activate_stripe(self):
        commercial.LocalCommercialTests.isolated(self, """
from types import SimpleNamespace
from applications.order.forms import CheckoutForm
from applications.order.stripe import Stripe, stripe_calls_enabled
from applications.order import views, checkout_service, payment_service
from applications.user.account import present_order
from django.test import override_settings, RequestFactory
from django.core.exceptions import ValidationError
from katyshop303.local_commercial import local_payment_enabled
with override_settings(SETTINGS_MODULE='katyshop303.settings.dev', LOCAL_STRIPE_TEST_ENABLED=True, STRIPE_ENVIRONMENT='test', STRIPE_LIVE_ENABLED=True):
    assert [choice[0] for choice in CheckoutForm().fields['payment_method'].choices] == ['Paypal']
    assert not stripe_calls_enabled() and not local_payment_enabled('Stripe')
    with patch('stripe.StripeClient') as sdk:
        try: Stripe()
        except ValueError: pass
        else: raise AssertionError('Retired Stripe initialized')
        sdk.assert_not_called()
    with patch('applications.order.checkout_service.Country.objects.filter') as countries:
        try: checkout_service.prepare_order(None, {}, 'Stripe')
        except ValidationError: pass
        else: raise AssertionError('Retired Stripe order created')
        countries.assert_not_called()
    buyer = SimpleNamespace(is_authenticated=True)
    order = SimpleNamespace(status='Pending', payment_method='Stripe')
    attempt = SimpleNamespace(pk=1, order=order, provider='Stripe', status='Pending')
    order.payment_attempt = attempt
    request = RequestFactory().post('/payment-retry/1/', {'restart': '1'})
    request.user = buyer
    with patch('applications.order.views._attempt_for_user', return_value=attempt), patch('applications.order.views.renew_attempt') as renew, patch('applications.order.views._render_payment_result', return_value='historical') as result:
        assert views.RetryPaymentView(request, 1) == 'historical'
        renew.assert_not_called()
        result.assert_called_once()
    with patch('applications.order.payment_service.PaymentAttempt.objects.select_related') as query, patch('applications.order.payment_service.transaction.atomic') as atomic:
        query.return_value.get.return_value = attempt
        try: payment_service.renew_attempt(1, restart=True)
        except payment_service.PaymentValidationError: pass
        else: raise AssertionError('Retired Stripe attempt renewed')
        atomic.assert_not_called()
    assert views._payment_state(attempt) == 'retired'
    order.status, attempt.status = 'Shipped', 'Paid'
    assert views._payment_state(attempt) == 'confirmed'
    order.status, attempt.status = 'Pending', 'Pending'
    order.latest_payment_status = 'Pending'
    order.latest_attempt_id = 1
    order.has_review_attempt = order.has_review_event = order.has_paid_attempt = False
    order.transaction_id = None
    order.display_currency = 'USD'
    assert not present_order(order).can_resume_payment
    with patch('applications.order.views.stripe.Webhook.construct_event') as verify:
        assert views.WebhookStripeView(RequestFactory().post('/webhook-stripe/')).status_code == 410
        verify.assert_not_called()
""", KATYSHOP303_DEV_PAYPAL_SANDBOX='1')
