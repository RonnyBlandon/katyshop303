import re
from datetime import datetime, timedelta
from unittest.mock import patch

from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from applications.user.models import User


class PasswordRecoveryTests(TestCase):
    old_password = 'OldPassword123'
    new_password = 'NewPassword456'

    def setUp(self):
        network_guard = patch('socket.socket.connect', side_effect=AssertionError('External network call'))
        network_guard.start()
        self.addCleanup(network_guard.stop)
        self.user = self.make_user('owner@example.invalid')
        self.other = self.make_user('other@example.invalid')

    def make_user(self, email):
        user = User.objects.create_user('Test', 'Person', email, self.old_password,
                                        validation_code='ABC123')
        user.is_active = True
        user.save(update_fields=['is_active'])
        return user

    def reset_url(self, user=None, token=None):
        user = user or self.user
        return reverse('user_app:user_change_password', kwargs={
            'uidb64': urlsafe_base64_encode(force_bytes(user.pk)),
            'token': token or default_token_generator.make_token(user),
        })

    def submit_password(self, url):
        return self.client.post(url, {
            'new_password': self.new_password,
            'repeat_password': self.new_password,
        })

    def assert_original_password(self, user):
        user.refresh_from_db()
        self.assertTrue(user.check_password(self.old_password))
        self.assertFalse(user.check_password(self.new_password))

    def test_recovery_email_and_valid_token(self):
        response = self.client.post(reverse('user_app:recover_password'),
                                    {'email': self.user.email})
        self.assertRedirects(response, reverse('user_app:user_login'))
        self.assertEqual(len(mail.outbox), 1)
        link = re.search(r'href="http://testserver(/change-password/[^"]+)"',
                         mail.outbox[0].alternatives[0][0])
        self.assertIsNotNone(link)
        url = link.group(1)
        self.assertNotIn('Please verify your email address', mail.outbox[0].alternatives[0][0])
        self.assertEqual(self.client.get(url).status_code, 200)
        response = self.submit_password(url)
        self.assertRedirects(response, reverse('user_app:user_login'))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.new_password))
        self.assertEqual(self.user.validation_code, 'ABC123')
        self.assert_original_password(self.other)

    def test_unknown_and_inactive_emails_get_generic_response(self):
        inactive = User.objects.create_user('Inactive', 'Person', 'inactive@example.invalid',
                                            self.old_password, validation_code='ABC123')
        for email in ('missing@example.invalid', inactive.email):
            with self.subTest(email=email):
                response = self.client.post(reverse('user_app:recover_password'),
                                            {'email': email}, follow=True)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'If this email is registered')
        self.assertEqual(len(mail.outbox), 0)

    def test_wrong_token_does_not_change_password(self):
        url = self.reset_url(token='wrong-token')
        self.assertRedirects(self.client.get(url), reverse('user_app:user_login'))
        self.assertRedirects(self.submit_password(url), reverse('user_app:user_login'))
        self.assert_original_password(self.user)

    def test_incomplete_password_form_does_not_change_password(self):
        response = self.client.post(self.reset_url(), {'new_password': self.new_password})
        self.assertEqual(response.status_code, 200)
        self.assert_original_password(self.user)

    @override_settings(PASSWORD_RESET_TIMEOUT=1)
    def test_expired_token_does_not_change_password(self):
        with patch.object(default_token_generator, '_now',
                          return_value=datetime.now() - timedelta(seconds=10)):
            token = default_token_generator.make_token(self.user)
        url = self.reset_url(token=token)
        self.assertRedirects(self.submit_password(url), reverse('user_app:user_login'))
        self.assert_original_password(self.user)

    def test_used_token_cannot_change_password_again(self):
        url = self.reset_url()
        self.assertRedirects(self.submit_password(url), reverse('user_app:user_login'))
        self.assertRedirects(self.submit_password(url), reverse('user_app:user_login'))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.new_password))

    def test_foreign_user_id_rejects_token(self):
        token = default_token_generator.make_token(self.user)
        url = self.reset_url(user=self.other, token=token)
        self.assertRedirects(self.submit_password(url), reverse('user_app:user_login'))
        self.assert_original_password(self.user)
        self.assert_original_password(self.other)
