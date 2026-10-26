import os

from django import forms
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils.translation import gettext_lazy as _
from katyshop303.settings.base import get_secret
# Imports forms
from applications.user.forms import UserAddressForm

# website forms
class CheckoutForm(UserAddressForm):
    terms_and_conditions = forms.BooleanField(required=True)
    name = forms.CharField(
        widget=forms.TextInput(
        attrs={'class': 'form-control', 'maxlength': '40'})
    )

    last_name = forms.CharField(
        widget=forms.TextInput(
        attrs={'class': 'form-control', 'maxlength': '40'})
    )

    additional_info = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={'class': 'input-additional-info', 'placeholder': _('Notes about your order, for example, special notes for delivery.')})
        )

    PAYMENT_METHODS = [('Paypal', 'Paypal'), ('Stripe', _('Credit or debit card'))]
    payment_method = forms.ChoiceField(
        required=True,
        choices=PAYMENT_METHODS,
        widget=forms.RadioSelect()
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        module = settings.SETTINGS_MODULE
        if module == 'katyshop303.settings.postgres_test':
            choices = self.PAYMENT_METHODS  # Synthetic provider responses in automated tests.
        else:
            choices = []
            paypal_environment = getattr(settings, 'PAYPAL_ENVIRONMENT', '')
            sandbox_ready = (module != 'katyshop303.settings.postgres_sandbox' or
                             os.environ.get('KATYSHOP303_SANDBOX_PROVIDER_CALLS') == '1')
            if (module in ('katyshop303.settings.prod', 'katyshop303.settings.postgres_sandbox')
                    and paypal_environment in ('sandbox', 'live') and sandbox_ready):
                names = (('PAYPAL_SANDBOX_CLIENT_ID', 'PAYPAL_SANDBOX_CLIENT_SECRET',
                          'PAYPAL_SANDBOX_MERCHANT_ID') if paypal_environment == 'sandbox' else
                         ('PAYPAL_CLIENT_ID', 'PAYPAL_CLIENT_SECRET', 'PAYPAL_LIVE_MERCHANT_ID'))
                try:
                    values = [get_secret(name) for name in names]
                    if all(isinstance(value, str) and value.strip() for value in values):
                        choices.append(self.PAYMENT_METHODS[0])
                except ImproperlyConfigured:
                    pass
            stripe_environment = getattr(settings, 'STRIPE_ENVIRONMENT', '')
            stripe_ready = sandbox_ready and (
                module != 'katyshop303.settings.postgres_stripe_test' or
                os.environ.get('KATYSHOP303_STRIPE_TEST_PROVIDER_CALLS') == '1')
            if (module in ('katyshop303.settings.prod', 'katyshop303.settings.postgres_sandbox',
                           'katyshop303.settings.postgres_stripe_test')
                    and stripe_environment in ('test', 'live') and stripe_ready):
                try:
                    key = get_secret(f'STRIPE_{stripe_environment.upper()}_PRIVATE_KEY')
                    if isinstance(key, str) and key.startswith(f'sk_{stripe_environment}_'):
                        choices.append(self.PAYMENT_METHODS[1])
                except ImproperlyConfigured:
                    pass
        self.fields['payment_method'].choices = choices
        self.fields['country'].empty_label = _('Choose a country')
        self.fields['state'].empty_label = _('Choose a state')
        for name, autocomplete in {
            'name': 'given-name', 'last_name': 'family-name', 'country': 'country-name',
            'state': 'address-level1', 'city': 'address-level2', 'address_1': 'address-line1',
            'address_2': 'address-line2', 'postal_code': 'postal-code',
        }.items():
            self.fields[name].widget.attrs['autocomplete'] = autocomplete
        if self.is_bound:
            for name in self.errors:
                if name in self.fields:
                    self.fields[name].widget.attrs['aria-invalid'] = 'true'
