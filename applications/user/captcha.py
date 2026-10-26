"""Strict v3 response validation around django-recaptcha's existing transport."""
import logging
import math

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.http.request import validate_host
from django_recaptcha import client
from django_recaptcha.constants import TEST_PRIVATE_KEY, TEST_PUBLIC_KEY
from django_recaptcha.fields import ReCaptchaField
from django_recaptcha.widgets import ReCaptchaV3

logger = logging.getLogger(__name__)


class ShopReCaptchaField(ReCaptchaField):
    def __init__(self, *, action, **kwargs):
        super().__init__(widget=ReCaptchaV3(action=action, required_score=0.5), **kwargs)

    def validate(self, value):
        forms.CharField.validate(self, value)
        # Never accept the package's public test credentials in production.
        if settings.SETTINGS_MODULE == 'katyshop303.settings.prod' and (
                self.private_key in (TEST_PRIVATE_KEY, 'synthetic-local-only', '') or
                self.public_key in (TEST_PUBLIC_KEY, 'synthetic-local-only', '')):
            raise ValidationError(self.error_messages['captcha_error'], code='captcha_error')
        try:
            # remoteip is optional; do not trust forwarded headers or inspect stack frames.
            result = client.submit(recaptcha_response=value, private_key=self.private_key, remoteip='')
            score = result.extra_data.get('score')
            hostname = result.extra_data.get('hostname')
            valid = (result.is_valid is True and not result.error_codes and
                     result.action == self.widget.action and
                     type(score) in (int, float) and math.isfinite(score) and
                     self.widget.required_score <= score <= 1 and
                     isinstance(hostname, str) and bool(hostname) and
                     validate_host(hostname.lower().removesuffix('.'), settings.ALLOWED_HOSTS))
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            logger.warning('reCAPTCHA verification unavailable')
            raise ValidationError(self.error_messages['captcha_error'], code='captcha_error') from None
        if not valid:
            # Provider strings and tokens must not reach logs or form errors.
            logger.warning('reCAPTCHA verification rejected')
            raise ValidationError(self.error_messages['captcha_invalid'], code='captcha_invalid')
