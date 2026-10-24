"""F-09 product presentation and query scaling on disposable PostgreSQL."""
import json

from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from applications.cart.models import Cart, CartItem
from applications.points.models import PointsSetting
from applications.product.models import Category, Product, ProductImage
from applications.user.models import User


class ProductPageTests(TestCase):
    def setUp(self):
        PointsSetting.objects.create(earning_points_rate=2, redemption_rate=35)
        self.category = Category.objects.create(name='Synthetic goods')
        self.product = self.make_product('Sample item')
        self.product.category.add(self.category)
        self.url = reverse('product_app:product', args=[self.product.slug])

    def make_product(self, name, **changes):
        values = {'name': name, 'description': '<p>Fictional description</p>',
                  'price': '15.00', 'stock': True, 'amount_stock': 3, 'active': True}
        values.update(changes)
        return Product.objects.create(**values)

    def images(self, product, count):
        for number in range(count):
            ProductImage.objects.create(product=product, image=f'product_images/fake-{product.pk}-{number}.png')

    def test_active_inactive_and_missing(self):
        self.assertContains(self.client.get(self.url), 'Sample item')
        self.product.active = False
        self.product.save(update_fields=['active'])
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.get(reverse('product_app:product', args=['missing'])).status_code, 404)

    def test_stock_limits_and_points(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'max="3"')
        self.assertContains(response, '<strong>30</strong>')
        self.product.amount_stock = None
        self.product.save(update_fields=['amount_stock'])
        self.assertContains(self.client.get(self.url), 'max="10"')
        self.product.amount_stock = 0
        self.product.save(update_fields=['amount_stock'])
        zero_stock_form = self.client.get(self.url).content.decode().split('id="ks-product-form"', 1)[1].split('</form>', 1)[0]
        self.assertNotIn('type="submit"', zero_stock_form)
        self.product.stock = False
        self.product.save(update_fields=['stock'])
        form = self.client.get(self.url).content.decode().split('id="ks-product-form"', 1)[1].split('</form>', 1)[0]
        self.assertNotIn('type="submit"', form)

    def test_no_one_and_multiple_images(self):
        self.assertContains(self.client.get(self.url), 'empty-product.svg')
        self.images(self.product, 1)
        single = self.client.get(self.url)
        self.assertContains(single, 'fake-')
        self.assertNotIn('class="ks-product-thumb', single.content.decode())
        self.images(self.product, 2)
        multiple = self.client.get(self.url)
        self.assertEqual(multiple.content.decode().count('<button class="ks-product-thumb'), 3)
        self.assertContains(multiple, 'aria-pressed="true"')

    def test_historic_html_is_sanitized_on_read(self):
        # update() bypasses the field's write-time sanitizer to model historical rows.
        Product.objects.filter(pk=self.product.pk).update(description=(
            '<h2>Details</h2><p><strong>Safe</strong> <a href="https://example.invalid">link</a></p>'
            '<script>alert(1)</script><img src="/media/fake.png" onerror="alert(2)">'
            '<a href="javascript:alert(3)">bad</a><iframe src="https://example.invalid"></iframe>'))
        html = self.client.get(self.url).content.decode().split('<div class="ks-product-richtext">', 1)[1].split('</div>', 1)[0]
        self.assertIn('<h2>Details</h2>', html)
        self.assertIn('<strong>Safe</strong>', html)
        self.assertIn('<img src="/media/fake.png">', html)
        self.assertNotIn('<script', html)
        self.assertNotIn('alert(1)', html)
        self.assertNotIn('onerror', html)
        self.assertNotIn('javascript:', html)
        self.assertNotIn('<iframe', html)

    def test_cart_quantity_validation_and_csrf_for_guest(self):
        client = Client(enforce_csrf_checks=True)
        add = reverse('cart_app:add_cart_product', args=[self.product.pk])
        self.assertEqual(client.get(add).status_code, 405)
        self.assertEqual(client.post(add, {'quantity-product': '1'}).status_code, 403)
        client.get(self.url)
        csrf = client.cookies['csrftoken'].value
        for quantity in ('0', '-1', '4'):
            response = client.post(add, {'quantity-product': quantity, 'next': self.url}, HTTP_X_CSRFTOKEN=csrf)
            self.assertEqual(response.status_code, 302)
            self.assertNotIn('cart', response.cookies)
        response = client.post(add, {'quantity-product': '2', 'next': self.url}, HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(json.loads(response.cookies['cart'].value)['cart_items'][str(self.product.pk)]['amount'], 2)
        self.assertContains(client.get(self.url), 'Cart updated.')

    def test_authenticated_cart_post(self):
        buyer = User.objects.create_user('Test', 'Buyer', 'f09@example.invalid', 'Password123', validation_code='ABC123')
        buyer.is_active = True
        buyer.save(update_fields=['is_active'])
        self.client.force_login(buyer)
        response = self.client.post(reverse('cart_app:add_cart_product', args=[self.product.pk]),
                                    {'quantity-product': '2', 'next': self.url})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(CartItem.objects.get(id_cart__id_user=buyer).amount, 2)
        self.assertContains(self.client.get(self.url), 'Cart updated.')

    def test_spanish_page(self):
        response = self.client.get(self.url, HTTP_ACCEPT_LANGUAGE='es')
        self.assertContains(response, '<html lang="es">')
        self.assertContains(response, 'Agregar al carrito')
        self.assertContains(response, 'Cantidad')


class ImageQueryScalingTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name='Query fixtures')

    def make_products(self, count):
        for index in range(count):
            product = Product.objects.create(name=f'Sample {index}', description='<p>Test</p>',
                                             price='5.00', stock=True, amount_stock=5, active=True)
            product.category.add(self.category)
            for number in range(2):
                ProductImage.objects.create(product=product, image=f'product_images/fake-{index}-{number}.png')

    def image_queries(self, url, client=None):
        with CaptureQueriesContext(connection) as captured:
            response = (client or self.client).get(url)
        self.assertEqual(response.status_code, 200)
        return (sum('product_productimage' in query['sql'].lower() for query in captured),
                len(captured))

    def test_home_store_and_category_query_count_stays_flat(self):
        urls = [reverse('home_app:home'), reverse('product_app:store'),
                reverse('product_app:store') + '?kword=Sample',
                reverse('product_app:category', args=[self.category.slug])]
        self.make_products(1)
        small = [self.image_queries(url) for url in urls]
        self.make_products(11)
        large = [self.image_queries(url) for url in urls]
        self.assertEqual([image_count for image_count, _ in small], [1, 1, 1, 1])
        self.assertEqual(large, small)

    def test_guest_and_authenticated_minicart_queries_stay_flat(self):
        self.make_products(12)
        products = list(Product.objects.order_by('pk'))
        guest = Client()
        guest.cookies['cart'] = json.dumps({'cart_items': {str(products[0].pk): {'amount': 1}}})
        one_guest = self.image_queries(reverse('home_app:home'), guest)
        guest.cookies['cart'] = json.dumps({'cart_items': {str(p.pk): {'amount': 1} for p in products}})
        self.assertEqual(one_guest[0], 2)
        self.assertEqual(self.image_queries(reverse('home_app:home'), guest), one_guest)
        buyer = User.objects.create_user('Test', 'Buyer', 'f09-cart@example.invalid', 'Password123', validation_code='ABC123')
        buyer.is_active = True
        buyer.save(update_fields=['is_active'])
        cart = Cart.objects.create(id_user=buyer)
        CartItem.objects.create(id_cart=cart, product=products[0], amount=1,
                                subtotal=products[0].price)
        authenticated = Client()
        authenticated.force_login(buyer)
        one_authenticated = self.image_queries(reverse('home_app:home'), authenticated)
        CartItem.objects.bulk_create([
            CartItem(id_cart=cart, product=product, amount=1, subtotal=product.price)
            for product in products[1:]
        ])
        self.assertEqual(one_authenticated[0], 2)
        self.assertEqual(self.image_queries(reverse('home_app:home'), authenticated), one_authenticated)
