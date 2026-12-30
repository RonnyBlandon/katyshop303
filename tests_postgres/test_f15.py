"""F-15: synthetic email and reCAPTCHA contracts; isolated PostgreSQL only."""
from contextlib import redirect_stdout
from io import StringIO
import json
import re
from smtplib import SMTPException
from unittest.mock import patch
from urllib.error import URLError

from django.conf import settings
from django.contrib import admin
from django.core import mail
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django_recaptcha.client import RecaptchaResponse

from applications.home.forms import ContactForm
from applications.order.models import Order, PaymentNotification, ShippingCompany, Tracking
from applications.order.payment_service import _notification, retry_failed_notification
from applications.points.models import PointsSetting, UserPoint
from applications.product.models import Product
from applications.user.authentication import deliver_account_mail
from applications.user.authentication import activation_tokens
from applications.user.forms import UserLoginForm, UserProfileForm, UserRegisterForm
from applications.user.models import Country, User
from tests_postgres.test_f05b import make_product, make_user, pay, prepared
from tests_postgres.test_f12 import buyer, register_data, url

if settings.SETTINGS_MODULE != 'katyshop303.settings.postgres_test' or connection.vendor != 'postgresql':
    raise RuntimeError('F-15 requires the isolated PostgreSQL 18.6 settings and runner.')


def response(action='login', **extra):
    return RecaptchaResponse(True, action=action, extra_data={
        'score': 0.9, 'hostname': 'testserver', **extra})


