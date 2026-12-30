import uuid
import hashlib
import json
import logging
import os
from decimal import Decimal
from urllib.parse import quote

import stripe
import requests
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.http import require_http_methods, require_POST
from django.views.generic import FormView
from django.views.decorators.cache import never_cache
from django.db import connection, transaction
from django.utils import timezone

from applications.user.models import Address, User
from applications.cart.models import Cart
from katyshop303.settings.base import get_secret
from .checkout_service import prepare_order
from .forms import CheckoutForm
from .models import Order, PaymentAttempt, PaymentEvent, PaymentOperation
from .payment_service import (PaymentValidationError, flag_payment_for_review,
                              process_verified_payment, renew_attempt)
from .paypal import Paypal, parse_capture
from .stripe import Stripe, stripe_environment, stripe_calls_enabled, stripe_checkout_url


logger = logging.getLogger(__name__)


def _log_paypal_return_failure(attempt, stage, error):
    """Record a useful category without serializing provider errors or secrets."""
    details = (stage, attempt.pk, attempt.order_id, type(error).__name__)
    if isinstance(error, (requests.Timeout, requests.ConnectionError)):
        logger.warning('PayPal return temporary network failure: stage=%s attempt=%s order=%s type=%s',
                       *details)
    elif isinstance(error, requests.HTTPError):
        response = error.response
        status = (response.status_code if response is not None and
                  isinstance(response.status_code, int) else None)
        logger.warning('PayPal return provider HTTP failure: stage=%s attempt=%s order=%s type=%s status=%s',
                       *details, status)
    elif isinstance(error, (requests.RequestException, ValueError)):
        logger.warning('PayPal return provider validation failure: stage=%s attempt=%s order=%s type=%s',
                       *details)
    else:
        logger.error('PayPal return internal failure: stage=%s attempt=%s order=%s type=%s',
                     *details)


def _attempt_for_user(attempt_id, user):
    return get_object_or_404(PaymentAttempt.objects.select_related('order', 'order__id_user'),
                             pk=attempt_id, order__id_user=user)


def _payment_destination(provider, url):
    if provider == 'Stripe':
        return stripe_checkout_url(url)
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
    if attempt.provider == 'Stripe' and not stripe_calls_enabled():
        raise PaymentValidationError('Stripe calls are disabled in this configuration.')
    _require_local_test_attempt(attempt)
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
                return reverse('order_app:paypal_payment_result', args=[attempt.pk])
            try:
                process_verified_payment(
                    attempt.pk, provider='Paypal',
                    external_order_id=attempt.external_order_id,
                    transaction_id=result['transaction_id'], amount=result['amount'],
                    currency=result['currency'], merchant_id=result['merchant_id'],
                    external_event_id=(result['transaction_id']
                                       if result['outcome'] == 'paid' else None),
                    outcome=result['outcome'])
            except Exception:
                if result['outcome'] == 'paid':
                    flag_payment_for_review(
                        attempt.pk, 'PayPal capture was confirmed but local processing failed.',
                        transaction_id=result['transaction_id'])
            return reverse('order_app:paypal_payment_result', args=[attempt.pk])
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
        return_url = request.build_absolute_uri(
            reverse('order_app:payment_result', args=[attempt.pk]))
        cancel_url = request.build_absolute_uri(
            reverse('order_app:retry_payment', args=[attempt.pk])) + '?cancel=1'
        external_id, url, expires_at = Stripe().create_order(
            order, attempt, return_url, cancel_url)
        return _attach_checkout(attempt, external_id,
                                _payment_destination('Stripe', url), expires_at)
    return _attach_checkout(attempt, external_id,
                            _payment_destination(attempt.provider, url))


