from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.tokens import default_token_generator
from django.db import transaction, connection, IntegrityError
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
import hashlib
from django.db.models import Prefetch
from django.utils.functional import cached_property
from django.core.exceptions import ValidationError
from django.http import HttpResponseRedirect
from django.shortcuts import redirect
from django.urls import reverse_lazy, reverse
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import View, TemplateView, ListView, DetailView, FormView
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.utils.translation import gettext_lazy as _
# import of file functions
from .functions import code_generator, create_html_mail, notification_admin_by_mail
from .authentication import activation_tokens, valid_activation, deliver_account_mail
from applications.cart.shopping_cart import ShoppingCartCookies
#import models
from .models import User, Address, Country, State
from applications.order.models import Order, OrderAddress, Tracking
from .account import account_orders, present_order, safe_tracking_url
from applications.cart.models import Cart
from applications.points.models import PointsHistory
# import forms
from .forms import (UserLoginForm, UserRegisterForm, EmailPasswordForm, ChangePasswordForm, 
UserVerificationResendForm, UserProfileForm, UserAddressForm
)
# Create your views here.

class UserProfileView(LoginRequiredMixin, FormView):
    template_name = 'user/user-profile.html'
    form_class = UserProfileForm
    login_url = reverse_lazy('user_app:user_login')
    success_url = reverse_lazy('user_app:user_profile')

    def get_initial(self):
        initial = super().get_initial()
        initial['name'] = self.request.user.name
        initial['last_name'] = self.request.user.last_name
        initial['phone_number'] = self.request.user.phone_number
        return initial

    def get_form_kwargs(self):
        kwargs = super(UserProfileView, self).get_form_kwargs()
        kwargs.update({
            'id_user': self.request.user.id
        })
        return kwargs

    def form_valid(self, form):
        current_password = form.cleaned_data['current_password']
        new_password = form.cleaned_data['new_password']
        repeat_password = form.cleaned_data['repeat_password']
        user = self.request.user

        if current_password and new_password and repeat_password:
            authenticated_user = authenticate(
                email=user.email,
                password=form.cleaned_data['current_password']
            )
            if authenticated_user:
                user.name = form.cleaned_data['name']
                user.last_name = form.cleaned_data['last_name']
                user.phone_number = form.cleaned_data['phone_number']
                user.set_password(new_password)
                user.save()

                messages.add_message(request=self.request, level=messages.SUCCESS, message=_('The data has been saved successfully.'))
                messages.add_message(request=self.request, level=messages.SUCCESS, message=_('Password has been changed, please log in.'))

                # Enviamos un correo notificando al email del administrador que se ha creado una cuenta de usuario.
                affair_admin = "USUARIO HA CAMBIADO SU CONTRASEÑA."
                message_admin = f"Un usuario ha cambiado su contraseña y actualizado sus datos. \n\n ID: {user.id} \n Name: {user.name} {user.last_name} \n Email: {user.email}"
                notification_admin_by_mail(affair_admin, message_admin)

                logout(self.request)
                return super(UserProfileView, self).form_valid(form)
            else:
                messages.add_message(request=self.request, level=messages.ERROR, message=_('Password authentication failed. Sign in again.'))
                logout(self.request)
                return super(UserProfileView, self).form_valid(form)

        user.name = form.cleaned_data['name']
        user.last_name = form.cleaned_data['last_name']
        user.phone_number = form.cleaned_data['phone_number']
        user.save()
        messages.add_message(request=self.request, level=messages.SUCCESS, message=_('The data has been saved successfully.'))
        return super(UserProfileView, self).form_valid(form)


