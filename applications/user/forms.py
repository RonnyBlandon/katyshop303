from django import forms
from django.conf import settings
from django.utils.translation import gettext_lazy as _
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password as django_validate_password
from django.core.exceptions import ValidationError
from django.contrib.auth.hashers import check_password
from .captcha import ShopReCaptchaField
# Import models
from .models import User, Country, State
# Import funtions
from .functions import validate_phone_number, validate_postal_code

class UserProfileForm(forms.ModelForm):
    current_password = forms.CharField(required=False,
    	widget = forms.PasswordInput(
            attrs= {
                'class': 'form-control'}
        )
    )
    new_password = forms.CharField(required=False,
    	widget = forms.PasswordInput(
            attrs= {
                'class': 'form-control'})
    )
    repeat_password = forms.CharField(required=False,
        widget = forms.PasswordInput(
            attrs= {
                'class': 'form-control'})
    )
    captcha = ShopReCaptchaField(action='profile')

    # Form Meta classes
    class Meta:
        model = User
        fields = [
            'name',
            'last_name',
            'phone_number',
        ]
        widgets = {'name': forms.TextInput(
            attrs = {'class': 'form-control'}
        ),
        'last_name': forms.TextInput(
            attrs = {'class': 'form-control'}
        ),
        'phone_number': forms.TextInput(
            attrs = {'class': 'form-control'}
        )}
    

        # We rewrite the __init__ function to pass the user's email to the form from the view
    def __init__(self, id_user, *args, **kwargs):
        self.id_user = id_user
        super(UserProfileForm, self).__init__(*args, **kwargs)
        for name, autocomplete in {'name': 'given-name', 'last_name': 'family-name',
                                   'phone_number': 'tel', 'current_password': 'current-password',
                                   'new_password': 'new-password', 'repeat_password': 'new-password'}.items():
            self.fields[name].widget.attrs['autocomplete'] = autocomplete

    # Validating passwords and generic phone numbers
    def clean(self):
        cleaned = super().clean()
        phone_number = cleaned.get('phone_number')
        if phone_number:
            if not validate_phone_number(phone_number):
                self.add_error('phone_number', _('The phone number cannot contain characters.'))

        # we recover the old password of the user and we verify his old password is correct
        current_password = cleaned.get('current_password')
        new_password = cleaned.get('new_password')
        repeat_password = cleaned.get('repeat_password')
        if current_password:
            user = User.objects.get(id=self.id_user)
            if not check_password(current_password, user.password):
                self.add_error('current_password', _('The current password is not correct.'))
            UserRegisterForm.validate_password(self, new_password, repeat_password, user)
        else:
            if new_password or repeat_password:
                self.add_error('current_password', _('You must add the current password.'))
        return cleaned


class UserAddressForm(forms.Form):
    country = forms.ModelChoiceField(
        queryset=Country.objects.all().values_list('name', flat=True),
        widget=forms.widgets.Select(attrs={'class': ' form-select', 'id': 'select-country'}),
        to_field_name='name'
    )
    state = forms.ModelChoiceField(
        queryset=State.objects.all().values_list('name', flat=True),
        widget=forms.widgets.Select(attrs={'class': 'form-select', 'id': 'select-state'}),
        to_field_name='name',
        required=False
    )
    city = forms.CharField(
        max_length=30,
        widget=forms.TextInput(
            attrs={'class': 'form-control', 'maxlength': '30'})   
    )
    address_1 = forms.CharField(
        max_length=60,
        widget=forms.TextInput(
            attrs={'class': 'form-control', 'maxlength': '60', 'placeholder': _('House number and street name')})   
    )
    address_2 = forms.CharField(
        max_length=60,
        required=False,
        widget=forms.TextInput(
            attrs={'class': 'form-control mt-3', 'maxlength': '60', 
                   'placeholder': _('Apt, suite, unit, building, floor, etc.')})   
    )
    postal_code = forms.CharField(
        max_length=10,
        widget=forms.TextInput(
            attrs={'class': 'form-control', 'maxlength': '10'})   
    )

    # We validate the inputs country, state and postal code
    def clean(self):
        cleaned = super().clean()
        country = cleaned.get('country')
        if not country:
            return cleaned
        country_object = Country.objects.filter(name=country).first()
        if not country_object:
            self.add_error('country', _('Please choose a country from the list.'))

        if country == "United States":
            if not State.objects.filter(name=cleaned.get('state'), country=country_object).exists():
                self.add_error('state', _('This field is required for %(country)s') % {'country': country})
        elif country != 'Puerto Rico' and cleaned.get('state'):
            if not State.objects.filter(name=cleaned['state'], country=country_object).exists():
                self.add_error('state', _('Please choose a state for the selected country.'))
        # If Puerto Rico is selected, it is saved in None
        if country == "Puerto Rico":
            cleaned['state'] = None

        postal_code = cleaned.get("postal_code")
        if postal_code:
            if not validate_postal_code(postal_code):
                self.add_error('postal_code', _('Please enter a valid postcode.'))
        return cleaned


