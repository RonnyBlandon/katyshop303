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

# SiteVerify codes: https://developers.google.com/recaptcha/docs/verify
# Quota response: https://developers.google.com/recaptcha/docs/faq
SITEVERIFY_FAILURES = {
    'missing-input-secret': 'missing-input-secret',
    'invalid-input-secret': 'invalid-input-secret',
    # Additional provider code; not listed in Google's SiteVerify reference table.
    'invalid-keys': 'invalid-keys',
    'missing-input-response': 'missing-input-response',
    'invalid-input-response': 'invalid-input-response',
    'bad-request': 'bad-request',
    'timeout-or-duplicate': 'timeout-or-duplicate',
    'Over free quota.': 'quota_exceeded',
}


class ShopReCaptchaField(ReCaptchaField):
    def __init__(self, *, action, **kwargs):
        super().__init__(widget=ReCaptchaV3(action=action, required_score=0.5), **kwargs)

    def validate(self, value):
        forms.CharField.validate(self, value)
        if getattr(settings, 'HISTORICAL_DATA', False):
            raise ValidationError(self.error_messages['captcha_error'], code='captcha_error')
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
            # Only fixed categories are logged; provider text may contain secrets.
            if result.error_codes:
                if isinstance(result.error_codes, (list, tuple)):
                    failure = ', '.join(sorted({
                        SITEVERIFY_FAILURES.get(code, 'provider_error_unknown')
                        if isinstance(code, str) else 'provider_error_unknown'
                        for code in result.error_codes
                    }))
                else:
                    failure = 'provider_error_unknown'
            elif result.is_valid is not True:
                failure = 'invalid_token'
            elif result.action != self.widget.action:
                failure = 'action_mismatch'
            elif not (type(score) in (int, float) and math.isfinite(score) and
                      self.widget.required_score <= score <= 1):
                failure = 'score_rejected'
            elif not (isinstance(hostname, str) and bool(hostname) and
                      validate_host(hostname.lower().removesuffix('.'), settings.ALLOWED_HOSTS)):
                failure = 'hostname_mismatch'
            else:
                failure = None
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            logger.warning('reCAPTCHA verification unavailable')
            raise ValidationError(self.error_messages['captcha_error'], code='captcha_error') from None
        if failure:
            # Provider strings and tokens must not reach logs or form errors.
            logger.warning('reCAPTCHA verification rejected: %s', failure)
            raise ValidationError(self.error_messages['captcha_invalid'], code='captcha_invalid')