class CaptchaAuditTests(SimpleTestCase):
    def field(self):
        return UserLoginForm().fields['captcha']

    def test_missing_token_never_contacts_provider(self):
        with patch('django_recaptcha.client.submit') as submit:
            for value in ('', None):
                with self.assertRaises(ValidationError):
                    self.field().clean(value)
            submit.assert_not_called()

    def test_valid_v3_action_score_and_host(self):
        with patch('django_recaptcha.client.submit', return_value=response()) as submit:
            self.assertEqual(self.field().clean('synthetic-token'), 'synthetic-token')
        self.assertEqual(submit.call_args.kwargs['private_key'], settings.RECAPTCHA_PRIVATE_KEY)

    def test_invalid_and_duplicate_tokens_rejected_without_echoing_provider(self):
        for code in ('invalid-input-response', 'timeout-or-duplicate', 'PRIVATE PROVIDER TEXT'):
            with self.subTest(code=code), patch('django_recaptcha.client.submit', return_value=
                    RecaptchaResponse(False, error_codes=[code])):
                with self.assertLogs(level='WARNING') as logs, self.assertRaises(ValidationError) as caught:
                    self.field().clean('PRIVATE TOKEN')
                self.assertNotIn(code, str(caught.exception))
                self.assertNotIn('PRIVATE', ' '.join(logs.output))

    def test_transport_and_malformed_responses_fail_as_validation_errors(self):
        for error in (TimeoutError('PRIVATE'), URLError('PRIVATE'), OSError('PRIVATE'),
                      ValueError('PRIVATE'), KeyError('PRIVATE'), TypeError('PRIVATE')):
            with self.subTest(error=type(error).__name__), patch(
                    'django_recaptcha.client.submit', side_effect=error):
                with self.assertRaises(ValidationError) as caught:
                    self.field().clean('synthetic')
                self.assertNotIn('PRIVATE', str(caught.exception))

    def test_bad_scores_fail_closed(self):
        for score in (0.49, None, 'bad', float('nan'), float('inf'), True, -1, 1.1, 10**400):
            with self.subTest(score=score), patch('django_recaptcha.client.submit',
                    return_value=response(score=score)):
                with self.assertRaises(ValidationError):
                    self.field().clean('synthetic')

    def test_missing_score_and_wrong_action_or_hostname_fail_closed(self):
        results = [response(action=None), response(action='register'), response(hostname='evil.invalid'),
                   RecaptchaResponse(True, action='login', extra_data={'hostname': 'testserver'}),
                   response(hostname=None), response(hostname='testserver.evil.invalid')]
        for result in results:
            with self.subTest(result=result.extra_data), patch('django_recaptcha.client.submit', return_value=result):
                with self.assertRaises(ValidationError):
                    self.field().clean('synthetic')

    def test_all_existing_protected_forms_have_distinct_actions_and_threshold(self):
        forms = [(UserLoginForm(), 'login'), (UserRegisterForm(), 'register'),
                 (UserProfileForm(id_user=1), 'profile'), (ContactForm(), 'contact')]
        for form, action in forms:
            with self.subTest(action=action):
                field = form.fields['captcha']
                self.assertEqual(field.widget.action, action)
                self.assertEqual(field.widget.required_score, 0.5)
                self.assertIn(action, str(field.widget.render('captcha', None)))
                # Isolated settings deliberately use the same synthetic value for
                # both keys; use distinct values when checking secret disclosure.
                field.private_key = 'synthetic-private-only'
                self.assertNotIn(field.private_key, str(field.widget.render('captcha', None)))

    def test_real_library_transport_uses_post_timeout_and_synthetic_credentials(self):
        from unittest.mock import Mock
        from django_recaptcha.client import submit
        transport = Mock()
        transport.open.return_value.read.return_value = json.dumps({
            'success': True, 'score': .9, 'action': 'login', 'hostname': 'testserver'}).encode()
        with patch('django_recaptcha.client.build_opener', return_value=transport):
            result = submit('synthetic-token', 'synthetic-private', '')
        request = transport.open.call_args.args[0]
        self.assertEqual(request.get_method(), 'POST')
        self.assertEqual(request.full_url, 'https://www.google.com/recaptcha/api/siteverify')
        self.assertIn(b'response=synthetic-token', request.data)
        self.assertEqual(transport.open.call_args.kwargs['timeout'], 10)
        self.assertTrue(result.is_valid)

    def test_mail_zero_result_is_not_success(self):
        from unittest.mock import Mock
        message = Mock()
        message.send.return_value = 0
        self.assertFalse(deliver_account_mail(message))

    def test_real_django_smtp_backend_with_fully_mocked_transport(self):
        from katyshop303.settings.base import MAILERS as smtp_mailers
        for stage in (None, 'connect', 'starttls', 'login', 'sendmail'):
            with self.subTest(stage=stage), override_settings(MAILERS=smtp_mailers), patch(
                    'django.core.mail.backends.smtp.smtplib.SMTP') as smtp, patch(
                    'django.core.mail.backends.smtp.DNS_NAME.get_fqdn', return_value='synthetic.invalid'):
                smtp.return_value.sendmail.return_value = {}
                if stage == 'connect':
                    smtp.side_effect = TimeoutError('PRIVATE CONNECTION')
                elif stage:
                    getattr(smtp.return_value, stage).side_effect = SMTPException('PRIVATE SMTP')
                message = mail.EmailMultiAlternatives('Synthetic', 'Synthetic message',
                    'local@example.invalid', ['recipient@example.invalid'])
                self.assertEqual(deliver_account_mail(message), stage is None)
                self.assertEqual(smtp.call_args.args, ('smtp.gmail.com', 587))
                self.assertEqual(smtp.call_args.kwargs['timeout'], 10)
                if stage is None:
                    smtp.return_value.starttls.assert_called_once()
                    smtp.return_value.login.assert_called_once_with('local@example.invalid', 'synthetic-local-only')
                    smtp.return_value.sendmail.assert_called_once()
                    smtp.return_value.quit.assert_called_once()

    def test_minimum_score_is_accepted_and_non_boolean_success_is_rejected(self):
        with patch('django_recaptcha.client.submit', return_value=response(score=.5)):
            self.assertEqual(self.field().clean('synthetic'), 'synthetic')
        result = response()
        result.is_valid = 'true'
        with patch('django_recaptcha.client.submit', return_value=result), self.assertRaises(ValidationError):
            self.field().clean('synthetic')

    def test_repeated_token_is_verified_again_and_provider_duplicate_is_rejected(self):
        with patch('django_recaptcha.client.submit', side_effect=[response(),
                RecaptchaResponse(False, error_codes=['timeout-or-duplicate'])]) as submit:
            self.field().clean('same-synthetic-token')
            with self.assertRaises(ValidationError):
                self.field().clean('same-synthetic-token')
        self.assertEqual(submit.call_count, 2)

    def test_success_with_provider_quota_warning_is_rejected(self):
        result = response()
        result.error_codes = ['Over free quota.']
        with patch('django_recaptcha.client.submit', return_value=result), self.assertRaises(ValidationError):
            self.field().clean('synthetic')

    @override_settings(SETTINGS_MODULE='katyshop303.settings.prod', SANDBOX_LOCAL_CAPTCHA=True,
                       ALLOWED_HOSTS=['127.0.0.1'])
    def test_production_does_not_bypass_with_local_flag_or_test_credentials(self):
        from django_recaptcha.constants import TEST_PRIVATE_KEY
        from django_recaptcha.fields import ReCaptchaField
        request = RequestFactory().get('/', HTTP_HOST='127.0.0.1:8000', REMOTE_ADDR='127.0.0.1')
        field = UserLoginForm(request=request).fields['captcha']
        self.assertIsInstance(field, ReCaptchaField)
        field.private_key = TEST_PRIVATE_KEY
        with patch('django_recaptcha.client.submit') as submit, self.assertRaises(ValidationError):
            field.clean('synthetic')
        submit.assert_not_called()

    def test_malformed_json_from_real_client_fails_as_form_error(self):
        from unittest.mock import Mock
        for payload in (b'not-json', b'{}', b'[]', b'{"success":true,"score":null}'):
            transport = Mock()
            transport.open.return_value.read.return_value = payload
            with patch('django_recaptcha.client.build_opener', return_value=transport), self.assertRaises(ValidationError):
                self.field().clean('synthetic')


