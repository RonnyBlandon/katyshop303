"""Contact email validation through POST, with only reCAPTCHA responses mocked."""
from unittest.mock import patch

from django.conf import settings
from django.core import mail
from django.db import connection
from django.test import TestCase
from django.urls import reverse
from django_recaptcha.client import RecaptchaResponse


if settings.SETTINGS_MODULE != 'katyshop303.settings.postgres_test' or connection.vendor != 'postgresql':
    raise RuntimeError('F-15B requires the isolated PostgreSQL 18.6 settings and runner.')


def verified_contact():
    return RecaptchaResponse(True, action='contact', extra_data={'score': .9, 'hostname': 'testserver'})


class ContactEmailValidationTests(TestCase):
    def data(self, **changes):
        return {'name': 'Synthetic', 'last_name': 'Person', 'email': 'sender@example.invalid',
                'affair': 'Synthetic contact', 'message': 'Synthetic message',
                'captcha': 'synthetic-token', **changes}

    def test_direct_post_rejects_invalid_email_without_sending(self):
        with patch('django_recaptcha.client.submit', return_value=verified_contact()) as submit:
            for email in ('invalid', 'sender@', '@example.invalid'):
                with self.subTest(email=email):
                    response = self.client.post(reverse('home_app:contact'), self.data(email=email))
                    self.assertEqual(response.status_code, 200)
                    self.assertIn('email', response.context['form'].errors)
                    self.assertNotIn('captcha', response.context['form'].errors)
                    self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(submit.call_count, 3)

    def test_direct_post_accepts_valid_email_with_valid_captcha(self):
        with patch('django_recaptcha.client.submit', return_value=verified_contact()) as submit:
            response = self.client.post(reverse('home_app:contact'), self.data())
        self.assertRedirects(response, reverse('home_app:contact'))
        submit.assert_called_once()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['local@example.invalid'])
        self.assertEqual(mail.outbox[0].from_email, 'local@example.invalid')
        self.assertIn('sender@example.invalid', mail.outbox[0].body)

    def test_valid_email_does_not_bypass_missing_rejected_or_unavailable_captcha(self):
        for scenario in ('missing', 'rejected', 'timeout'):
            with self.subTest(scenario=scenario), patch('django_recaptcha.client.submit') as submit:
                submit.return_value = RecaptchaResponse(False, error_codes=['invalid-input-response'])
                if scenario == 'timeout':
                    submit.side_effect = TimeoutError('synthetic-provider-unavailable')
                response = self.client.post(reverse('home_app:contact'), self.data(
                    captcha='' if scenario == 'missing' else 'synthetic-token'))
                self.assertEqual(response.status_code, 200)
                self.assertIn('captcha', response.context['form'].errors)
                self.assertNotIn('email', response.context['form'].errors)
                self.assertEqual(len(mail.outbox), 0)
                if scenario == 'missing':
                    submit.assert_not_called()
                else:
                    submit.assert_called_once()