PASSWORD_GUIDANCE = _('Use at least 8 characters with an uppercase letter, a lowercase letter and a number. No spaces. Avoid common passwords and your personal details.')


class AuthFormMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        autocomplete = {'name': 'given-name', 'last_name': 'family-name', 'email': 'email',
                        'password': 'current-password', 'new_password': 'new-password',
                        'repeat_password': 'new-password'}
        for name, field in self.fields.items():
            if name != 'captcha':
                field.widget.attrs.update({'class': 'form-control',
                    'autocomplete': autocomplete.get(name, 'off')})


class UserRegisterForm(AuthFormMixin, forms.ModelForm):
    password = forms.CharField(strip=False, label=_('Password'), widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))
    repeat_password = forms.CharField(strip=False, label=_('Confirm password'), widget=forms.PasswordInput)
    captcha = ShopReCaptchaField(action='register')

    class Meta:
        model = User
        fields = ['name', 'last_name', 'email']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['password'].widget.attrs['autocomplete'] = 'new-password'
        self.fields['password'].help_text = PASSWORD_GUIDANCE
        self.fields['name'].label = _('First name')
        self.fields['last_name'].label = _('Last name')
        self.fields['email'].label = _('Email')

    def clean_email(self):
        email = User.objects.normalize_email(self.cleaned_data['email'].strip()).casefold()
        return email

    def validate_unique(self):
        # The view checks email under the registration lock. A public form error
        # here would disclose which addresses have accounts. Keep the DB constraint.
        exclude = self._get_validation_exclusions()
        exclude.add('email')
        try:
            self.instance.validate_unique(exclude=exclude)
        except ValidationError as exc:
            self._update_errors(exc)

    # Also used by the existing profile editor. Preserve its complexity rules.
    def validate_password(self, new_password, repeat_password, user=None):
        if not new_password or not repeat_password:
            self.add_error('repeat_password', _('Enter and confirm your new password.'))
            return
        if new_password != repeat_password:
            self.add_error('repeat_password', _('Passwords do not match.'))
        rules = [(len(new_password) < 8, _('The password must contain at least 8 characters.')),
                 (any(c.isspace() for c in new_password), _('The password must not contain spaces.')),
                 (not any(c.islower() for c in new_password), _('The password must contain at least one lowercase letter.')),
                 (not any(c.isupper() for c in new_password), _('The password must contain at least one upper case.')),
                 (not any(c.isnumeric() for c in new_password), _('The password must contain at least one number.'))]
        for invalid, message in rules:
            if invalid:
                self.add_error('repeat_password', message)
        try:
            django_validate_password(new_password, user)
        except ValidationError as exc:
            self.add_error('repeat_password', exc)

    def clean(self):
        cleaned = super().clean()
        password, repeat = cleaned.get('password'), cleaned.get('repeat_password')
        if password and repeat:
            candidate = User(name=cleaned.get('name', ''), last_name=cleaned.get('last_name', ''),
                             email=cleaned.get('email', ''))
            self.validate_password(password, repeat, candidate)
        return cleaned


class UserLoginForm(AuthFormMixin, forms.Form):
    email = forms.EmailField(max_length=60, label=_('Email'))
    password = forms.CharField(strip=False, label=_('Password'), widget=forms.PasswordInput)
    captcha = ShopReCaptchaField(action='login')

    def __init__(self, *args, request=None, **kwargs):
        self.request = request
        self.user_cache = None
        super().__init__(*args, **kwargs)
        if (request is not None and
                settings.SETTINGS_MODULE in ('katyshop303.settings.postgres_sandbox',
                                            'katyshop303.settings.postgres_stripe_test') and
                getattr(settings, 'SANDBOX_LOCAL_CAPTCHA', False) and
                request.META.get('REMOTE_ADDR') in ('127.0.0.1', '::1') and
                request.get_host() in ('127.0.0.1:8000', 'localhost:8000')):
            self.fields['captcha'] = forms.CharField(widget=forms.HiddenInput, initial='f06b-local-only')

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('email') and cleaned.get('password'):
            self.user_cache = authenticate(self.request, email=cleaned['email'], password=cleaned['password'])
            if self.user_cache is None:
                raise forms.ValidationError(_('The user data is not correct.'))
        return cleaned


class EmailPasswordForm(AuthFormMixin, forms.Form):
    email = forms.EmailField(max_length=60, label=_('Email'))


class UserVerificationResendForm(EmailPasswordForm):
    pass


class ChangePasswordForm(AuthFormMixin, forms.Form):
    new_password = forms.CharField(strip=False, label=_('New password'), widget=forms.PasswordInput)
    repeat_password = forms.CharField(strip=False, label=_('Confirm new password'), widget=forms.PasswordInput)

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        self.fields['new_password'].help_text = PASSWORD_GUIDANCE

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('new_password') and cleaned.get('repeat_password'):
            UserRegisterForm.validate_password(self, cleaned['new_password'], cleaned['repeat_password'], self.user)
        return cleaned
