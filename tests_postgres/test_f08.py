"""F-08 storefront rendering and safe cart actions on disposable PostgreSQL."""
from django.test import Client, TestCase
from django.urls import reverse

from applications.product.models import Category, Product


class StorefrontTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name='Synthetic category')
        self.product = Product.objects.create(
            name='Synthetic canvas bag', description='<p>Fictional.</p>',
            price='15.00', stock=True, amount_stock=3, active=True,
        )
        self.product.category.add(self.category)

    def test_home_and_navigation_render_catalog_data(self):
        response = self.client.get(reverse('home_app:home'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<html lang="en">')
        self.assertContains(response, 'Synthetic canvas bag')
        self.assertContains(response, self.category.name)
        self.assertContains(response, reverse('product_app:store'))
        self.assertContains(response, 'name="kword"')
        self.assertContains(response, 'id="mini-cart"')
        self.assertContains(response, 'aria-controls="ks-primary-nav"')
        self.assertContains(response, 'aria-modal="true"')
        self.assertContains(response, 'aria-label="My account"')
        self.assertContains(response, 'id="btn-accept-cookies"')
        self.assertNotContains(response, 'Free shipping on all products')

    def test_home_without_products_has_honest_empty_state(self):
        self.product.delete()
        response = self.client.get(reverse('home_app:home'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'The catalog is being prepared.')
        self.assertNotContains(response, 'Synthetic category')

    def test_search_match_and_no_match_do_not_show_whole_catalog(self):
        match = self.client.get(reverse('product_app:store'),
                                {'kword': 'Synthetic canvas bag'})
        self.assertEqual(match.status_code, 200)
        self.assertEqual(match.context['page_obj'].paginator.count, 1)
        self.assertContains(match, 'Synthetic canvas bag')
        missing = self.client.get(reverse('product_app:store'),
                                  {'kword': 'impossibleunmatchedphrase'})
        self.assertEqual(missing.status_code, 200)
        self.assertEqual(missing.context['page_obj'].paginator.count, 0)
        self.assertContains(missing, 'No products found')
        self.assertNotContains(missing, 'Synthetic canvas bag')

    def test_empty_catalog_and_category_are_distinct(self):
        self.product.delete()
        store = self.client.get(reverse('product_app:store'))
        category = self.client.get(reverse('product_app:category',
                                           args=[self.category.slug]))
        self.assertContains(store, 'The catalog is empty')
        self.assertContains(category, 'No products in this category')

    def test_category_keeps_product_card_and_navigation(self):
        response = self.client.get(reverse('product_app:category',
                                           args=[self.category.slug]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.product.name)
        self.assertContains(response, 'View product')
        self.assertContains(response, reverse('product_app:store'))

    def test_card_controls_only_offer_available_products(self):
        unavailable = Product.objects.create(
            name='Synthetic sold out', description='<p>Fictional.</p>',
            price='9.00', stock=True, amount_stock=0, active=True,
        )
        hidden = Product.objects.create(
            name='Synthetic hidden', description='<p>Fictional.</p>',
            price='8.00', stock=True, amount_stock=2, active=False,
        )
        response = self.client.get(reverse('product_app:store'))
        self.assertContains(response, reverse('cart_app:add_cart_store',
                                               args=[self.product.pk]))
        self.assertNotContains(response, reverse('cart_app:add_cart_store',
                                                  args=[unavailable.pk]))
        self.assertNotContains(response, hidden.name)
        self.assertContains(response, 'Out of stock')

    def test_cart_post_csrf_and_preview(self):
        protected = Client(enforce_csrf_checks=True)
        protected.get(reverse('product_app:store'))
        add = reverse('cart_app:add_cart_store', args=[self.product.pk])
        self.assertEqual(protected.get(add).status_code, 405)
        self.assertEqual(protected.post(add).status_code, 403)
        token = protected.cookies['csrftoken'].value
        response = protected.post(add, {'next': reverse('product_app:store')},
                                  HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 302)
        preview = protected.get(reverse('product_app:store'))
        self.assertContains(preview, 'class="quantity-items"')
        self.assertContains(preview, 'Synthetic canvas bag')
        self.assertContains(preview, reverse('cart_app:cart'))
        remove = reverse('cart_app:delete_mini_cart', args=[self.product.pk])
        self.assertEqual(protected.get(remove).status_code, 405)
        self.assertEqual(protected.post(remove).status_code, 403)
        removed = protected.post(remove, HTTP_X_CSRFTOKEN=token)
        self.assertEqual(removed.status_code, 200)
        self.assertTrue(removed.json()['delete_product'])

    def test_spanish_catalog_and_language_attribute(self):
        self.client.post(reverse('cart_app:add_cart_store', args=[self.product.pk]),
                         HTTP_ACCEPT_LANGUAGE='es')
        response = self.client.get(reverse('product_app:store'),
                                   HTTP_ACCEPT_LANGUAGE='es')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<html lang="es">')
        self.assertContains(response, 'Explora la tienda')
        self.assertContains(response, 'Ver producto')
        self.assertContains(response, 'Categorías')
        self.assertContains(response, 'Carrito actualizado.')
