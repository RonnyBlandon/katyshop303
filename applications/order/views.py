import uuid
import hashlib
import json
import os
from decimal import Decimal
from urllib.parse import quote

import stripe
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.http import require_http_methods, require_POST
from django.views.generic import FormView
from django.db import transaction
from django.utils import timezone

from applications.user.models import Address, User
from applications.cart.models import Cart
from katyshop303.settings.base import get_secret
from .checkout_service import prepare_order
from .forms import CheckoutForm
from .models import Order, PaymentAttempt
from .payment_service import (PaymentValidationError, flag_payment_for_review,
                              process_verified_payment, renew_attempt)
from .paypal import Paypal, parse_capture
from .stripe import Stripe, stripe_environment


def _attempt_for_user(attempt_id, user):
    return get_object_or_404(PaymentAttempt.objects.select_related('order', 'order__id_user'),
                             pk=attempt_id, order__id_user=user)


def _payment_destination(provider, url):
    from urllib.parse import urlparse
    parsed = urlparse(url or '')
    paypal_host = ('www.sandbox.paypal.com' if settings.PAYPAL_ENVIRONMENT == 'sandbox'
                   else 'www.paypal.com')
    allowed = {'Stripe': {'checkout.stripe.com'}, 'Paypal': {paypal_host}}
    if parsed.scheme != 'https' or parsed.hostname not in allowed[provider]:
        raise ValueError('Provider returned an unexpected payment URL.')
    return url


def _attach_checkout(attempt, external_id, url, expires_at=None):
    with transaction.atomic():
        User.objects.select_for_update().get(pk=attempt.order.id_user_id)
        current = PaymentAttempt.objects.select_for_update().get(pk=attempt.pk)
        order = Order.objects.select_for_update().get(pk=current.order_id)
        if current.external_order_id and current.external_order_id != external_id:
            raise PaymentValidationError('Another external payment is already linked.')
        if current.status not in ('Pending', 'Failed'):
            raise PaymentValidationError('Payment can no longer be started.')
        if order.status != 'Pending':
            raise PaymentValidationError('Order can no longer be paid.')
        current.external_order_id = external_id
        current.checkout_url = url
        current.checkout_expires_at = expires_at
        current.save(update_fields=['external_order_id', 'checkout_url',
                                    'checkout_expires_at'])
    return url


def _start_payment(request, attempt):
    if attempt.status != 'Pending' or attempt.order.status != 'Pending':
        raise PaymentValidationError('Payment attempt is not active.')
    if attempt.external_order_id:
        if attempt.provider == 'Stripe':
            if (not attempt.checkout_url or not attempt.checkout_expires_at or
                    attempt.checkout_expires_at <= timezone.now()):
                raise PaymentValidationError('Stripe session has expired or has no known expiry.')
            return _payment_destination(attempt.provider, attempt.checkout_url)
        status, current_url = Paypal().resume_order(attempt)
        if status == 'COMPLETED':
            try:
                result = parse_capture(current_url, attempt)
            except ValueError as exc:
                flag_payment_for_review(attempt.pk, str(exc))
                return reverse('user_app:user_orders')
            process_verified_payment(
                attempt.pk, provider='Paypal', external_order_id=attempt.external_order_id,
                transaction_id=result['transaction_id'], amount=result['amount'],
                currency=result['currency'], merchant_id=result['merchant_id'],
                outcome=result['outcome'])
            return reverse('user_app:user_orders')
        if status == 'APPROVED':
            return reverse('order_app:capture_paypal_payment', args=[attempt.pk]) + '?token=' + quote(attempt.external_order_id, safe='')
        current_url = _payment_destination('Paypal', current_url)
        return _attach_checkout(attempt, attempt.external_order_id, current_url)
    order = attempt.order
    if attempt.provider == 'Paypal':
        callback = request.build_absolute_uri(
            reverse('order_app:capture_paypal_payment', args=[attempt.pk]))
        external_id, url = Paypal().create_order(
            order, attempt, callback, callback + '?cancel=1')
    else:
        return_url = request.build_absolute_uri(reverse('user_app:user_orders'))
        cancel_url = request.build_absolute_uri(
            reverse('order_app:retry_payment', args=[attempt.pk])) + '?cancel=1'
        external_id, url, expires_at = Stripe().create_order(
            order, attempt, return_url, cancel_url)
        return _attach_checkout(attempt, external_id,
                                _payment_destination('Stripe', url), expires_at)
    return _attach_checkout(attempt, external_id,
                            _payment_destination(attempt.provider, url))


