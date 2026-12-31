"""Render public legal pages in both supported languages without database or network."""
import unittest
from tests import test_config_local_commercial as harness


class LegalPagesTests(unittest.TestCase):
    def test_legal_documents_and_points_match_current_checkout(self):
        harness.LocalCommercialTests().isolated("""
from types import SimpleNamespace
from django.test import Client
from django.urls import reverse
from unittest.mock import patch
for lang, expected in {
    'en': [('terms', 'Cancellations, returns and refunds', 'PayPal is the only active payment provider'),
           ('privacy_policy', 'Cookies and browser storage', 'guest cart cookie'),
           ('points_rules', 'Refunds and point adjustments', 'Earning rate:')],
    'es': [('terms', 'Cancelaciones, devoluciones y reembolsos', 'PayPal es el único proveedor'),
           ('privacy_policy', 'Cookies y almacenamiento del navegador', 'cookie del carrito de visitantes'),
           ('points_rules', 'Reembolsos y ajustes de puntos', 'Tasa de acumulación:')],
}.items():
    client = Client(HTTP_HOST='localhost:8000', HTTP_ACCEPT_LANGUAGE=lang)
    client.cookies['django_language'] = lang
    with patch('applications.home.views.PointsSetting.objects.get_point_setting',
               return_value=SimpleNamespace(earning_points_rate=1, redemption_rate=35)):
        for name, title, text in expected:
            response = client.get(reverse('home_app:' + name))
            html = response.content.decode('utf-8')
            assert response.status_code == 200, (lang, name, response.status_code)
            assert title in html and text in html, (lang, name)
            assert '2027 KatyShop303' in html
            assert '35' in html if name == 'points_rules' else 'katyshop303@gmail.com' in html
            assert reverse('home_app:terms') in html and reverse('home_app:privacy_policy') in html
""")