class ProtectedFormAuditTests(TestCase):
    """Exercise the real field through views, mocking only Google's response."""
    def setUp(self):
        self.owner = buyer('protected-f15@example.invalid')

    def test_provider_outage_blocks_login_register_contact_and_profile(self):
        cases = [(url('user_login'), {'email': self.owner.email, 'password': 'OldForestTrail123!'}),
                 (url('user_register'), register_data(email='blocked-f15@example.invalid')),
                 (reverse('home_app:contact'), {'name': 'Test', 'last_name': 'Person',
                    'email': self.owner.email, 'affair': 'Test', 'message': 'Hello'})]
        with patch('django_recaptcha.client.submit', side_effect=TimeoutError('PRIVATE')):
            for path, data in cases:
                with self.subTest(path=path):
                    result = self.client.post(path, {**data, 'captcha': 'synthetic'})
                    self.assertEqual(result.status_code, 200)
                    self.assertIn('captcha', result.context['form'].errors)
                    self.assertNotContains(result, 'PRIVATE')
                    self.assertNotIn('_auth_user_id', self.client.session)
            self.client.force_login(self.owner)
            result = self.client.post(url('user_profile'), {'name': 'Changed',
                'last_name': self.owner.last_name, 'phone_number': '', 'captcha': 'synthetic'})
            self.assertIn('captcha', result.context['form'].errors)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.name, 'Synthetic')
        self.assertFalse(User.objects.filter(email='blocked-f15@example.invalid').exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_all_protected_views_accept_valid_expected_provider_response(self):
        with patch('django_recaptcha.client.submit', return_value=response('login')):
            result = self.client.post(url('user_login'), {'email': self.owner.email,
                'password': 'OldForestTrail123!', 'captcha': 'synthetic'})
        self.assertEqual(result.status_code, 302)
        self.assertEqual(self.client.session['_auth_user_id'], str(self.owner.pk))
        with patch('django_recaptcha.client.submit', return_value=response('profile')):
            result = self.client.post(url('user_profile'), {'name': 'Changed',
                'last_name': self.owner.last_name, 'phone_number': '', 'captcha': 'synthetic'})
        self.assertEqual(result.status_code, 302)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.name, 'Changed')
        self.client.logout()
        with patch('django_recaptcha.client.submit', return_value=response('register')):
            result = self.client.post(url('user_register'), register_data(
                email='valid-f15@example.invalid', captcha='synthetic'))
        self.assertEqual(result.status_code, 302)
        self.assertTrue(User.objects.filter(email='valid-f15@example.invalid', is_active=False).exists())
        with patch('django_recaptcha.client.submit', return_value=response('contact')):
            result = self.client.post(reverse('home_app:contact'), {'name': 'Test', 'last_name': 'Person',
                'email': self.owner.email, 'affair': 'Test', 'message': 'Hello', 'captcha': 'synthetic'})
        self.assertEqual(result.status_code, 302)
        self.assertEqual(len(mail.outbox), 3)

    def test_missing_or_rejected_captcha_cannot_register_or_login(self):
        with patch('django_recaptcha.client.submit', return_value=RecaptchaResponse(False)) as submit:
            for token in ('', 'rejected'):
                for path, data in [(url('user_login'), {'email': self.owner.email, 'password': 'OldForestTrail123!'}),
                        (url('user_register'), register_data(email='invalid-f15@example.invalid'))]:
                    result = self.client.post(path, {**data, 'captcha': token})
                    self.assertEqual(result.status_code, 200)
                    self.assertIn('captcha', result.context['form'].errors)
                    self.assertNotIn('_auth_user_id', self.client.session)
            self.assertEqual(submit.call_count, 2)
        self.assertFalse(User.objects.filter(email='invalid-f15@example.invalid').exists())
        self.assertEqual(len(mail.outbox), 0)