class CheckoutView(LoginRequiredMixin, FormView):
    template_name = 'order/checkout.html'
    form_class = CheckoutForm
    success_url = reverse_lazy('user_app:user_orders')
    login_url = reverse_lazy('user_app:user_login_checkout')

    def _cart_fingerprint(self):
        carts = Cart.objects.filter(id_user=self.request.user).order_by('pk')[:2]
        state = [(cart.pk, cart.points_to_redeem,
                  list(cart.cart_items.order_by('product_id', 'pk').values_list(
                      'product_id', 'amount', 'product__price'))) for cart in carts]
        return hashlib.sha256(json.dumps(state, default=str).encode('utf-8')).hexdigest()

    def get(self, request, *args, **kwargs):
        fingerprint = self._cart_fingerprint()
        key = request.session.get('checkout_key')
        previous = Order.objects.filter(checkout_key=key, id_user=request.user).first() if key else None
        if (not key or request.session.get('checkout_cart_fingerprint') != fingerprint or
                (previous and previous.status not in ('Pending', 'Failed', 'Cancelled'))):
            key = str(uuid.uuid4())
            request.session['checkout_key'] = key
        request.session['checkout_cart_fingerprint'] = fingerprint
        request.session['checkout_cart_had_items'] = Cart.objects.filter(
            id_user=request.user, cart_items__isnull=False).exists()
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['checkout_key'] = self.request.session.get('checkout_key', '')
        return context

    def get_initial(self):
        initial = super().get_initial()
        address = Address.objects.filter(id_user=self.request.user.id).first()
        initial['name'] = self.request.user.name
        initial['last_name'] = self.request.user.last_name
        if address:
            initial.update(country=address.country.name,
                           state=address.state.name if address.state else None,
                           city=address.city, address_1=address.address_1,
                           address_2=address.address_2,
                           postal_code=address.postal_code)
        return initial

    def form_valid(self, form):
        submitted = self.request.POST.get('checkout_key', '')
        if not submitted or submitted != self.request.session.get('checkout_key'):
            form.add_error(None, 'Checkout identity is missing or expired. Reload checkout.')
            return self.form_invalid(form)
        fingerprint = self._cart_fingerprint()
        if fingerprint != self.request.session.get('checkout_cart_fingerprint'):
            previous = Order.objects.filter(checkout_key=submitted,
                                            id_user=self.request.user).first()
            cart = Cart.objects.filter(id_user=self.request.user).first()
            paid_empty = (previous and previous.status in ('On hold', 'Shipped', 'Refunded')
                          and cart and not cart.cart_items.exists())
            first_item_after_empty_cart = (not previous and
                                           not self.request.session.get('checkout_cart_had_items'))
            if not paid_empty and not first_item_after_empty_cart:
                form.add_error(None, 'Cart changed. Reload checkout before paying.')
                return self.form_invalid(form)
        try:
            checkout_key = uuid.UUID(submitted)
            order = prepare_order(self.request.user, form.cleaned_data,
                                  form.cleaned_data['payment_method'], checkout_key)
        except (ValidationError, ValueError) as exc:
            form.add_error(None, exc)
            return self.form_invalid(form)
        self.request.session['checkout_cart_fingerprint'] = self._cart_fingerprint()
        self.request.session['checkout_cart_had_items'] = True
        if order.status not in ('Pending', 'Failed', 'Cancelled'):
            return redirect('user_app:user_orders')
        attempt = order.payment_attempt
        if attempt.status != 'Pending':
            return redirect('order_app:retry_payment', attempt_id=attempt.pk)
        try:
            return HttpResponseRedirect(_start_payment(self.request, attempt))
        except Exception:
            messages.error(self.request, 'Payment could not be started. Your order was preserved.')
            return redirect('order_app:retry_payment', attempt_id=attempt.pk)


@login_required(login_url='user_app:user_login')
@require_http_methods(['GET', 'POST'])
def RetryPaymentView(request, attempt_id):
    attempt = _attempt_for_user(attempt_id, request.user)
    if attempt.order.status not in ('Pending', 'Failed', 'Cancelled',):
        return redirect('user_app:user_orders')
    attempt = attempt.order.payment_attempt
    if attempt.status not in ('Pending', 'Failed', 'Cancelled', 'Expired'):
        return redirect('user_app:user_orders')
    if request.method == 'GET':
        return render(request, 'order/retry-payment.html', {'attempt': attempt})
    try:
        attempt = renew_attempt(attempt.pk, restart=request.POST.get('restart') == '1')
        return HttpResponseRedirect(_start_payment(request, attempt))
    except Exception:
        messages.error(request, 'Payment provider is temporarily unavailable.')
        return redirect('order_app:retry_payment', attempt_id=attempt.pk)