class UserAddressView(LoginRequiredMixin, FormView):
    template_name = 'user/user-address.html'
    form_class = UserAddressForm
    login_url = reverse_lazy('user_app:user_login')
    success_url = reverse_lazy('user_app:user_address')

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.fields['country'].empty_label = _('Choose a country')
        form.fields['state'].empty_label = _('Choose a state')
        for name, autocomplete in {'country': 'country-name', 'state': 'address-level1',
                                   'city': 'address-level2', 'address_1': 'address-line1',
                                   'address_2': 'address-line2', 'postal_code': 'postal-code'}.items():
            form.fields[name].widget.attrs['autocomplete'] = autocomplete
        return form

    @cached_property
    def saved_addresses(self):
        return list(Address.objects.filter(id_user=self.request.user).select_related(
            'country', 'state').order_by('pk'))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['saved_addresses'] = self.saved_addresses
        return context

    def get_initial(self):
        initial = super().get_initial()
        address = self.saved_addresses[0] if self.saved_addresses else None
        if address:
            initial['country'] = address.country.name
            initial['state'] = address.state.name if address.state else None
            initial['city'] = address.city
            initial['address_1'] = address.address_1
            initial['address_2'] = address.address_2
            initial['postal_code'] = address.postal_code
        
        return initial  

    def form_valid(self, form):
        country = Country.objects.get(name=form.cleaned_data['country'])
        state = form.cleaned_data['state']
        if state:
            state = State.objects.get(name=state, country=country)

        if not self.saved_addresses:
            Address.objects.create_address_user(self.request.user, country, state, form.cleaned_data['city'], 
            form.cleaned_data['address_1'], form.cleaned_data['address_2'], form.cleaned_data['postal_code']
        )
        else:
            # The existing editor targets the first address. Preserve other saved rows.
            Address.objects.filter(pk=self.saved_addresses[0].pk, id_user=self.request.user).update(
                country=country, state=state, city=form.cleaned_data['city'],
                address_1=form.cleaned_data['address_1'], address_2=form.cleaned_data['address_2'],
                postal_code=form.cleaned_data['postal_code'])

        messages.add_message(request=self.request, level=messages.SUCCESS, message=_('The data has been saved successfully.'))
        return super(UserAddressView, self).form_valid(form)


class UserOrderView(LoginRequiredMixin, ListView):
    template_name = 'order/orders.html'
    model = Order
    paginate_by = 20
    ordering = '-created'
    login_url = reverse_lazy('user_app:user_login')

    def get_queryset(self):
        return account_orders(Order.objects.filter(id_user=self.request.user)).order_by('-created', '-pk')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        for order in context['order_list']:
            present_order(order)
        return context


class OrderDetailsView(LoginRequiredMixin, DetailView):
    template_name = 'order/order_details.html'
    model = Order
    login_url = reverse_lazy('user_app:user_login')

    def get_queryset(self):
        return account_orders(super().get_queryset().filter(id_user=self.request.user)).prefetch_related(
            Prefetch('order_items', to_attr='display_items'),
            Prefetch('order_address', queryset=OrderAddress.objects.select_related(
                'country', 'state').order_by('pk'), to_attr='display_addresses'),
            Prefetch('order_tracking', queryset=Tracking.objects.select_related(
                'shipping_company').order_by('-shipping_date', '-pk'), to_attr='display_tracking'))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        present_order(self.object)
        for tracking in self.object.display_tracking:
            tracking.safe_url = safe_tracking_url(tracking.tracking_link)
        return context


class UserPointView(LoginRequiredMixin, ListView):
    template_name = 'points/points.html'
    model = PointsHistory
    paginate_by = 20
    ordering = '-date'
    login_url = reverse_lazy('user_app:user_login')

    def get_queryset(self):
        queryset = PointsHistory.objects.filter(user_points__id_user=self.request.user).select_related(
            'id_order').order_by('-date', '-pk')
        return queryset


@method_decorator(never_cache, name='dispatch')
class AuthPageMixin:
    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch(request, *args, **kwargs)
        response['Referrer-Policy'] = 'same-origin'
        return response


def activation_mail(request, user):
    path = reverse('user_app:user_verification', kwargs={
        'id': user.pk, 'code': activation_tokens.make_token(user)})
    return create_html_mail(user_email=user.email, subject=_('Verify your email'),
        template_name='send_email/email-verification-user.html', context={
            'absolute_url': request.build_absolute_uri(path),
            'message_context': _('Confirm your email to finish setting up your account.'),
            'btn_text': _('Verify Email')})