def _require_local_test_attempt(attempt):
    from katyshop303.local_commercial import require_local_payment_attempt
    require_local_payment_attempt(attempt)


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
        context['payment_methods_available'] = bool(
            context['form'].fields['payment_method'].choices)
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
    if request.method == 'GET' and request.GET.get('cancel') == '1' and attempt.provider == 'Stripe':
        # A browser cancellation is not evidence that a remote session cannot pay.
        return _render_payment_result(request, attempt, cancelled_return=True)
    if attempt.order.status not in ('Pending', 'Failed', 'Cancelled',):
        return redirect('user_app:user_orders')
    attempt = attempt.order.payment_attempt
    if attempt.provider == 'Stripe' and getattr(settings, 'STRIPE_RETIRED', True):
        return _render_payment_result(request, attempt, retired_provider=True)
    if attempt.status not in ('Pending', 'Failed', 'Cancelled', 'Expired'):
        return redirect('user_app:user_orders')
    if request.method == 'GET':
        return render(request, 'order/retry-payment.html', {'attempt': attempt})
    try:
        _require_local_test_attempt(attempt)
        if attempt.status == 'Pending' and attempt.external_order_id and request.POST.get('restart') == '1':
            raise PaymentValidationError('Reconcile the pending payment before starting another attempt.')
        attempt = renew_attempt(attempt.pk, restart=request.POST.get('restart') == '1')
        return HttpResponseRedirect(_start_payment(request, attempt))
    except Exception:
        messages.error(request, 'Payment provider is temporarily unavailable.')
        return redirect('order_app:retry_payment', attempt_id=attempt.pk)


@login_required(login_url='user_app:user_login')
@require_http_methods(['GET', 'POST'])
@never_cache
def CapturePaypalPayment(request, attempt_id):
    attempt = _attempt_for_user(attempt_id, request.user)
    if attempt.provider != 'Paypal':
        return HttpResponse(status=404)
    try:
        _require_local_test_attempt(attempt)
    except (PaymentValidationError, ValueError):
        return HttpResponse(status=403)
    token = request.GET.get('token') if request.method == 'GET' else request.POST.get('token')
    if not token or token != attempt.external_order_id:
        return HttpResponse(status=400)
    result_url = reverse('order_app:paypal_payment_result', args=[attempt.pk])
    if request.method == 'GET':
        if attempt.status == 'Review' or attempt.order.status == 'Review':
            return redirect(result_url)
        if attempt.status == 'Paid' or attempt.order.status in ('On hold', 'Shipped', 'Refunded'):
            return redirect(result_url)
        if request.GET.get('cancel') == '1':
            messages.info(request, 'PayPal approval was cancelled; no capture was requested.')
            return redirect('order_app:retry_payment', attempt_id=attempt.pk)
        if attempt.status != 'Pending' or attempt.order.payment_attempt.pk != attempt.pk:
            return redirect(result_url)
        return render(request, 'order/paypal-confirm.html', _payment_context(attempt))
    _capture_paypal_attempt(attempt)
    if request.headers.get('Accept') == 'application/json':
        attempt = _attempt_for_user(attempt_id, request.user)
        return JsonResponse(_payment_payload(attempt))
    return redirect(result_url)