@login_required(login_url='user_app:user_login')
@require_http_methods(['GET', 'POST'])
def CapturePaypalPayment(request, attempt_id):
    attempt = _attempt_for_user(attempt_id, request.user)
    if attempt.provider != 'Paypal':
        return HttpResponse(status=404)
    if attempt.status == 'Paid' or attempt.order.status in ('On hold', 'Shipped', 'Refunded'):
        return redirect('user_app:user_orders')
    if attempt.status == 'Review':
        return render(request, 'order/paypal-confirm.html',
                      {'attempt': attempt, 'review': True}, status=409)
    if attempt.status != 'Pending' or attempt.order.payment_attempt.pk != attempt.pk:
        return HttpResponse(status=409)
    if request.method == 'GET':
        token = request.GET.get('token')
        if request.GET.get('cancel') == '1':
            messages.info(request, 'PayPal approval was cancelled; no capture was requested.')
            return redirect('order_app:retry_payment', attempt_id=attempt.pk)
        if not token or token != attempt.external_order_id:
            return HttpResponse(status=400)
        return render(request, 'order/paypal-confirm.html', {'attempt': attempt})
    if request.POST.get('token') != attempt.external_order_id:
        return HttpResponse(status=400)
    try:
        data = Paypal().capture_order(attempt)
    except Exception:
        messages.error(request, 'Capture result is not yet known; retry this attempt.')
        url = reverse('order_app:capture_paypal_payment', args=[attempt.pk])
        return redirect(url + '?token=' + quote(attempt.external_order_id, safe=''))
    try:
        result = parse_capture(data, attempt)
    except ValueError as exc:
        flag_payment_for_review(attempt.pk, str(exc))
        messages.error(request, 'Payment requires manual review.')
        return redirect('user_app:user_orders')
    try:
        outcome = process_verified_payment(
            attempt.pk, provider='Paypal', external_order_id=attempt.external_order_id,
            transaction_id=result['transaction_id'], amount=result['amount'],
            currency=result['currency'], merchant_id=result['merchant_id'],
            outcome=result['outcome'])
    except Exception:
        messages.error(request, 'Capture was received but local processing needs retry.')
        url = reverse('order_app:capture_paypal_payment', args=[attempt.pk])
        return redirect(url + '?token=' + quote(attempt.external_order_id, safe=''))
    if outcome == 'paid' or outcome == 'duplicate':
        messages.success(request, 'Payment confirmed.')
    elif outcome == 'review':
        messages.error(request, 'Payment received; order requires manual review.')
    else:
        messages.info(request, 'Payment has not been confirmed.')
    return redirect('user_app:user_orders')


@require_POST
def WebhookStripeView(request):
    if (settings.SETTINGS_MODULE == 'katyshop303.settings.postgres_sandbox' and
            os.environ.get('KATYSHOP303_SANDBOX_PROVIDER_CALLS') != '1'):
        return HttpResponse(status=503)
    try:
        event = stripe.Webhook.construct_event(
            request.body, request.META.get('HTTP_STRIPE_SIGNATURE'),
            get_secret(f'STRIPE_{stripe_environment().upper()}_ENDPOINT_SECRET'))
    except (ValueError, stripe.error.SignatureVerificationError):
        return HttpResponse(status=400)
    except Exception:
        return HttpResponse(status=503)
    if not isinstance(event, dict):
        event = event.to_dict()
    if event.get('livemode') is not (stripe_environment() == 'live'):
        return HttpResponse(status=400)
    event_type = event.get('type')
    if event_type not in ('checkout.session.completed',
                          'checkout.session.async_payment_succeeded',
                          'checkout.session.async_payment_failed',
                          'checkout.session.expired'):
        return HttpResponse(status=200)
    event_id = event.get('id')
    session = (event.get('data') or {}).get('object') or {}
    metadata = session.get('metadata') or {}
    try:
        attempt_id = uuid.UUID(str(metadata.get('attempt_id')))
        attempt = PaymentAttempt.objects.select_related('order').get(pk=attempt_id)
        if (attempt.provider != 'Stripe' or
                str(attempt.order_id) != str(metadata.get('order_id')) or
                str(attempt.order_id) != str(session.get('client_reference_id')) or
                session.get('mode') != 'payment' or not event_id):
            return HttpResponse(status=400)
        external_id = session.get('id')
        if not external_id or (attempt.external_order_id and
                               external_id != attempt.external_order_id):
            return HttpResponse(status=400)
        payment_status = session.get('payment_status')
        if event_type in ('checkout.session.completed',
                          'checkout.session.async_payment_succeeded'):
            if payment_status == 'paid':
                outcome = 'paid'
            elif event_type == 'checkout.session.completed':
                outcome = 'pending'
            else:
                flag_payment_for_review(attempt.pk, 'Async success event was not marked paid.')
                return HttpResponse(status=200)
        else:
            outcome = 'failed' if event_type.endswith('failed') else 'expired'
        cents = session.get('amount_total')
        amount = Decimal(cents) / 100 if isinstance(cents, int) else None
        transaction_id = session.get('payment_intent') or ''
        process_verified_payment(
            attempt.pk, provider='Stripe', external_order_id=external_id,
            transaction_id=transaction_id, amount=amount,
            currency=session.get('currency'), external_event_id=event_id,
            outcome=outcome)
    except (ValueError, PaymentAttempt.DoesNotExist, PaymentValidationError):
        return HttpResponse(status=400)
    except Exception:
        return HttpResponse(status=503)
    return HttpResponse(status=200)


@require_http_methods(['GET'])
def LegacyPaypalReturn(request):
    return HttpResponse(status=410)