class MailAuditTests(TestCase):
    @classmethod
    def setUpClass(cls):
        if connection.vendor != 'postgresql' or settings.SETTINGS_MODULE != 'katyshop303.settings.postgres_test':
            raise RuntimeError('F-15 requires the isolated PostgreSQL runner.')
        super().setUpClass()

    def setUp(self):
        self.owner = buyer('f15@example.invalid')
        self.captcha = patch('applications.user.captcha.ShopReCaptchaField.validate', return_value=None)
        self.captcha.start()
        self.addCleanup(self.captcha.stop)

    def test_registration_does_not_enumerate_existing_addresses(self):
        bodies = []
        for email in ('fresh-f15@example.invalid', self.owner.email, 'FRESH-F15@EXAMPLE.INVALID'):
            result = self.client.post(url('user_register'), register_data(email=email), follow=True)
            self.assertEqual(result.redirect_chain, [(url('user_thank_you'), 302)])
            bodies.append(re.sub(rb'name="csrfmiddlewaretoken" value="[^"]+"',
                                 b'name="csrfmiddlewaretoken" value="MASKED"', result.content))
        self.assertEqual(bodies[0], bodies[1])
        self.assertEqual(bodies[1], bodies[2])
        self.assertEqual(User.objects.filter(email__iexact='fresh-f15@example.invalid').count(), 1)
        self.assertEqual(len(mail.outbox), 2)

    def test_contact_smtp_failure_does_not_print_private_exception(self):
        output = StringIO()
        with redirect_stdout(output), patch('applications.home.views.send_mail',
                side_effect=SMTPException('PRIVATE PASSWORD synthetic')):
            result = self.client.post(reverse('home_app:contact'), {
                'name': 'Test', 'last_name': 'Person', 'email': 'sender@example.invalid',
                'affair': 'Test', 'message': 'Hello', 'captcha': 'synthetic'}, follow=True)
        self.assertNotIn('PRIVATE', output.getvalue())
        self.assertContains(result, 'Sending failed')

    def test_contact_recipient_and_from_are_administrator(self):
        self.client.post(reverse('home_app:contact'), {'name': 'Test', 'last_name': 'Person',
            'email': 'sender@example.invalid', 'affair': 'Test', 'message': 'Hello', 'captcha': 'synthetic'})
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['local@example.invalid'])
        self.assertEqual(mail.outbox[0].from_email, 'local@example.invalid')

    def test_contact_zero_send_result_is_reported_as_failure(self):
        with patch('applications.home.views.send_mail', return_value=0):
            result = self.client.post(reverse('home_app:contact'), {'name': 'Test', 'last_name': 'Person',
                'email': self.owner.email, 'affair': 'Test', 'message': 'Hello', 'captcha': 'synthetic'}, follow=True)
        self.assertContains(result, 'Sending failed')

    def test_registration_recovery_activation_and_reset_recipient_boundaries(self):
        self.client.post(url('user_register'), register_data(email='recipient-f15@example.invalid'))
        user = User.objects.get(email='recipient-f15@example.invalid')
        self.assertEqual([message.to for message in mail.outbox],
                         [[user.email], ['local@example.invalid']])
        self.assertTrue(all(not message.cc and not message.bcc for message in mail.outbox))
        self.assertNotIn(user.email, mail.outbox[1].body)
        mail.outbox.clear()
        self.client.post(url('user_verification', user.pk, activation_tokens.make_token(user)))
        self.assertEqual([message.to for message in mail.outbox], [['local@example.invalid']])
        self.assertNotIn(user.email, mail.outbox[0].body)
        mail.outbox.clear()
        self.client.post(url('recover_password'), {'email': user.email})
        self.assertEqual([message.to for message in mail.outbox], [[user.email]])
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode
        user.refresh_from_db()
        path = url('user_change_password', urlsafe_base64_encode(force_bytes(user.pk)),
                   default_token_generator.make_token(user))
        mail.outbox.clear()
        self.client.post(path, {'new_password': 'AnotherForest123!', 'repeat_password': 'AnotherForest123!'})
        self.assertEqual([message.to for message in mail.outbox], [['local@example.invalid']])
        for private in (user.email, 'AnotherForest123!', path):
            self.assertNotIn(private, mail.outbox[0].body)

    def test_delivery_failure_registration_response_is_neutral(self):
        with patch('django.core.mail.message.EmailMultiAlternatives.send', side_effect=SMTPException('PRIVATE')):
            for email in ('failed-f15@example.invalid', self.owner.email):
                result = self.client.post(url('user_register'), register_data(email=email), follow=True)
                self.assertEqual(result.redirect_chain, [(url('user_thank_you'), 302)])
                self.assertNotContains(result, 'temporarily unavailable')
                self.assertNotContains(result, 'PRIVATE')
        self.assertTrue(User.objects.filter(email='failed-f15@example.invalid', is_active=False).exists())

    def test_profile_password_notice_contains_only_internal_identity(self):
        self.client.force_login(self.owner)
        self.client.post(url('user_profile'), {'name': self.owner.name, 'last_name': self.owner.last_name,
            'phone_number': '', 'current_password': 'OldForestTrail123!',
            'new_password': 'NewForestTrail456!', 'repeat_password': 'NewForestTrail456!', 'captcha': 'synthetic'})
        self.assertEqual(len(mail.outbox), 1)
        notice = mail.outbox[0]
        self.assertEqual(notice.to, ['local@example.invalid'])
        for private in (self.owner.email, self.owner.name, 'NewForestTrail456!', 'OldForestTrail123!'):
            self.assertNotIn(private, notice.body)

    def test_stock_notice_waits_for_commit_and_does_not_escape_rollback(self):
        with self.captureOnCommitCallbacks(execute=True):
            with self.assertRaises(ValueError), transaction.atomic():
                make_product(stock=2)
                self.assertEqual(len(mail.outbox), 0)
                raise ValueError('rollback')
        self.assertEqual(len(mail.outbox), 0)
        with self.captureOnCommitCallbacks(execute=True):
            make_product(stock=2)
            self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(len(mail.outbox), 1)

    def test_account_timeout_is_neutral_and_resend_keeps_account(self):
        with patch('django.core.mail.message.EmailMultiAlternatives.send', side_effect=TimeoutError('PRIVATE')):
            result = self.client.post(url('recover_password'), {'email': self.owner.email}, follow=True)
        self.assertContains(result, 'If this email is registered')
        self.assertNotContains(result, 'PRIVATE')


