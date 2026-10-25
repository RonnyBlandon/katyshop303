"""Account activation and delivery helpers, separate from password recovery."""
import logging
from smtplib import SMTPException

from django.contrib.auth.tokens import PasswordResetTokenGenerator

logger = logging.getLogger(__name__)


class ActivationTokenGenerator(PasswordResetTokenGenerator):
    key_salt = 'katyshop303.account.activation'

    def _make_hash_value(self, user, timestamp):
        return f'{super()._make_hash_value(user, timestamp)}{user.is_active}{user.validation_code}'


activation_tokens = ActivationTokenGenerator()


def valid_activation(user, token):
    # Historical six-character codes have no issuance timestamp. User.modified
    # cannot establish their age: unrelated edits can refresh it. Keep the URL
    # route, but require a newly issued signed link through the resend screen.
    return not user.is_active and activation_tokens.check_token(user, token)


def deliver_account_mail(mail):
    try:
        mail.send(fail_silently=False)
    except (SMTPException, OSError):
        # Never log addresses, links, tokens or SMTP exception contents.
        logger.warning('Account email delivery unavailable')
        return False
    return True