def _capture_paypal_attempt(attempt, *, provider=None, event_id=None,
                            allow_capture=True, capture_id=None, require_paid=False):
    """Shared return/webhook reconciliation. False requests a webhook retry."""
    if allow_capture and (attempt.status != 'Pending' or attempt.order.status != 'Pending' or
                          attempt.order.payment_attempt.pk != attempt.pk):
        return True
    acquired = False
    stage = 'acquire_lock'
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_try_advisory_lock(hashtextextended(%s, 0))',
                           [str(attempt.pk)])
            acquired = cursor.fetchone()[0]
        if not acquired:
            return False
        stage = 'refresh_attempt'
        attempt.refresh_from_db()
        if event_id and PaymentEvent.objects.filter(provider='Paypal',
                external_event_id=event_id, attempt=attempt).exists():
            return True
        if allow_capture and (attempt.status != 'Pending' or attempt.order.status != 'Pending' or
                              attempt.order.payment_attempt.pk != attempt.pk):
            return True
        stage = 'provider_status'
        provider = provider or Paypal()
        status, data = provider.resume_order(attempt)
        if status == 'APPROVED' and allow_capture:
            if (attempt.transaction_id or
                    attempt.operations.filter(action='paypal_capture_started').exists()):
                # A lost capture response must never cause a second capture request.
                return False
            stage = 'provider_capture'
            PaymentOperation.objects.create(
                order=attempt.order, attempt=attempt,
                actor_id=attempt.order.id_user_id, action='paypal_capture_started',
                note='Capture requested once; reconcile uncertain results before retrying.')
            data = provider.capture_order(attempt)
        elif status != 'COMPLETED':
            return False
        stage = 'parse_capture'
        try:
            result = parse_capture(data, attempt)
        except ValueError as exc:
            _log_paypal_return_failure(attempt, stage, exc)
            flag_payment_for_review(attempt.pk, str(exc))
            return True
        if (capture_id and result['transaction_id'] != capture_id or
                require_paid and result['outcome'] != 'paid'):
            # The read API has not yet corroborated the signed capture event.
            return False
        stage = 'local_fulfillment'
        try:
            process_verified_payment(
                attempt.pk, provider='Paypal', external_order_id=attempt.external_order_id,
                transaction_id=result['transaction_id'], amount=result['amount'],
                currency=result['currency'], merchant_id=result['merchant_id'],
                external_event_id=event_id or (result['transaction_id'] if result['outcome'] == 'paid' else None),
                outcome=result['outcome'])
        except Exception as exc:
            _log_paypal_return_failure(attempt, stage, exc)
            if result['outcome'] == 'paid':
                stage = 'record_review'
                flag_payment_for_review(attempt.pk,
                    'PayPal capture was confirmed but local processing failed.',
                    transaction_id=result['transaction_id'])
                return True
            return False
        return True
    except Exception as exc:
        _log_paypal_return_failure(attempt, stage, exc)
        return False
    finally:
        if acquired:
            try:
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_advisory_unlock(hashtextextended(%s, 0))',
                                   [str(attempt.pk)])
            except Exception as exc:
                _log_paypal_return_failure(attempt, 'release_lock', exc)
                connection.close()


@require_POST
def WebhookPaypalView(request):
    """An authenticated PayPal event, not a browser session or raw payment claim."""
    from django.core.exceptions import RequestDataTooBig
    import re

    webhook_id = getattr(settings, 'PAYPAL_WEBHOOK_ID', '')
    if (getattr(settings, 'HISTORICAL_DATA', False) or
            settings.SETTINGS_MODULE not in ('katyshop303.settings.dev', 'katyshop303.settings.prod') or
            not isinstance(webhook_id, str) or not webhook_id.strip()):
        return HttpResponse(status=503)
    if not all(request.headers.get(name) for name in ('PAYPAL-AUTH-ALGO', 'PAYPAL-CERT-URL',
            'PAYPAL-TRANSMISSION-ID', 'PAYPAL-TRANSMISSION-SIG', 'PAYPAL-TRANSMISSION-TIME')):
        return HttpResponse(status=400)
    try:
        body = request.body
        if len(body) > 262144:
            return HttpResponse(status=413)
        event = json.loads(body)
    except (ValueError, UnicodeError, RequestDataTooBig):
        return HttpResponse(status=400)
    if not isinstance(event, dict):
        return HttpResponse(status=400)
    event_id, event_type = event.get('id'), event.get('event_type')
    identifier = lambda value: isinstance(value, str) and bool(re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value))
    if not identifier(event_id) or not isinstance(event_type, str):
        return HttpResponse(status=400)
    try:
        provider = Paypal()
        if not provider.verify_webhook(request.headers, event, webhook_id):
            return HttpResponse(status=401)
    except Exception as exc:
        logger.warning('PayPal webhook verification unavailable: type=%s', type(exc).__name__)
        return HttpResponse(status=503)
    if event_type in ('PAYMENT.CAPTURE.REFUNDED', 'PAYMENT.REFUND.PENDING', 'PAYMENT.REFUND.FAILED'):
        resource = event.get('resource')
        if not isinstance(resource, dict) or not identifier(resource.get('id')):
            return HttpResponse(status=400)
        from .refund_service import reconcile_refund
        try:
            refund = reconcile_refund(resource['id'], provider=provider)
            return HttpResponse(status=503 if refund and refund.status == 'Review' else 200)
        except Exception as exc:
            logger.warning('Refund webhook reconciliation unavailable: type=%s', type(exc).__name__)
            return HttpResponse(status=503)
    approved = event_type == 'CHECKOUT.ORDER.APPROVED'
    completed = event_type == 'PAYMENT.CAPTURE.COMPLETED'
    if not (approved or completed):
        return HttpResponse(status=200)
    resource = event.get('resource')
    if not isinstance(resource, dict):
        return HttpResponse(status=400)
    capture_id = None
    if approved:
        order_id = resource.get('id')
    else:
        capture_id = resource.get('id')
        supplementary = resource.get('supplementary_data')
        related = supplementary.get('related_ids') if isinstance(supplementary, dict) else None
        order_id = related.get('order_id') if isinstance(related, dict) else None
    if not identifier(order_id) or (completed and not identifier(capture_id)):
        return HttpResponse(status=400)
    try:
        attempt = PaymentAttempt.objects.select_related('order', 'order__id_user').filter(
            provider='Paypal', external_order_id=order_id).first()
        if not attempt:
            return HttpResponse(status=200)
        _require_local_test_attempt(attempt)
        # Check the configured merchant even for an already-linked local order.
        if not attempt.merchant_id or attempt.merchant_id != provider.merchant_id:
            return HttpResponse(status=403)
        ok = _capture_paypal_attempt(attempt, provider=provider, event_id=event_id,
                                    allow_capture=approved, capture_id=capture_id,
                                    require_paid=completed)
    except (ValueError, PaymentValidationError):
        return HttpResponse(status=403)
    except Exception as exc:
        logger.warning('PayPal webhook processing unavailable: type=%s', type(exc).__name__)
        return HttpResponse(status=503)
    return HttpResponse(status=200 if ok else 503)


