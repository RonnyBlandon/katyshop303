"""Local Stripe flags and secret selection; no real JSON, network or database."""

import json
import os
import unittest
from unittest.mock import mock_open, patch

from katyshop303.settings.secret_source import load_secret
from tests_isolation import test_local_commercial as commercial


class LocalStripeTests(unittest.TestCase):
    def load(self, fixture=None, **env):
        with patch.dict(os.environ, env, clear=True), patch('builtins.open', mock_open(
                read_data=json.dumps(fixture if fixture is not None else commercial.FIXTURE))):
            return load_secret('katyshop303.settings.dev', 'synthetic.json')

    def test_opt_in_uses_test_pair_without_live_alias_fallback(self):
        values = self.load(KATYSHOP303_DEV_STRIPE_TEST='1')
        self.assertEqual(values['STRIPE_TEST_PRIVATE_KEY'], 'sk_test_synthetic')
        self.assertEqual(values['STRIPE_TEST_ENDPOINT_SECRET'], 'whsec_test_synthetic')
        self.assertFalse(any('LIVE' in name or name == 'STRIPE_PRIVATE_KEY' for name in values))
        for field in ('STRIPE_TEST_PRIVATE_KEY', 'STRIPE_TEST_ENDPOINT_SECRET'):
            for invalid in (None, '', ' ', 'sk_live_synthetic', 123):
                fixture = dict(commercial.FIXTURE, **{field: invalid})
                with self.subTest(field=field, invalid=invalid), self.assertRaises(Exception):
                    self.load(fixture, KATYSHOP303_DEV_STRIPE_TEST='1')

    def test_historical_live_flags_and_custom_endpoint_rejected_before_json(self):
        for changes in ({'KATYSHOP303_DEV_DATABASE': 'katyshop303_migracion'},
                        {'KATYSHOP303_STRIPE_ENVIRONMENT': 'live'},
                        {'KATYSHOP303_STRIPE_LIVE_ENABLED': '1'},
                        {'KATYSHOP303_STRIPE_API_URL': 'https://other.invalid'},
                        {'KATYSHOP303_DEV_STRIPE_TEST': 'true'}):
            with self.subTest(changes=changes), patch.dict(os.environ, {
                    'KATYSHOP303_DEV_STRIPE_TEST': '1', **changes}, clear=True), patch('builtins.open') as opener:
                with self.assertRaises(Exception):
                    load_secret('katyshop303.settings.dev', 'synthetic.json')
                opener.assert_not_called()

    def test_local_listener_override_is_opt_in_validated_and_never_falls_back_live(self):
        values = self.load(KATYSHOP303_DEV_STRIPE_TEST='1', KATYSHOP303_DEV_STRIPE_WEBHOOK_SECRET='whsec_listener_synthetic')
        self.assertEqual(values['STRIPE_TEST_ENDPOINT_SECRET'], 'whsec_listener_synthetic')
        self.assertNotIn('STRIPE_TEST_ENDPOINT_SECRET', self.load(KATYSHOP303_DEV_STRIPE_WEBHOOK_SECRET='invalid'))
        for invalid in ('', 'whsec_', ' whsec_synthetic'):
            with self.assertRaises(Exception):
                self.load(KATYSHOP303_DEV_STRIPE_TEST='1', KATYSHOP303_DEV_STRIPE_WEBHOOK_SECRET=invalid)
        fixture = dict(commercial.FIXTURE, STRIPE_LIVE_ENDPOINT_SECRET='whsec_test_synthetic')
        with self.assertRaises(Exception):
            self.load(fixture, KATYSHOP303_DEV_STRIPE_TEST='1')

    def test_both_checkout_methods_coexist_without_http_or_credential_output(self):
        commercial.LocalCommercialTests.isolated(self, '''
from applications.order.forms import CheckoutForm
from applications.order.stripe import Stripe, stripe_calls_enabled
from django.test import override_settings
with patch('katyshop303.local_commercial.require_local_commercial_database'):
    assert [choice[0] for choice in CheckoutForm().fields['payment_method'].choices] == ['Paypal', 'Stripe']
    assert stripe_calls_enabled()
    with override_settings(STRIPE_ENVIRONMENT='live'):
        assert not stripe_calls_enabled()
        try: Stripe()
        except ValueError: pass
        else: raise AssertionError('Live accepted')
with patch('katyshop303.local_commercial.require_local_commercial_database', side_effect=RuntimeError('wrong DB')):
    assert not stripe_calls_enabled()
''', KATYSHOP303_DEV_PAYPAL_SANDBOX='1', KATYSHOP303_DEV_STRIPE_TEST='1')

    def test_disabled_stripe_never_opens_db_or_constructs_sdk(self):
        commercial.LocalCommercialTests.isolated(self, '''
from applications.order.stripe import Stripe, stripe_calls_enabled
with patch('katyshop303.local_commercial.require_local_commercial_database', side_effect=AssertionError('DB forbidden')), patch('stripe.StripeClient', side_effect=AssertionError('SDK forbidden')):
    assert not stripe_calls_enabled()
    try: Stripe()
    except ValueError: pass
    else: raise AssertionError('Stripe active by default')
''')