class UserRegisterView(AuthPageMixin, FormView):
    template_name = 'user/register.html'
    form_class = UserRegisterForm
    success_url = reverse_lazy('user_app:user_thank_you')

    def form_valid(self, form):
        email = form.cleaned_data['email']
        try:
            with transaction.atomic():
                # Serialize normalized registrations, including mixed-case repeats.
                if connection.vendor == 'postgresql':
                    key = int.from_bytes(hashlib.sha256(email.encode()).digest()[:8], signed=True)
                    with connection.cursor() as cursor:
                        cursor.execute('SELECT pg_advisory_xact_lock(%s)', [key])
                if User.objects.filter(email__iexact=email).exists():
                    form.add_error('email', _('An account with this email already exists.'))
                    return self.form_invalid(form)
                user = User.objects.create_user(form.cleaned_data['name'], form.cleaned_data['last_name'],
                    email, form.cleaned_data['password'], validation_code=code_generator())
                Cart.objects.create_cart(subtotal=0, total=0, user=user)
        except IntegrityError:
            form.add_error('email', _('An account with this email already exists.'))
            return self.form_invalid(form)
        if not deliver_account_mail(activation_mail(self.request, user)):
            messages.warning(self.request, _('Email delivery is temporarily unavailable. Please try resending in a minute.'))
        notification_admin_by_mail('NUEVA CUENTA DE USUARIO.',
                                   f'Se ha creado una cuenta sin verificar. ID: {user.pk}')
        return super().form_valid(form)


class UserLoginView(AuthPageMixin, FormView):
    template_name = 'user/login.html'
    form_class = UserLoginForm
    success_url = reverse_lazy('user_app:user_orders')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['request'] = self.request
        return kwargs

    def get(self, request, *args, **kwargs):
        if self.kwargs.get('page') == 'checkout':
            request.session['auth_return'] = reverse('order_app:checkout')
        return super().get(request, *args, **kwargs)

    def get_success_url(self):
        target = (self.request.POST.get('next') or self.request.GET.get('next') or
                  self.request.session.get('auth_return', ''))
        if self.kwargs.get('page') == 'checkout':
            return reverse('order_app:checkout')
        if target and url_has_allowed_host_and_scheme(target, {self.request.get_host()},
                                                       require_https=self.request.is_secure()):
            return target
        return super().get_success_url()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['next'] = self.request.POST.get('next', self.request.GET.get('next', ''))
        context['checkout_login'] = self.kwargs.get('page') == 'checkout' or bool(self.request.session.get('auth_return'))
        return context

    def form_valid(self, form):
        user = form.user_cache
        cart = ShoppingCartCookies(self.request)
        try:
            cart.cookie_cart_to_database(user.id)
        except ValidationError as exc:
            form.add_error(None, exc)
            return self.form_invalid(form)
        login(self.request, user)
        response = super().form_valid(form)
        self.request.session.pop('auth_return', None)
        response.delete_cookie('cart')
        return response


class LogoutView(View):
    http_method_names = ['post', 'options']

    def post(self, request, *args, **kwargs):
        logout(request)
        return HttpResponseRedirect(
            reverse('user_app:user_login')
        )


class CodeVerificationView(AuthPageMixin, TemplateView):
    template_name = 'user/activation.html'

    def token_user(self, lock=False):
        users = User.objects.select_for_update() if lock else User.objects
        user = users.filter(pk=self.kwargs['id']).first()
        return user if user and valid_activation(user, self.kwargs['code']) else None

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['valid_link'] = bool(self.token_user())
        return context

    def post(self, request, *args, **kwargs):
        with transaction.atomic():
            user = self.token_user(lock=True)
            if user:
                user.is_active = True
                user.validation_code = code_generator()
                user.save(update_fields=['is_active', 'validation_code', 'modified'])
        if user:
            notification_admin_by_mail('SE HA VERIFICADO UNA CUENTA DE USUARIO',
                                       f'Se verificó una cuenta de usuario. ID: {user.pk}')
            messages.success(request, _('The account has been activated successfully, you can now login.'))
            return redirect('user_app:user_login')
        return self.get(request, *args, **kwargs)