def _payment_state(attempt):
    order = attempt.order
    if attempt.status == 'Review' or order.status == 'Review':
        return 'review'
    if order.status == 'Refunded':
        return 'refunded'
    if attempt.status == 'Paid' and order.status in ('On hold', 'Shipped'):
        return 'confirmed'
    if order.status in ('Cancelled', 'Failed'):
        return order.status.lower()
    if attempt.status in ('Failed', 'Cancelled', 'Expired'):
        return attempt.status.lower()
    if (order.status in ('On hold', 'Shipped') or
            order.payment_attempt.pk != attempt.pk):
        return 'superseded'
    if attempt.provider == 'Stripe' and getattr(settings, 'STRIPE_RETIRED', True):
        return 'retired'
    return 'pending'


def _payment_context(attempt):
    return {'attempt': attempt, 'state': _payment_state(attempt),
            'provider_label': 'PayPal' if attempt.provider == 'Paypal' else 'Stripe',
            'retired_provider': attempt.provider == 'Stripe' and getattr(settings, 'STRIPE_RETIRED', True)}


def _payment_payload(attempt):
    state = _payment_state(attempt)
    return {'state': state, 'attempt_status': attempt.status, 'order_status': attempt.order.status,
            'result_url': reverse('order_app:payment_result', args=[attempt.pk])}


def _render_payment_result(request, attempt, **context):
    return render(request, 'order/paypal-result.html', {**_payment_context(attempt), **context})


@login_required(login_url='user_app:user_login')
@require_http_methods(['GET'])
@never_cache
def PaymentStatus(request, attempt_id):
    """Read persisted evidence only: no capture, provider I/O or reconciliation."""
    return JsonResponse(_payment_payload(_attempt_for_user(attempt_id, request.user)))


@login_required(login_url='user_app:user_login')
@require_http_methods(['GET'])
@never_cache
def PaymentResult(request, attempt_id):
    return _render_payment_result(request, _attempt_for_user(attempt_id, request.user))


@login_required(login_url='user_app:user_login')
@require_http_methods(['GET'])
@never_cache
def PaypalPaymentResult(request, attempt_id):
    attempt = _attempt_for_user(attempt_id, request.user)
    if attempt.provider != 'Paypal':
        return HttpResponse(status=404)
    return _render_payment_result(request, attempt)


