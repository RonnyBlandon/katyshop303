import os
from decimal import Decimal

from django import forms
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.validators import MaxLengthValidator
from django.utils.translation import gettext_lazy as _
from katyshop303.settings.base import get_secret
# Imports forms
from applications.user.forms import UserAddressForm
from .stripe import stripe_calls_enabled, stripe_private_key_valid
from .models import OrderAddress

# website forms
class CheckoutForm(UserAddressForm):
    terms_and_conditions = forms.BooleanField(required=True)
    name = forms.CharField(
        max_length=40,
        widget=forms.TextInput(
        attrs={'class': 'form-control', 'maxlength': '40'})
    )

    last_name = forms.CharField(
        max_length=40,
        widget=forms.TextInput(
        attrs={'class': 'form-control', 'maxlength': '40'})
    )

    additional_info = forms.CharField(
        required=False, max_length=1000,
        widget=forms.Textarea(
            attrs={'class': 'input-additional-info', 'placeholder': _('Notes about your order, for example, special notes for delivery.')})
        )

    PAYMENT_METHODS = [('Paypal', 'Paypal'), ('Stripe', _('Credit or debit card'))]
    payment_method = forms.ChoiceField(
        required=True,
        choices=PAYMENT_METHODS,
        widget=forms.RadioSelect()
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('name') and cleaned.get('last_name'):
            full_name = f"{cleaned['name']} {cleaned['last_name']}"
            limit = OrderAddress._meta.get_field('name').max_length
            try:
                MaxLengthValidator(limit)(full_name)
            except ValidationError as exc:
                self.add_error('last_name', exc)
        return cleaned

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        module = settings.SETTINGS_MODULE
        if module == 'katyshop303.settings.postgres_test':
            choices = self.PAYMENT_METHODS  # Synthetic provider responses in automated tests.
        else:
            choices = []
            paypal_environment = getattr(settings, 'PAYPAL_ENVIRONMENT', '')
            sandbox_ready = ((module != 'katyshop303.settings.postgres_sandbox' or
                              os.environ.get('KATYSHOP303_SANDBOX_PROVIDER_CALLS') == '1') and
                             (module != 'katyshop303.settings.dev' or
                              getattr(settings, 'LOCAL_PAYPAL_SANDBOX_ENABLED', False) is True))
            if (module in ('katyshop303.settings.prod', 'katyshop303.settings.postgres_sandbox',
                           'katyshop303.settings.dev')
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
            stripe_ready = stripe_calls_enabled()
            if (module in ('katyshop303.settings.prod', 'katyshop303.settings.postgres_sandbox',
                           'katyshop303.settings.postgres_stripe_test', 'katyshop303.settings.dev')
                    and stripe_environment in ('test', 'live') and stripe_ready):
                try:
                    key = get_secret(f'STRIPE_{stripe_environment.upper()}_PRIVATE_KEY')
                    if stripe_private_key_valid(key, stripe_environment):
                        choices.append(self.PAYMENT_METHODS[1])
                except ImproperlyConfigured:
                    pass
        self.fields['payment_method'].choices = choices
        if len(choices) == 1 and not self.is_bound:
            self.initial.setdefault('payment_method', choices[0][0])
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

class RefundForm(forms.Form):
    request_id = forms.UUIDField(widget=forms.HiddenInput)
    amount = forms.DecimalField(max_digits=8, decimal_places=2, min_value=Decimal('0.01'),
                                label=_('Refund amount (USD)'))
    reason = forms.CharField(max_length=255, label=_('Refund reason'), widget=forms.Textarea(attrs={'rows': 3}))
    confirm = forms.BooleanField(label=_('I confirm the refund of this amount through PayPal.'))

    def __init__(self, *args, order, remaining, **kwargs):
        from uuid import uuid4
        from .refund_service import returned_quantities
        super().__init__(*args, **kwargs)
        self.fields['request_id'].initial = uuid4()
        self.fields['amount'].initial = remaining
        self.fields['amount'].help_text = _('Enter the remaining total for a full refund or a smaller amount for a partial refund.')
        self.items = list(order.order_items.all())
        used = returned_quantities(order)
        for item in self.items:
            limit = max(0, item.amount - used[str(item.pk)])
            if item.product_id and limit:
                self.fields[f'return_{item.pk}'] = forms.IntegerField(
                    label=f'{item.product_name} — ' + str(_('Units to restock')),
                    min_value=0, max_value=limit, initial=0, required=False,
                    help_text=_('Only enter units not shipped or physically returned.'))

    def stock_returns(self):
        return {str(i.pk): self.cleaned_data[f'return_{i.pk}']
                for i in self.items if self.cleaned_data.get(f'return_{i.pk}')}
