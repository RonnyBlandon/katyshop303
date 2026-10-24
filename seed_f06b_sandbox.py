"""Seed only the empty, identity-checked F-06 sandbox with fictional data."""

import os

if os.environ.get('DJANGO_SETTINGS_MODULE') != 'katyshop303.settings.postgres_sandbox':
    raise SystemExit('Select the F-06 PostgreSQL sandbox explicitly.')
if os.environ.get('KATYSHOP303_SANDBOX_PUBLIC_HOST'):
    raise SystemExit('Seeding requires a local-only sandbox.')
if os.environ.get('KATYSHOP303_SANDBOX_PROVIDER_CALLS') == '1':
    raise SystemExit('Disable external provider calls before seeding.')

password_names = ('KATYSHOP303_F06B_ADMIN_PASSWORD',
                  'KATYSHOP303_F06B_BUYER1_PASSWORD',
                  'KATYSHOP303_F06B_BUYER2_PASSWORD')
passwords = [os.environ.get(name, '') for name in password_names]
if any(len(value) < 16 for value in passwords) or len(set(passwords)) != 3:
    raise SystemExit('Supply three distinct local passwords of at least 16 characters.')

import django
django.setup()

from django.db import transaction
from django.conf import settings
from applications.cart.models import Cart
from applications.order.models import Order, PaymentAttempt, PaymentEvent
from applications.points.models import PointsSetting, UserPoint
from applications.product.models import Category, Product
from applications.user.models import Address, Country, State, User

if settings.SETTINGS_MODULE != 'katyshop303.settings.postgres_sandbox':
    raise SystemExit('Only the F-06 PostgreSQL sandbox may be seeded.')

with transaction.atomic():
    tables = (User, Country, State, Address, Category, Product, PointsSetting,
              UserPoint, Cart, Order, PaymentAttempt, PaymentEvent)
    if any(model.objects.exists() for model in tables):
        raise SystemExit('Sandbox already contains data; no rows were changed.')

    admin = User.objects.create_superuser(
        'Sandbox', 'Operator', 'f06b-admin@example.invalid', passwords[0],
        validation_code='F06B00')
    buyers = []
    for number in (1, 2):
        buyer = User.objects.create_user(
            f'Sandbox{number}', 'Buyer', f'f06b-buyer{number}@example.invalid',
            passwords[number], validation_code=f'F06B0{number}')
        buyer.is_active = True
        buyer.save(update_fields=['is_active'])
        buyers.append(buyer)

    country = Country.objects.create(name='Puerto Rico')
    for number, buyer in enumerate(buyers, 1):
        Address.objects.create(country=country, city='San Juan',
                               address_1=f'{number} Calle Ficticia',
                               postal_code='00901', id_user=buyer)
    category = Category.objects.create(name='Sandbox F06B')
    for number, price, stock in ((1, '12.00', 2), (2, '15.00', 3)):
        product = Product.objects.create(
            name=f'Producto F06B {number}', description='<p>Producto ficticio.</p>',
            price=price, stock=True, amount_stock=stock, active=True)
        product.category.add(category)
    PointsSetting.objects.create(earning_points_rate=1, redemption_rate=35)
    for buyer, balance in zip(buyers, (140, 70)):
        UserPoint.objects.create(id_user=buyer, points=balance)

print('F-06B sandbox seeded: 1 admin, 2 buyers, 2 products, 2 addresses, 2 point balances.')