@require_POST
def WebhookStripeView(request):
    if getattr(settings, 'STRIPE_RETIRED', True):
        return HttpResponse(status=410)
    if not stripe_calls_enabled():
        return HttpResponse(status=503)
    try:
        environment = stripe_environment()
        endpoint_secret = get_secret(f'STRIPE_{environment.upper()}_ENDPOINT_SECRET')
        if (not isinstance(endpoint_secret, str) or not endpoint_secret.startswith('whsec_')
                or len(endpoint_secret) <= len('whsec_') or endpoint_secret != endpoint_secret.strip()):
            return HttpResponse(status=503)
    except Exception:
        return HttpResponse(status=503)
    try:
        event = stripe.Webhook.construct_event(
            request.body, request.META.get('HTTP_STRIPE_SIGNATURE'),
            endpoint_secret)
    except (ValueError, AttributeError, stripe.error.SignatureVerificationError):
        return HttpResponse(status=400)
    except Exception:
        return HttpResponse(status=503)
    if not isinstance(event, dict):
        event = event.to_dict()
    if not isinstance(event, dict):
        return HttpResponse(status=400)
    if event.get('livemode') is not (environment == 'live'):
        return HttpResponse(status=400)
    event_type = event.get('type')
    if event_type not in ('checkout.session.completed',
                          'checkout.session.async_payment_succeeded',
                          'checkout.session.async_payment_failed',
                          'checkout.session.expired'):
        return HttpResponse(status=200)
    event_id = event.get('id')
    data = event.get('data')
    if not isinstance(data, dict) or not isinstance(data.get('object'), dict):
        return HttpResponse(status=400)
    session = data['object']
    metadata = session.get('metadata')
    if (not isinstance(metadata, dict) or not isinstance(event_id, str) or
            not 0 < len(event_id) <= 128 or
            ('livemode' in session and session['livemode'] is not event['livemode'])):
        return HttpResponse(status=400)
    try:
        attempt_id = uuid.UUID(str(metadata.get('attempt_id')))
        attempt = PaymentAttempt.objects.select_related('order').get(pk=attempt_id)
        _require_local_test_attempt(attempt)
        if settings.SETTINGS_MODULE == 'katyshop303.settings.dev' and session.get('livemode') is not False:
            return HttpResponse(status=400)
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
                if attempt.status == 'Paid':
                    outcome = 'pending'
                else:
                    reason = 'Async success event was not marked paid.'
                    with transaction.atomic():
                        flag_payment_for_review(attempt.pk, reason)
                        evidence, _ = PaymentEvent.objects.get_or_create(
                            provider='Stripe', external_event_id=event_id,
                            defaults={'attempt': attempt, 'result': 'review', 'review_reason': reason})
                        if evidence.attempt_id != attempt.pk:
                            raise PaymentValidationError('Event belongs to another payment.')
                    return HttpResponse(status=200)
        else:
            outcome = 'failed' if event_type.endswith('failed') else 'expired'
        cents = session.get('amount_total')
        amount = Decimal(cents) / 100 if type(cents) is int else None
        transaction_id = session.get('payment_intent') or ''
        if (not isinstance(external_id, str) or len(external_id) > 128 or
                not isinstance(transaction_id, str) or
                not isinstance(session.get('currency'), str)):
            return HttpResponse(status=400)
        with transaction.atomic():
            result = process_verified_payment(
                attempt.pk, provider='Stripe', external_order_id=external_id,
                transaction_id=transaction_id, amount=amount,
                currency=session.get('currency'), external_event_id=event_id,
                outcome=outcome)
            if result != 'duplicate':
                attempt.refresh_from_db(fields=['review_reason'])
                PaymentEvent.objects.filter(provider='Stripe', external_event_id=event_id).update(
                    transaction_id=transaction_id[:128],
                    amount=str(amount)[:64] if amount is not None else '',
                    currency=session['currency'][:16], review_reason=attempt.review_reason)
    except (ValueError, PaymentAttempt.DoesNotExist, PaymentValidationError):
        return HttpResponse(status=400)
    except Exception as error:
        logger.error('Stripe webhook processing failed: type=%s', type(error).__name__)
        return HttpResponse(status=503)
    return HttpResponse(status=200)


@require_http_methods(['GET'])
def LegacyPaypalReturn(request):
    return HttpResponse(status=410)
