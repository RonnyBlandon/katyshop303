"""Authentication regressions; synthetic data and disposable PostgreSQL only."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from smtplib import SMTPException
from unittest.mock import patch

from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.db import connection, connections
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from applications.cart.models import Cart, CartItem
from applications.order.models import Order, PaymentAttempt, PaymentEvent
from applications.product.models import Product
from applications.user.account import account_orders, present_order
from applications.user.authentication import activation_tokens
from applications.user.forms import UserLoginForm
from applications.user.models import User


def url(name, *args):
    return reverse('user_app:' + name, args=args)


def buyer(email='f12@example.invalid', active=True):
    user = User.objects.create_user('Synthetic', 'Buyer', email, 'OldForestTrail123!', validation_code='ABC123')
    if active:
        user.is_active = True
        user.save(update_fields=['is_active'])
    return user


def register_data(**extra):
    return {'name': 'Synthetic', 'last_name': 'Buyer', 'email': 'new-f12@example.invalid',
            'password': 'NewForestTrail456!', 'repeat_password': 'NewForestTrail456!',
            'g-recaptcha-response': 'synthetic', **extra}


class AuthenticationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        if connection.vendor != 'postgresql':
            raise RuntimeError('F-12 requires isolated PostgreSQL 18.6.')
        super().setUpClass()

    def setUp(self):
        self.owner = buyer()
        self.inactive = buyer('inactive-f12@example.invalid', False)
        for target, kwargs in [
            ('socket.socket.connect', {'side_effect': AssertionError('External network forbidden')}),
            ('django_recaptcha.fields.ReCaptchaField.validate', {'return_value': None})]:
            mock = patch(target, **kwargs)
            mock.start()
            self.addCleanup(mock.stop)

    def login_data(self, **extra):
        return {'email': self.owner.email, 'password': 'OldForestTrail123!',
                'g-recaptcha-response': 'synthetic', **extra}

    def activation(self, user=None, token=None):
        user = user or self.inactive
        return url('user_verification', user.pk, token or activation_tokens.make_token(user))

    def reset(self):
        return url('user_change_password', urlsafe_base64_encode(force_bytes(self.owner.pk)),
                   default_token_generator.make_token(self.owner))

    def age_inactive(self):
        User.objects.filter(pk=self.inactive.pk).update(modified=timezone.now() - timedelta(minutes=2))
        self.inactive.refresh_from_db()

    def test_login_valid_case_insensitive_and_rotates_session(self):
        session = self.client.session
        session['sample'] = 'kept'
        session.save()
        previous = session.session_key
        response = self.client.post(url('user_login'), self.login_data(email=self.owner.email.upper()))
        self.assertRedirects(response, url('user_orders'))
        self.assertEqual(self.client.session['_auth_user_id'], str(self.owner.pk))
        self.assertNotEqual(self.client.session.session_key, previous)
        self.assertEqual(response.cookies['cart']['max-age'], 0)

    def test_invalid_unknown_and_inactive_login_same_public_error(self):
        for data in [self.login_data(password='wrong'), self.login_data(email='missing@example.invalid'),
                     self.login_data(email=self.inactive.email)]:
            response = self.client.post(url('user_login'), data)
            self.assertContains(response, 'The user data is not correct.')
            self.assertNotIn('_auth_user_id', self.client.session)

    def test_empty_and_malformed_forms_do_not_crash(self):
        for name in ['user_login', 'user_register', 'recover_password', 'user_resend_email']:
            for data in [{}, {'email': 'invalid'}]:
                response = self.client.post(url(name), data)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context['form'].errors)
        self.assertEqual(User.objects.count(), 2)

    def test_register_creates_inactive_account_and_cart_with_signed_mail(self):
        response = self.client.post(url('user_register'), register_data())
        self.assertRedirects(response, url('user_thank_you'))
        user = User.objects.get(email='new-f12@example.invalid')
        self.assertFalse(user.is_active)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(Cart.objects.filter(id_user=user).count(), 1)
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn(self.activation(user), mail.outbox[0].body)
        self.assertNotIn('/' + user.validation_code + '/', mail.outbox[0].body)
        self.assertEqual(mail.outbox[1].subject, 'NUEVA CUENTA DE USUARIO.')
        self.assert_admin_notice_is_minimal(mail.outbox[1], user)

    def test_repeated_and_mixed_case_registration_creates_no_duplicate(self):
        self.client.post(url('user_register'), register_data())
        response = self.client.post(url('user_register'), register_data(email='NEW-F12@EXAMPLE.INVALID'))
        self.assertContains(response, 'An account with this email already exists.')
        self.assertEqual(User.objects.filter(email__iexact='new-f12@example.invalid').count(), 1)
        self.assertEqual(len(mail.outbox), 2)

    def test_names_and_email_model_lengths_validated(self):
        for field, value in [('name', 'x'*41), ('last_name', 'x'*41), ('email', 'x'*49+'@example.invalid')]:
            data = register_data()
            data[field] = value
            response = self.client.post(url('user_register'), data)
            self.assertIn(field, response.context['form'].errors)
        self.assertEqual(User.objects.count(), 2)

    def test_password_complexity_django_common_and_similarity_validators(self):
        for password in ['short', 'onlylowercase', 'NoDigitsHere', 'With Space123', 'Password123',
                         'new-f12@example.invalidA1']:
            data = register_data()
            data.update(password=password, repeat_password=password)
            response = self.client.post(url('user_register'), data)
            self.assertIn('repeat_password', response.context['form'].errors, password)
        self.assertEqual(User.objects.count(), 2)

    def test_password_mismatch_and_partial_fields(self):
        for replacement in [{'repeat_password': 'Different456!'}, {'password': ''}, {'repeat_password': ''}]:
            data = register_data()
            data.update(replacement)
            self.assertTrue(self.client.post(url('user_register'), data).context['form'].errors)

    def test_captcha_errors_are_visible_and_block_login_and_registration(self):
        from django.core.exceptions import ValidationError
        with patch('django_recaptcha.fields.ReCaptchaField.validate', side_effect=ValidationError('Captcha rejected')):
            for name, data in [('user_login', self.login_data()), ('user_register', register_data())]:
                response = self.client.post(url(name), data)
                self.assertContains(response, 'Captcha rejected')
                self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(User.objects.count(), 2)

    def test_guest_cart_merge_and_checkout_return(self):
        product = Product.objects.create(name='F12 synthetic', price='15.00', description='',
                                         stock=True, amount_stock=5, active=True)
        self.client.cookies['cart'] = json.dumps({'cart_items': {str(product.pk): {'amount': 2}}})
        self.client.get(url('user_login_checkout'))
        response = self.client.post(url('user_login'), self.login_data())
        self.assertRedirects(response, reverse('order_app:checkout'))
        item = CartItem.objects.get(id_cart__id_user=self.owner)
        self.assertEqual(item.amount, 2)
        self.assertEqual(item.subtotal, 30)
        self.assertNotIn('auth_return', self.client.session)

    def test_direct_checkout_post_returns_checkout(self):
        response = self.client.post(url('user_login_checkout'), self.login_data())
        self.assertEqual(response['Location'], reverse('order_app:checkout'))

    def test_safe_next_and_external_redirect_rejection(self):
        for target, expected in [('/my-account/profile/', url('user_profile')),
                                  ('https://evil.invalid', url('user_orders')),
                                  ('//evil.invalid', url('user_orders')),
                                  ('javascript:alert(1)', url('user_orders')),
                                  ('/\\evil.invalid', url('user_orders'))]:
            response = self.client.post(url('user_login'), self.login_data(next=target))
            self.assertEqual(response['Location'], expected)
            self.client.logout()

    def test_activation_get_is_read_only_post_activates_once(self):
        path = self.activation()
        self.assertContains(self.client.get(path), 'Activate my account')
        self.inactive.refresh_from_db()
        self.assertFalse(self.inactive.is_active)
        self.assertRedirects(self.client.post(path), url('user_login'))
        self.inactive.refresh_from_db()
        self.assertTrue(self.inactive.is_active)
        self.assertContains(self.client.post(path), 'This link is no longer available')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_activation_tampering_wrong_user_and_malformed_id(self):
        token = activation_tokens.make_token(self.inactive)
        other = buyer('another-f12@example.invalid', False)
        for path in [self.activation(token=token+'x'), self.activation(other, token),
                     url('user_verification', 999999, token)]:
            self.assertContains(self.client.post(path), 'This link is no longer available')
        self.assertEqual(self.client.get('/verification-code/invalid/code/').status_code, 404)
        self.inactive.refresh_from_db()
        self.assertFalse(self.inactive.is_active)

    @override_settings(PASSWORD_RESET_TIMEOUT=1)
    def test_expired_signed_activation_rejected(self):
        with patch.object(activation_tokens, '_now', return_value=datetime.now()-timedelta(seconds=10)):
            path = self.activation()
        self.assertContains(self.client.post(path), 'This link is no longer available')

    def test_legacy_codes_require_resend_even_after_unrelated_recent_edit(self):
        for age in [timedelta(days=4), timedelta(seconds=0)]:
            User.objects.filter(pk=self.inactive.pk).update(modified=timezone.now()-age)
            response = self.client.post(self.activation(token='ABC123'))
            self.assertContains(response, 'This link is no longer available')
            self.assertContains(response, url('user_resend_email'))
            self.inactive.refresh_from_db()
            self.assertFalse(self.inactive.is_active)
        self.age_inactive()
        self.client.post(url('user_resend_email'), {'email': self.inactive.email})
        self.inactive.refresh_from_db()
        self.assertRedirects(self.client.post(self.activation()), url('user_login'))

    def assert_admin_notice_is_minimal(self, message, user):
        self.assertIn(f'ID: {user.pk}', message.body)
        for private in [user.email, user.name, user.last_name, user.validation_code,
                        'ForestTrail', '/verification-code/', '/change-password/']:
            self.assertNotIn(private, message.body)

    def test_admin_activation_notice_only_after_successful_post(self):
        path = self.activation()
        self.client.get(path)
        self.assertEqual(len(mail.outbox), 0)
        self.client.post(path)
        self.client.post(path)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, 'SE HA VERIFICADO UNA CUENTA DE USUARIO')
        self.assert_admin_notice_is_minimal(mail.outbox[0], self.inactive)

    def test_registration_rolls_back_if_cart_creation_fails(self):
        from django.db import IntegrityError
        with patch('applications.user.views.Cart.objects.create_cart', side_effect=IntegrityError('synthetic failure')):
            response = self.client.post(url('user_register'), register_data())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.count(), 2)
        self.assertEqual(Cart.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_registration_delivery_failure_preserves_resendable_account(self):
        with patch('applications.user.authentication.deliver_account_mail', return_value=False), \
             patch('applications.user.views.deliver_account_mail', return_value=False):
            response = self.client.post(url('user_register'), register_data(), follow=True)
        self.assertContains(response, 'Email delivery is temporarily unavailable')
        user = User.objects.get(email=register_data()['email'])
        self.assertFalse(user.is_active)
        self.assertEqual(Cart.objects.filter(id_user=user).count(), 1)

    def test_resend_neutral_for_unknown_active_and_inactive(self):
        self.age_inactive()
        bodies=[]
        for email in ['missing@example.invalid', self.owner.email, self.inactive.email.upper()]:
            response = self.client.post(url('user_resend_email'), {'email': email}, follow=True)
            bodies.append([str(message) for message in response.context['messages']])
        self.assertEqual(bodies[0], bodies[1])
        # CSRF values vary, so compare the actual public message for the third response.
        self.assertEqual(bodies[1], bodies[2])
        self.assertContains(response, 'If this email needs verification')
        self.assertEqual(len(mail.outbox), 1)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.validation_code, 'ABC123')

    def test_resend_cooldown_and_old_token_invalidation(self):
        old = self.activation()
        self.client.post(url('user_resend_email'), {'email': self.inactive.email})
        self.assertEqual(len(mail.outbox), 0)
        self.age_inactive()
        self.client.post(url('user_resend_email'), {'email': self.inactive.email})
        self.client.post(url('user_resend_email'), {'email': self.inactive.email})
        self.assertEqual(len(mail.outbox), 1)
        self.assertContains(self.client.post(old), 'This link is no longer available')
        self.inactive.refresh_from_db()
        self.assertRedirects(self.client.post(self.activation()), url('user_login'))

    def test_delivery_failure_is_handled_without_sensitive_log(self):
        with patch('django.core.mail.message.EmailMultiAlternatives.send', side_effect=SMTPException('PRIVATE SMTP TOKEN')):
            with self.assertLogs('applications.user.authentication', level='WARNING') as output:
                response = self.client.post(url('recover_password'), {'email': self.owner.email}, follow=True)
            self.assertContains(response, 'If this email is registered')
            self.assertNotIn('PRIVATE', str(output.output))
            self.assertNotIn(self.owner.email, str(output.output))

    def test_reset_validators_and_incomplete_form_preserve_password(self):
        for data in [{}, {'new_password': 'A1'}, {'new_password': 'Password123', 'repeat_password': 'Password123'}]:
            response = self.client.post(self.reset(), data)
            self.assertTrue(response.context['form'].errors)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password('OldForestTrail123!'))

    def test_reset_invalidates_existing_authenticated_session(self):
        logged = Client()
        logged.force_login(self.owner)
        response = self.client.post(self.reset(), {'new_password': 'NewForestTrail456!',
                                                   'repeat_password': 'NewForestTrail456!'})
        self.assertRedirects(response, url('user_login'))
        self.assertEqual(logged.get(url('user_orders')).status_code, 302)

    def test_csrf_for_all_auth_posts_including_activation_and_reset(self):
        browser = Client(enforce_csrf_checks=True)
        for path in [url(name) for name in ['user_login', 'user_register', 'recover_password', 'user_resend_email']] + [self.activation(), self.reset()]:
            self.assertEqual(browser.post(path, {}).status_code, 403)

    def test_fresh_csrf_tokens_allow_same_origin_auth_posts(self):
        browser = Client(enforce_csrf_checks=True)
        paths = [url(name) for name in ['user_login', 'user_register', 'recover_password', 'user_resend_email']]
        for path in paths + [self.reset(), self.activation()]:
            browser.get(path)
            response = browser.post(path, {'csrfmiddlewaretoken': browser.cookies['csrftoken'].value},
                                    HTTP_ORIGIN='http://testserver')
            self.assertIn(response.status_code, (200, 302))
        self.inactive.refresh_from_db()
        self.assertTrue(self.inactive.is_active)

    def test_csrf_rejects_foreign_origin_and_token_from_before_login(self):
        browser = Client(enforce_csrf_checks=True)
        path = url('user_login')
        browser.get(path)
        old_token = browser.cookies['csrftoken'].value
        data = {**self.login_data(), 'csrfmiddlewaretoken': old_token}
        self.assertEqual(browser.post(path, data, HTTP_ORIGIN='http://evil.invalid').status_code, 403)
        self.assertEqual(browser.post(path, data, HTTP_ORIGIN='http://testserver').status_code, 302)
        self.assertNotEqual(browser.cookies['csrftoken'].value, old_token)
        self.assertEqual(browser.post(path, data, HTTP_ORIGIN='http://testserver').status_code, 403)
        browser.get(path)
        data['csrfmiddlewaretoken'] = browser.cookies['csrftoken'].value
        self.assertEqual(browser.post(path, data, HTTP_ORIGIN='http://testserver').status_code, 302)

    def test_private_headers_and_associated_labels(self):
        for path in [url(name) for name in ['user_login', 'user_register', 'recover_password', 'user_resend_email', 'user_thank_you']] + [self.activation(), self.reset()]:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn('no-store', response['Cache-Control'])
            self.assertEqual(response['Referrer-Policy'], 'same-origin')
            if response.context.get('form'):
                for field in response.context['form']:
                    if field.name != 'captcha':
                        self.assertContains(response, 'for="' + field.id_for_label + '"')

    def test_spanish_and_english_authentication(self):
        for language, text in [('es', 'Bienvenido de nuevo'), ('en', 'Welcome back')]:
            self.client.cookies['django_language'] = language
            self.assertContains(self.client.get(url('user_login')), text)

    def test_historical_case_variants_do_not_authenticate_arbitrary_account(self):
        other = buyer('duplicate-f12@example.invalid')
        User.objects.filter(pk=other.pk).update(email=self.owner.email.upper())
        response = self.client.post(url('user_login'), self.login_data())
        self.assertContains(response, 'The user data is not correct.')
        self.client.post(url('recover_password'), {'email': self.owner.email})
        self.assertEqual(len(mail.outbox), 0)

    def test_sandbox_local_captcha_guard_is_preserved(self):
        from django.test import RequestFactory
        for module, enabled, host, address, synthetic in [
            ('katyshop303.settings.postgres_sandbox', True, '127.0.0.1:8000', '127.0.0.1', True),
            ('katyshop303.settings.postgres_sandbox', True, 'public.invalid', '127.0.0.1', False),
            ('katyshop303.settings.postgres_sandbox', True, '127.0.0.1:8000', '10.0.0.1', False),
            ('katyshop303.settings.postgres_test', True, '127.0.0.1:8000', '127.0.0.1', False)]:
            with override_settings(SETTINGS_MODULE=module, SANDBOX_LOCAL_CAPTCHA=enabled,
                                   ALLOWED_HOSTS=['127.0.0.1', 'public.invalid']):
                request = RequestFactory().get('/', HTTP_HOST=host, REMOTE_ADDR=address)
                form = UserLoginForm(request=request)
                from django_recaptcha.fields import ReCaptchaField
                self.assertEqual(isinstance(form.fields['captcha'], ReCaptchaField), not synthetic)

    def test_refund_supersedes_historical_review_but_preserves_pending_review(self):
        order = Order.objects.create(id_user=self.owner, created=timezone.now(), status='Refunded',
                                     subtotal=15, total=15)
        attempt = PaymentAttempt.objects.create(order=order, provider='Paypal', expected_total=15, status='Paid')
        PaymentEvent.objects.create(attempt=attempt, provider='Paypal', result='review')
        def shown():
            return str(present_order(account_orders(Order.objects.all()).get(pk=order.pk)).payment_label)
        self.assertEqual(shown(), 'Refunded')
        attempt.status='Review'
        attempt.save(update_fields=['status'])
        self.assertEqual(shown(), 'Payment requires review')
        attempt.status='Paid'
        attempt.save(update_fields=['status'])
        order.status='On hold'
        order.save(update_fields=['status'])
        self.assertEqual(shown(), 'Payment requires review')
        # There is no structured resolution field on events: a free-text note is insufficient.


class AuthenticationConcurrencyTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        if connection.vendor != 'postgresql':
            raise RuntimeError('F-12 concurrency requires isolated PostgreSQL 18.6.')
        super().setUpClass()

    def run_concurrently(self, callback):
        def run(index):
            connections.close_all()
            try:
                return callback(index)
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as executor:
            return list(executor.map(run, range(2)))

    def test_concurrent_activation_is_consumed_once(self):
        user = buyer(active=False)
        path = url('user_verification', user.pk, activation_tokens.make_token(user))
        result = self.run_concurrently(lambda _: Client().post(path).status_code)
        self.assertEqual(sorted(result), [200, 302])
        user.refresh_from_db()
        self.assertTrue(user.is_active)

    def test_concurrent_resend_sends_one_activation_mail(self):
        user = buyer(active=False)
        User.objects.filter(pk=user.pk).update(modified=timezone.now()-timedelta(minutes=2))
        with patch('applications.user.views.deliver_account_mail', return_value=True) as delivery, \
             patch('socket.socket.connect', side_effect=AssertionError('External network forbidden')):
            result = self.run_concurrently(lambda _: Client().post(url('user_resend_email'), {'email': user.email}).status_code)
        self.assertEqual(result, [302, 302])
        self.assertEqual(delivery.call_count, 1)

    def test_concurrent_password_reset_is_consumed_once(self):
        user = buyer()
        path = url('user_change_password', urlsafe_base64_encode(force_bytes(user.pk)),
                   default_token_generator.make_token(user))
        def reset(index):
            password = 'NewForestTrail456!' + str(index)
            response = Client().post(path, {'new_password': password, 'repeat_password': password})
            return list(response.wsgi_request._messages)[0].message
        result = self.run_concurrently(reset)
        self.assertEqual(sum('changed successfully' in value for value in result), 1)
        self.assertEqual(sum('invalid or has expired' in value for value in result), 1)

    def test_concurrent_normalized_registration_creates_one_account(self):
        def register(index):
            data = register_data()
            if index:
                data['email'] = data['email'].upper()
            return Client().post(url('user_register'), data).status_code
        with patch('django_recaptcha.fields.ReCaptchaField.validate', return_value=None), \
             patch('socket.socket.connect', side_effect=AssertionError('External network forbidden')):
            result = self.run_concurrently(register)
        self.assertEqual(sorted(result), [200, 302])
        self.assertEqual(User.objects.filter(email__iexact='new-f12@example.invalid').count(), 1)
        self.assertEqual(Cart.objects.count(), 1)
