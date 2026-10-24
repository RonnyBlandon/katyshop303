"""F-06C search regression on isolated PostgreSQL with pg_trgm."""

from django.db import connection
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext

from applications.product.models import Product
from applications.product.views import StoreView


class StoreSearchQueryTests(TestCase):
    def setUp(self):
        self.product = Product.objects.create(
            name='Producto F06C Sintetico', description='<p>Ficticio.</p>',
            price='12.00', stock=True, amount_stock=2, active=True)

    def test_match_uses_bounded_existence_query_before_pagination(self):
        view = StoreView()
        view.request = RequestFactory().get('/store/?kword=Producto F06C Sintetico')
        with CaptureQueriesContext(connection) as queries:
            products = view.get_queryset()
        self.assertEqual(len(queries), 1)
        self.assertIn('LIMIT 1', queries[0]['sql'].upper())
        self.assertIsNone(products._result_cache)
        self.assertEqual(list(products), [self.product])

    def test_missing_search_keeps_catalog_fallback_lazy(self):
        view = StoreView()
        view.request = RequestFactory().get('/store/?kword=ninguna-coincidencia-f06c')
        with CaptureQueriesContext(connection) as queries:
            products = view.get_queryset()
        self.assertEqual(len(queries), 2)
        self.assertTrue(all('LIMIT 1' in query['sql'].upper() for query in queries))
        self.assertIsNone(products._result_cache)
        self.assertEqual(list(products), [self.product])
