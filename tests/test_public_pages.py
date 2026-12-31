"""Bootstrap distribution and affected public UI, with local synthetic data."""
import base64
import hashlib
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.conf import settings
from django.core import mail
from django.db import connection
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse
from django.utils.translation import override

from applications.points.models import PointsSetting


class BootstrapDistributionTests(SimpleTestCase):
    def test_loaded_css_matches_official_release_integrity(self):
        css = (Path(settings.BASE_DIR) / 'static/css/bootstrap_css/bootstrap.min.css').read_bytes()
        self.assertEqual(base64.b64encode(hashlib.sha384(css).digest()).decode(),
                         'sRIl4kxILFvY47J16cr9ZwB07vP4J8+LH7qKQnuqkuIAvNWLzeN8tE5YBujZqJLB')

    def test_local_css_and_javascript_versions_remain_consistent(self):
        root = Path(settings.BASE_DIR)
        resources = list((root / 'static/css/bootstrap_css').glob('*.css'))
        resources += list((root / 'static/js/bootstrap_js').glob('*.js'))
        self.assertTrue(resources)
        for path in resources:
            with self.subTest(path=path.name):
                header = path.read_text(encoding='utf-8')[:350]
                self.assertIn('v5.3.8', header)
                self.assertIn('MIT', header)


class PublicPresentationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        if connection.vendor != 'postgresql':
            raise RuntimeError('F-13 requires isolated PostgreSQL 18.7.')
        super().setUpClass()

    def setUp(self):
        PointsSetting.objects.create(earning_points_rate=1, redemption_rate=35)
        network = patch('socket.socket.connect', side_effect=AssertionError('External network forbidden'))
        network.start()
        self.addCleanup(network.stop)
        captcha = patch('applications.user.captcha.ShopReCaptchaField.validate', return_value=None)
        captcha.start()
        self.addCleanup(captcha.stop)

    def test_contact_labels_and_validation_errors_are_present(self):
        response = self.client.get(reverse('home_app:contact'))
        self.assertContains(response, '<h1 id="contact-title">')
        for field in ('name', 'last_name', 'email', 'affair', 'message'):
            self.assertContains(response, f'for="id_{field}"')
        invalid = self.client.post(reverse('home_app:contact'), {})
        self.assertContains(invalid, 'role="alert"')
        self.assertContains(invalid, 'This field is required.', count=5)
        self.assertEqual(len(mail.outbox), 0)

    def test_contact_post_keeps_csrf_and_in_memory_delivery(self):
        client = Client(enforce_csrf_checks=True)
        path = reverse('home_app:contact')
        self.assertEqual(client.post(path, {}).status_code, 403)
        client.get(path)
        result = client.post(path, {'name': 'Synthetic', 'last_name': 'Visitor',
            'email': 'f13@example.invalid', 'affair': 'Synthetic local test', 'message': 'Local fixture.',
            'g-recaptcha-response': 'synthetic', 'csrfmiddlewaretoken': client.cookies['csrftoken'].value})
        self.assertEqual(result.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)

    def test_information_pages_share_landmark_and_keep_content(self):
        for route, title in [('terms', 'TERMS AND CONDITIONS'), ('privacy_policy', 'PRIVACY POLICY'),
                             ('points_rules', 'Points Rules')]:
            response = self.client.get(reverse('home_app:' + route))
            self.assertContains(response, '<main class="terms ks-container"')
            self.assertContains(response, f'<h1>{title}</h1>')

    def test_points_rules_rates_render_for_guest_and_buyer_in_both_languages(self):
        setting = PointsSetting.objects.get()
        setting.earning_points_rate = 2
        setting.redemption_rate = 40
        setting.save(update_fields=['earning_points_rate', 'redemption_rate'])
        buyer = get_user_model().objects.create_user(
            'Synthetic', 'Buyer', 'f13-points@example.invalid', 'Password123',
            validation_code='ABC123')
        buyer.is_active = True
        buyer.save(update_fields=['is_active'])

        class MainText(HTMLParser):
            def __init__(self):
                super().__init__()
                self.in_main = False
                self.in_paragraph = False
                self.nested_heading = False
                self.text = []

            def handle_starttag(self, tag, attrs):
                if tag == 'main':
                    self.in_main = True
                if self.in_main and tag == 'p':
                    self.in_paragraph = True
                if self.in_main and tag == 'h2' and self.in_paragraph:
                    self.nested_heading = True

            def handle_endtag(self, tag):
                if tag == 'p':
                    self.in_paragraph = False
                if tag == 'main':
                    self.in_main = False

            def handle_data(self, data):
                if self.in_main:
                    self.text.append(data)

        for language in ('en', 'es'):
            for authenticated in (False, True):
                with self.subTest(language=language, authenticated=authenticated), override(language):
                    if authenticated:
                        self.client.force_login(buyer)
                    else:
                        self.client.logout()
                    self.client.cookies['django_language'] = language
                    response = self.client.get(reverse('home_app:points_rules'))
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.context['earning_points_rate'], 2)
                    self.assertEqual(response.context['point_redemption_rate'], 40)
                    self.assertEqual(response.context['points_to_win'], 200)
                    parsed = MainText()
                    parsed.feed(response.content.decode())
                    text = ' '.join(' '.join(parsed.text).split())
                    self.assertIn('1 USD paid = 2 points' if language == 'en' else '1 USD pagado = 2 puntos', text)
                    self.assertIn('40 ' + ('points' if language == 'en' else 'puntos'), text)
                    self.assertIn('200 ' + ('points' if language == 'en' else 'puntos'), text)
                    self.assertIn('100 USD paid' if language == 'en' else '100 USD pagados', text)
                    self.assertFalse(parsed.nested_heading)

    def test_points_rules_without_setting_does_not_show_invented_rates(self):
        PointsSetting.objects.all().delete()
        response = self.client.get(reverse('home_app:points_rules'))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['points_rates_available'])
        self.assertNotContains(response, 'Earning rate:')
        self.assertNotContains(response, 'Redemption rate:')
        self.assertContains(response, 'Current conversion rates are not available.')

    def test_single_local_bootstrap_stylesheet_without_javascript_plugins(self):
        response = self.client.get(reverse('home_app:contact'))
        self.assertContains(response, 'bootstrap_css/bootstrap.min.css?v=5.3.8', count=1)
        self.assertNotContains(response, 'bootstrap_js/')
        self.assertNotContains(response, 'cdn.jsdelivr.net')

    def test_missing_page_keeps_404_and_offers_internal_navigation_in_both_languages(self):
        for language, title in [('es', 'Página no encontrada'), ('en', 'Page not found')]:
            self.client.cookies['django_language'] = language
            response = self.client.get('/f13-missing-page/')
            self.assertContains(response, title, status_code=404)
            self.assertContains(response, reverse('product_app:store'), status_code=404)
