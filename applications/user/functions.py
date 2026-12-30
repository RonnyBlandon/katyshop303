"""Extra python functions for the users application."""
import secrets
import string
import re
from django.core.mail import EmailMultiAlternatives
from django.template.loader import get_template
from django.utils.html import strip_tags
from katyshop303.settings.base import get_secret
from .authentication import deliver_account_mail

# Function that generates user validation codes when you activate your account or every time you want 
# to change your forgotten password
def code_generator(size=6, chars=string.ascii_uppercase + string.digits):
    return ''.join(secrets.choice(chars) for _ in range(size))


def notification_admin_by_mail(affair: str, message: str):
    # We send an event notification email
    email_remitente = get_secret("EMAIL")
    return deliver_account_mail(EmailMultiAlternatives(
        subject=affair, body=message, from_email=email_remitente, to=[email_remitente]))


#Funtion to send the emails with html format to the user
def create_html_mail(user_email, subject, template_name, context, *, source_email=None):
    template = get_template(template_name)
    content = template.render(context)

    message = EmailMultiAlternatives(
        subject=subject,
        body=strip_tags(content) + '\n' + context.get('absolute_url', ''),
        from_email=get_secret("EMAIL"),
        to=[
            user_email
        ],
        cc=[]
    )

    message.attach_alternative(content, 'text/html')
    message.local_test_source_email = source_email if source_email is not None else user_email
    if template_name == 'send_email/email-verification-user.html':
        message.local_test_kind = 'account_auth'
    return message


# This function only validates generic phone numbers
def validate_phone_number(phone_number: str):
  
    regex = r"^\+?\s?(\d|\s|\-)+$"
    coincidence = re.match(regex, phone_number)
    if coincidence:
        return True
    else:
        return False
    

def validate_postal_code(postal_code: str):
  
    regex = r'^\d{5}(\-\d{4})?$'
    coincidence = re.match(regex, postal_code)
    if coincidence:
        return True
    else:
        return False
