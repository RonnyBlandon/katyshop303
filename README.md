# KatyShop303

Tienda en línea desarrollada con Django y PostgreSQL, modernizada para ofrecer una experiencia de compra sencilla, segura y adaptable a dispositivos móviles.

## Funcionalidades

- Catálogo de productos, categorías, búsqueda e inventario.
- Registro de usuarios, activación de cuentas y recuperación de contraseña.
- Carrito de compras, descuentos y programa de puntos canjeables.
- Pagos con PayPal, validación de webhooks y reembolsos totales y parciales.
- Historial y seguimiento de pedidos, comprobantes de compra y avisos por correo.
- Panel de administración para gestionar productos, clientes, pedidos e inventario.
- Interfaz responsive en español e inglés.

## Tecnologías

- **Backend:** Python 3.15, Django 6.1.4, PostgreSQL 18.
- **Frontend:** HTML, CSS, JavaScript y Bootstrap 5.3.
- **Integraciones:** PayPal Orders v2, Google reCAPTCHA v3 y SMTP.

## Ejecutar localmente

Con un entorno virtual activo, PostgreSQL configurado en la base `katyshop303_local` y el archivo privado `secret.json` preparado:

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Abrir [http://127.0.0.1:8000](http://127.0.0.1:8000). En desarrollo los pagos utilizan PayPal Sandbox, sin dinero real. Los datos de conexión, correo, reCAPTCHA y PayPal se configuran en `secret.json`, que no se publica en Git.

## Pruebas

```bash
python manage.py test
node --test tests/payment-wait.test.cjs
```

Las pruebas con PostgreSQL utilizan una sola base temporal y nunca modifican las bases comerciales. La modernización y las integraciones Sandbox se han validado localmente. El despliegue en producción requiere configurar el servidor, HTTPS y el webhook de PayPal.

**Desarrollado por Ronny Blandon.**
