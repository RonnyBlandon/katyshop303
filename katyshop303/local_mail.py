"""One SMTP boundary for the local rehearsal; never rewrite recipients."""

from smtplib import SMTPException

from django.conf import settings
from django.core.mail.backends.smtp import EmailBackend as SMTPBackend

from .local_commercial import TEST_EMAIL, TEST_ADMIN_EMAIL, require_local_commercial_database


class EmailBackend(SMTPBackend):
    def open(self):
        if getattr(settings, 'LOCAL_TEST_SMTP_ENABLED', False) is not True:
            raise SMTPException('Local test SMTP is disabled.')
        require_local_commercial_database()
        if (self.host != 'smtp.gmail.com' or self.port != 587 or
                self.use_tls is not True or self.use_ssl):
            raise SMTPException('Local test SMTP requires Gmail STARTTLS on port 587.')
        return super().open()

    def send_messages(self, email_messages):
        messages = list(email_messages or [])
        # Validate the complete batch before opening SMTP, including CC/BCC and
        # header overrides. Unclassified administrative/plain messages fail closed.
        for message in messages:
            recipients = [*message.to, *message.cc, *message.bcc]
            admin_order = getattr(message, 'local_test_kind', '') == 'order_admin'
            destination = TEST_ADMIN_EMAIL if admin_order else TEST_EMAIL
            if (not recipients or any(value != destination for value in recipients) or
                    getattr(message, 'local_test_source_email', None) != TEST_EMAIL or
                    any(name.lower() in {'to', 'cc', 'bcc', 'resent-to', 'resent-cc', 'resent-bcc'}
                        for name in message.extra_headers)):
                raise SMTPException('Local test email policy rejected the message.')
            if admin_order:
                from applications.order.models import Order
                from katyshop303.settings.base import get_secret

                require_local_commercial_database()
                if (get_secret('EMAIL') != TEST_ADMIN_EMAIL or
                        not Order.objects.filter(
                            pk=getattr(message, 'local_test_order_id', None),
                            checkout_key__isnull=False, id_user__email=TEST_EMAIL).exists()):
                    raise SMTPException('Local test administrative order policy rejected the message.')
        return super().send_messages(messages)
