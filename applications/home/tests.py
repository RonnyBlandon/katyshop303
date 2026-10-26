from unittest.mock import patch

from django.test import SimpleTestCase
from django_recaptcha.client import RecaptchaResponse

from .forms import ContactForm


class CaptchaCompatibilityTests(SimpleTestCase):
    def test_contact_form_uses_mocked_recaptcha(self):
        data = {
            'name': 'Test', 'last_name': 'Person',
            'email': 'test@example.invalid', 'affair': 'Synthetic',
            'message': 'Hello', 'captcha': 'synthetic-token',
        }
        with patch('socket.socket.connect', side_effect=AssertionError('External network call')):
            with patch('django_recaptcha.fields.client.submit',
                       return_value=RecaptchaResponse(is_valid=True, action='contact',
                           extra_data={'score': .9, 'hostname': 'testserver'})) as submit:
                form = ContactForm(data)
                self.assertTrue(form.is_valid(), form.errors)
        submit.assert_called_once()