class UserThankYouView(AuthPageMixin, TemplateView):
    template_name = 'user/Thanks-for-register.html'


class UserVerificationResendView(AuthPageMixin, FormView):
    template_name = 'user/resend-user-verification.html'
    form_class = UserVerificationResendForm
    success_url = reverse_lazy('user_app:user_resend_email')

    def form_valid(self, form):
        mail = None
        with transaction.atomic():
            users = list(User.objects.select_for_update().filter(email__iexact=form.cleaned_data['email']))
            if len(users) == 1:
                user = users[0]
                if not user.is_active and (timezone.now() - user.modified).total_seconds() >= 60:
                    user.validation_code = code_generator()
                    user.save(update_fields=['validation_code', 'modified'])
                    mail = activation_mail(self.request, user)
        if mail:
            deliver_account_mail(mail)
        messages.success(self.request, _('If this email needs verification, an activation link has been sent. Please wait a minute before trying again.'))
        return super().form_valid(form)


class RecoverAccountView(AuthPageMixin, FormView):
    template_name = 'user/forgot-password.html'
    form_class = EmailPasswordForm
    success_url = reverse_lazy('user_app:user_login')

    def form_valid(self, form):
        email = form.cleaned_data['email']
        users = list(User.objects.filter(email__iexact=email, is_active=True))
        user = users[0] if len(users) == 1 else None
        if user:
            uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
            token = default_token_generator.make_token(user)
            path = reverse('user_app:user_change_password', kwargs={
                'uidb64': uidb64, 'token': token,
            })
            mail = create_html_mail(
                user_email=user.email,
                subject=_("ACCOUNT RECOVERY"),
                template_name='send_email/email-verification-user.html',
                context={
                    'absolute_url': self.request.build_absolute_uri(path),
                    'password_reset': True,
                    'message_context': _("You need this link to change your password."),
                    'btn_text': _("Change Password"),
                },
            )
            deliver_account_mail(mail)
        messages.success(self.request, _('If this email is registered, a password reset link has been sent.'))
        return super().form_valid(form)


# This view is to change the password of users who are not logged in
class ChangePasswordView(AuthPageMixin, FormView):
    template_name = 'user/change-password.html'
    form_class = ChangePasswordForm
    success_url = reverse_lazy('user_app:user_login')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.get_token_user()
        return kwargs

    def get_token_user(self, lock=False):
        try:
            pk = force_str(urlsafe_base64_decode(self.kwargs['uidb64']))
            users = User.objects.select_for_update() if lock else User.objects
            user = users.get(pk=pk, is_active=True)
        except (KeyError, TypeError, ValueError, OverflowError, UnicodeDecodeError, User.DoesNotExist):
            return None
        if not default_token_generator.check_token(user, self.kwargs['token']):
            return None
        return user

    def invalid_link(self):
        messages.error(self.request, _('The password reset link is invalid or has expired.'))
        return HttpResponseRedirect(reverse('user_app:user_login'))

    def dispatch(self, request, *args, **kwargs):
        if not self.get_token_user():
            response = self.invalid_link()
        else:
            response = super().dispatch(request, *args, **kwargs)
        response['Referrer-Policy'] = 'same-origin'
        response['Cache-Control'] = 'no-store'
        return response

    def form_valid(self, form):
        with transaction.atomic():
            user = self.get_token_user(lock=True)
            if not user:
                return self.invalid_link()
            user.set_password(form.cleaned_data['new_password'])
            user.save()
        messages.add_message(request=self.request, level=messages.SUCCESS, message=_('The password has been changed successfully. Sign in.'))

        affair_admin = "USUARIO HA CAMBIADO SU CONTRASEÑA."
        message_admin = f"Un usuario ha cambiado su contraseña. ID: {user.pk}"
        notification_admin_by_mail(affair_admin, message_admin)

        return super(ChangePasswordView, self).form_valid(form)
