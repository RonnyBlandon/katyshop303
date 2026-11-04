"""Database-free v3 regressions with mocked provider responses."""
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, override_settings
from django_recaptcha.client import RecaptchaResponse
from django_recaptcha.constants import TEST_PRIVATE_KEY

from applications.user.captcha import ShopReCaptchaField


@override_settings(ALLOWED_HOSTS=['localhost'],
                   RECAPTCHA_PUBLIC_KEY='synthetic-public',
                   RECAPTCHA_PRIVATE_KEY='synthetic-private')
class CaptchaValidationTests(SimpleTestCase):
    def setUp(self):
        guard = patch('socket.socket.connect', side_effect=AssertionError('Network forbidden'))
        guard.start()
        self.addCleanup(guard.stop)
        self.field = ShopReCaptchaField(action='register')

    def response(self, **extra):
        return RecaptchaResponse(True, action='register',
                                 extra_data={'score': .9, 'hostname': 'localhost', **extra})

    def test_missing_token_never_calls_provider(self):
        with patch('django_recaptcha.client.submit') as submit:
            for value in ('', None):
                with self.assertRaises(ValidationError):
                    self.field.clean(value)
            submit.assert_not_called()

    def test_valid_token_and_threshold_boundary(self):
        for score in (.5, .9, 1):
            with self.subTest(score=score), patch('django_recaptcha.client.submit',
                    return_value=self.response(score=score)) as submit:
                self.assertEqual(self.field.clean('synthetic-token'), 'synthetic-token')
                self.assertEqual(submit.call_args.kwargs['private_key'], 'synthetic-private')

    def test_rejection_categories_do_not_expose_provider_data(self):
        cases = [
            (RecaptchaResponse(False), 'invalid_token'),
            (RecaptchaResponse(False, error_codes=['timeout-or-duplicate']), 'timeout-or-duplicate'),
            (RecaptchaResponse(False, error_codes=['invalid-input-secret']), 'invalid-input-secret'),
            (RecaptchaResponse(False, error_codes=['invalid-input-response']), 'invalid-input-response'),
            (RecaptchaResponse(False, error_codes=['PRIVATE PROVIDER TEXT']), 'provider_error_unknown'),
            (self.response(score=.49), 'score_rejected'),
            (self.response(hostname='PRIVATE.invalid'), 'hostname_mismatch'),
            (RecaptchaResponse(True, action='PRIVATE ACTION', extra_data={
                'score': .9, 'hostname': 'localhost'}), 'action_mismatch'),
        ]
        for result, category in cases:
            with self.subTest(category=category), patch('django_recaptcha.client.submit', return_value=result):
                with self.assertLogs('applications.user.captcha', 'WARNING') as logs, self.assertRaises(ValidationError) as caught:
                    self.field.clean('PRIVATE TOKEN')
                self.assertEqual(logs.records[0].getMessage(), 'reCAPTCHA verification rejected: ' + category)
                self.assertNotIn('PRIVATE', str(caught.exception))
                self.assertNotIn('synthetic-private', str(logs.output))

    def test_each_official_siteverify_code_is_logged_explicitly(self):
        for code in ('missing-input-secret', 'invalid-input-secret',
                     'missing-input-response', 'invalid-input-response',
                     'bad-request', 'timeout-or-duplicate'):
            with self.subTest(code=code), patch('django_recaptcha.client.submit',
                    return_value=RecaptchaResponse(False, error_codes=[code])):
                with self.assertLogs('applications.user.captcha', 'WARNING') as logs, self.assertRaises(ValidationError):
                    self.field.clean('PRIVATE TOKEN')
                self.assertEqual(logs.records[0].getMessage(), 'reCAPTCHA verification rejected: ' + code)

    def test_documented_quota_response_rejects_even_success_and_high_score(self):
        for success in (True, False):
            result = self.response(score=.9)
            result.is_valid = success
            result.error_codes = ['Over free quota.']
            with self.subTest(success=success), patch('django_recaptcha.client.submit', return_value=result):
                with self.assertLogs('applications.user.captcha', 'WARNING') as logs, self.assertRaises(ValidationError):
                    self.field.clean('PRIVATE TOKEN')
                self.assertEqual(logs.records[0].getMessage(), 'reCAPTCHA verification rejected: quota_exceeded')

    def test_invalid_keys_is_identified_without_accepting_the_response(self):
        for success in (True, False):
            result = self.response()
            result.is_valid = success
            result.error_codes = ['invalid-keys']
            with self.subTest(success=success), patch('django_recaptcha.client.submit', return_value=result):
                with self.assertLogs('applications.user.captcha', 'WARNING') as logs, self.assertRaises(ValidationError) as caught:
                    self.field.clean('PRIVATE TOKEN')
                self.assertEqual(logs.records[0].getMessage(), 'reCAPTCHA verification rejected: invalid-keys')
                self.assertNotIn('invalid-keys', str(caught.exception))

    def test_mixed_codes_log_all_allowed_causes_without_arbitrary_text(self):
        result = self.response()
        result.error_codes = ['PRIVATE\nTOKEN', 'bad-request', 'Over free quota.',
                              'missing-input-secret', 'bad-request']
        with patch('django_recaptcha.client.submit', return_value=result):
            with self.assertLogs('applications.user.captcha', 'WARNING') as logs, self.assertRaises(ValidationError):
                self.field.clean('PRIVATE TOKEN')
        self.assertEqual(logs.records[0].getMessage(), 'reCAPTCHA verification rejected: '
                         'bad-request, missing-input-secret, provider_error_unknown, quota_exceeded')

    def test_malformed_codes_and_near_matches_are_not_logged(self):
        for codes in ('bad-request', {'bad-request': 'PRIVATE'},
                      ['PRIVATE bad-request'], ['Over free quota. PRIVATE'],
                      ['over free quota.'], ['invalid-keys PRIVATE'], ['INVALID-KEYS'],
                      [None, 123, ['PRIVATE'], {'PRIVATE': 'TOKEN'}]):
            result = self.response()
            result.error_codes = codes
            with self.subTest(codes=codes), patch('django_recaptcha.client.submit', return_value=result):
                with self.assertLogs('applications.user.captcha', 'WARNING') as logs, self.assertRaises(ValidationError):
                    self.field.clean('PRIVATE TOKEN')
                self.assertEqual(logs.records[0].getMessage(),
                                 'reCAPTCHA verification rejected: provider_error_unknown')

    def test_invalid_scores_and_hosts_remain_rejected(self):
        results = [self.response(score=score) for score in
                   (None, True, '0.9', -.1, 1.1, float('nan'), float('inf'), 10**400)]
        results += [self.response(hostname=host) for host in (None, '', 'localhost.evil.invalid')]
        for result in results:
            with self.subTest(result=result.extra_data), patch('django_recaptcha.client.submit', return_value=result):
                with self.assertRaises(ValidationError):
                    self.field.clean('synthetic-token')

    def test_provider_warning_rejects_even_success(self):
        result = self.response()
        result.error_codes = ['PRIVATE quota warning']
        with patch('django_recaptcha.client.submit', return_value=result), self.assertRaises(ValidationError):
            self.field.clean('synthetic-token')

    def test_transport_and_malformed_responses_fail_closed(self):
        for error in (TimeoutError('PRIVATE'), ValueError('PRIVATE'), TypeError('PRIVATE')):
            with self.subTest(error=type(error)), patch('django_recaptcha.client.submit', side_effect=error):
                with self.assertLogs('applications.user.captcha', 'WARNING') as logs, self.assertRaises(ValidationError):
                    self.field.clean('synthetic-token')
                self.assertEqual(logs.records[0].getMessage(), 'reCAPTCHA verification unavailable')
        with patch('django_recaptcha.client.submit', return_value=None), self.assertRaises(ValidationError):
            self.field.clean('synthetic-token')

    def test_reused_token_is_verified_again_and_rejected(self):
        with patch('django_recaptcha.client.submit', side_effect=[self.response(),
                RecaptchaResponse(False, error_codes=['timeout-or-duplicate'])]) as submit:
            self.field.clean('synthetic-token')
            with self.assertRaises(ValidationError):
                self.field.clean('synthetic-token')
            self.assertEqual(submit.call_count, 2)

    @override_settings(SETTINGS_MODULE='katyshop303.settings.prod')
    def test_production_rejects_library_test_credentials_before_network(self):
        self.field.private_key = TEST_PRIVATE_KEY
        with patch('django_recaptcha.client.submit') as submit, self.assertRaises(ValidationError):
            self.field.clean('synthetic-token')
        submit.assert_not_called()