class OrderMailAuditTests(TestCase):
    def setUp(self):
        Country.objects.create(name='Puerto Rico')
        PointsSetting.objects.create(redemption_rate=35, earning_points_rate=1)
        self.buyer = make_user('order-f15@example.invalid')
        self.product = make_product(stock=5)
        self.points = UserPoint.objects.create(id_user=self.buyer, points=100)
        self.order = prepared(self.buyer, self.product, points=35)
        self.attempt = self.order.payment_attempt

    def test_real_locmem_order_messages_have_separate_recipients(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(pay(self.attempt, 'evt-mail'), 'paid')
            self.assertEqual(len(mail.outbox), 0)
        self.assertEqual([message.to for message in mail.outbox],
                         [[self.buyer.email], ['local@example.invalid']])
        self.assertTrue(all(message.alternatives for message in mail.outbox))
        self.assertEqual(PaymentNotification.objects.get(order=self.order).status, 'Sent')
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(pay(self.attempt, 'evt-mail'), 'duplicate')
            self.assertEqual(pay(self.attempt, 'evt-mail-duplicate'), 'duplicate')
        self.assertEqual(len(mail.outbox), 2)

    def test_smtp_failure_is_sanitized_and_does_not_undo_payment(self):
        with patch('applications.order.payment_service.send_order_to_user',
                side_effect=SMTPException('PRIVATE PASSWORD smtp://secret')), self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(pay(self.attempt), 'paid')
        notification = PaymentNotification.objects.get(order=self.order)
        self.assertEqual(notification.status, 'Failed')
        self.assertEqual(notification.last_error, 'SMTPException')
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, 'On hold')
        self.assertEqual(Product.objects.get(pk=self.product.pk).amount_stock, 4)
        self.assertEqual(UserPoint.objects.get(pk=self.points.pk).points, 74)
        self.assertFalse(retry_failed_notification(self.order.pk, None))

    def test_admin_failure_after_customer_acceptance_is_uncertain_and_not_automatically_retried(self):
        original = mail.EmailMultiAlternatives.send
        def send(message, *args, **kwargs):
            if message.to == ['local@example.invalid']:
                raise SMTPException('PRIVATE ADMIN FAILURE')
            return original(message, *args, **kwargs)
        with patch('django.core.mail.message.EmailMultiAlternatives.send', new=send), self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(pay(self.attempt), 'paid')
        self.assertEqual([message.to for message in mail.outbox], [[self.buyer.email]])
        notification = PaymentNotification.objects.get(order=self.order)
        self.assertEqual(notification.status, 'Failed')
        _notification(self.order.pk)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(PaymentNotification.objects.get(pk=notification.pk).attempts, 1)

    def test_interruption_keeps_sending_and_blocks_automatic_redelivery(self):
        PaymentNotification.objects.create(order=self.order)
        with patch('applications.order.payment_service.send_order_to_user', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                _notification(self.order.pk)
        self.assertEqual(PaymentNotification.objects.get(order=self.order).status, 'Sending')
        with patch('applications.order.payment_service.send_order_to_user') as send:
            _notification(self.order.pk)
            send.assert_not_called()

    def test_rollback_discards_both_notification_and_callback(self):
        with self.captureOnCommitCallbacks(execute=True):
            with self.assertRaises(ValueError), transaction.atomic():
                self.assertEqual(pay(self.attempt), 'paid')
                raise ValueError('rollback')
        self.assertEqual(len(mail.outbox), 0)
        self.assertFalse(PaymentNotification.objects.filter(order=self.order).exists())
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, 'Pending')
        self.assertEqual(Product.objects.get(pk=self.product.pk).amount_stock, 5)
        self.assertEqual(UserPoint.objects.get(pk=self.points.pk).points, 100)

    def test_zero_backend_result_does_not_mark_order_notification_sent(self):
        with patch('django.core.mail.message.EmailMultiAlternatives.send', return_value=0), \
                self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(pay(self.attempt), 'paid')
        self.assertEqual(PaymentNotification.objects.get(order=self.order).status, 'Failed')

    def test_tracking_smtp_failure_is_reported_without_state_change_or_private_text(self):
        Order.objects.filter(pk=self.order.pk).update(status='On hold')
        carrier = ShippingCompany.objects.create(name='Synthetic', tracking_link='https://carrier.invalid/')
        Tracking.objects.create(shipping_company=carrier, id_order=self.order, tracking='ABC',
                                shipping_date=timezone.localdate())
        model_admin = admin.site._registry[Order]
        status = Order.objects.get(pk=self.order.pk).status
        with patch.object(model_admin, 'message_user') as report, patch(
                'django.core.mail.message.EmailMultiAlternatives.send', side_effect=SMTPException('PRIVATE')):
            model_admin.send_order_tracking_email(RequestFactory().post('/admin/order/order/'),
                                                 Order.objects.filter(pk=self.order.pk))
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, status)
        self.assertNotIn('PRIVATE', str(report.call_args_list))
        self.assertTrue(any(call.kwargs.get('level') == 'error' for call in report.call_args_list))

    def test_safe_tracking_link_is_preserved_and_explicit_action_can_be_repeated(self):
        Order.objects.filter(pk=self.order.pk).update(status='On hold')
        carrier = ShippingCompany.objects.create(name='Synthetic', tracking_link='https://carrier.invalid/')
        Tracking.objects.create(shipping_company=carrier, id_order=self.order, tracking='ABC',
                                shipping_date=timezone.localdate())
        model_admin = admin.site._registry[Order]
        for _ in range(2):
            with patch.object(model_admin, 'message_user'):
                model_admin.send_order_tracking_email(RequestFactory().post('/admin/order/order/'),
                                                     Order.objects.filter(pk=self.order.pk))
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn('https://carrier.invalid/ABC', mail.outbox[0].alternatives[0].content)

    def test_unpaid_order_with_tracking_cannot_send_shipment_email(self):
        carrier = ShippingCompany.objects.create(name='Synthetic', tracking_link='https://carrier.invalid/')
        Tracking.objects.create(shipping_company=carrier, id_order=self.order, tracking='ABC',
                                shipping_date=timezone.localdate())
        model_admin = admin.site._registry[Order]
        with patch.object(model_admin, 'message_user') as report:
            model_admin.send_order_tracking_email(RequestFactory().post('/admin/order/order/'),
                                                 Order.objects.filter(pk=self.order.pk))
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, 'Pending')
        self.assertTrue(any(call.kwargs.get('level') == 'error' for call in report.call_args_list))

    def test_tracking_without_rows_is_reported_without_crashing(self):
        model_admin = admin.site._registry[Order]
        request = RequestFactory().post('/admin/order/order/')
        with patch.object(model_admin, 'message_user') as report:
            model_admin.send_order_tracking_email(request, Order.objects.filter(pk=self.order.pk))
        self.assertEqual(len(mail.outbox), 0)
        self.assertTrue(report.called)

    def test_tracking_message_recipient_and_unsafe_link(self):
        Order.objects.filter(pk=self.order.pk).update(status='On hold')
        carrier = ShippingCompany.objects.create(name='Synthetic', tracking_link='https://carrier.invalid/')
        Tracking.objects.create(shipping_company=carrier, id_order=self.order, tracking='ABC',
                                shipping_date=timezone.localdate(), tracking_link='javascript:alert(1)')
        model_admin = admin.site._registry[Order]
        with patch.object(model_admin, 'message_user'):
            model_admin.send_order_tracking_email(RequestFactory().post('/admin/order/order/'),
                                                 Order.objects.filter(pk=self.order.pk))
        self.assertEqual(mail.outbox[0].to, [self.buyer.email])
        self.assertNotIn('javascript:', mail.outbox[0].alternatives[0].content)
