# KatyShop303

KatyShop303 es una tienda de comercio electrónico existente para una clienta real. Permite publicar productos, recibir pedidos y administrar compras, inventario y puntos. **F-04** validó localmente Python 3.14.9, Django 6.1.2 y PostgreSQL 18.6 en un clúster exclusivo con datos sintéticos. Conserva las correcciones F-02 de recuperación de contraseñas y autorización de pedidos. El despliegue y los datos reales siguen pendientes de validación.

## Funcionalidad comprobada en el código

- Cuenta de usuario propia, verificación por correo, perfil, direcciones y recuperación de contraseña.
- Catálogo, categorías, búsqueda por trigramas de PostgreSQL, imágenes y descripción HTML.
- Carrito en base de datos para usuarios y cookie para visitantes; descuentos por puntos.
- Checkout con creación de pedidos y conexiones con Stripe Checkout y PayPal; seguimiento de envío y correo.
- Panel administrativo Django, textos en inglés y catálogo de traducciones al español.

La existencia de código no acredita el funcionamiento de los proveedores ni del despliegue. Las integraciones de pago requieren verificación autorizada antes de producción.

## Arquitectura y tecnología heredada

`manage.py` y `katyshop303/` contienen la entrada, rutas y settings. `applications/` agrupa `user`, `home`, `product`, `cart`, `points` y `order`; `templates/` contiene la presentación Django; `static/` contiene Bootstrap, CSS y JavaScript; `locale/` contiene traducciones; `media/` contiene archivos de producto. `requirements.txt` fija las dependencias directas verificadas en F-03: Django, django-prose-editor con nh3, django-model-utils, django-recaptcha, Pillow, psycopg 3, Requests y Stripe. Las dependencias transitivas las resuelve pip. Producción usa PostgreSQL; no se verificó qué versiones ejecuta realmente el VPS.

## Desarrollo y pruebas aisladas

El entorno autorizado está fuera del repositorio, en `../../entornos/katyshop303` respecto a esta carpeta. Debe contener Python 3.14.9; el antiguo `.venv` local se retiró. `manage.py` exige seleccionar `katyshop303.settings.test` o `katyshop303.settings.dev` de forma explícita. `test` utiliza SQLite en memoria, secretos sintéticos y correo en memoria mediante `MAILERS`; `dev` utiliza `.local/dev.sqlite3` y el mismo correo aislado. Ninguno lee `secret.json` ni contiene claves de pago.

Desde Git Bash, en la raíz del repositorio:

```bash
export KATYSHOP303_PYTHON="../../entornos/katyshop303/Scripts/python.exe"
"$KATYSHOP303_PYTHON" --version
"$KATYSHOP303_PYTHON" -m pip install -r requirements.txt
"$KATYSHOP303_PYTHON" -m pip check
export DJANGO_SETTINGS_MODULE=katyshop303.settings.test
"$KATYSHOP303_PYTHON" -B manage.py check --settings=katyshop303.settings.test
"$KATYSHOP303_PYTHON" -B manage.py test applications.user.tests applications.order.tests applications.home.tests applications.product.tests --settings=katyshop303.settings.test -v 1
"$KATYSHOP303_PYTHON" -B -m unittest discover -s tests_isolation -v
```

Si el entorno se ubica en otra carpeta, ajustar `KATYSHOP303_PYTHON` a su intérprete. Crear `.local/` antes de usar settings `dev`. Esas pruebas históricas usan una base SQLite temporal y no certifican PostgreSQL. Las de servicios externos emplean mocks y bloquean conexiones de red. No ejecutar formularios con reCAPTCHA, pagos o correo real fuera de pruebas aisladas.

### PostgreSQL 18.6 local de F-04

El clúster exclusivo está en `C:/Users/Ronny/Desktop/entornos/katyshop303_pg18_data`, escucha solo en `127.0.0.1:55432` y no es un servicio Windows. La base desechable de migraciones es `katyshop303_f04`; Django crea y elimina `test_katyshop303_f04` para la suite. Las credenciales están fuera del repositorio, en el directorio hermano `katyshop303_pg18_auth`, con acceso restringido al usuario local. No reutilizar el servicio `postgresql-x64-18`, otras bases ni sus directorios de datos. Si la base de pruebas ya existe, el ejecutor falla antes de sobrescribirla.

Desde Git Bash, en la raíz del repositorio, con el clúster de F-04 ya inicializado:

```bash
export KATYSHOP303_PYTHON="../../entornos/katyshop303/Scripts/python.exe"
export KATYSHOP303_PG_BIN="/c/Program Files/PostgreSQL/18/bin"
export KATYSHOP303_PG_DATA_DIR="C:/Users/Ronny/Desktop/entornos/katyshop303_pg18_data"
export KATYSHOP303_PG_PASSWORD_FILE="C:/Users/Ronny/Desktop/entornos/katyshop303_pg18_auth/password.txt"
export KATYSHOP303_PG_HOST=127.0.0.1
export KATYSHOP303_PG_PORT=55432
export KATYSHOP303_PG_DATABASE=katyshop303_f04
export KATYSHOP303_PG_TEST_DATABASE=test_katyshop303_f04
export KATYSHOP303_PG_USER=katyshop303_owner
export DJANGO_SETTINGS_MODULE=katyshop303.settings.postgres_test

"$KATYSHOP303_PG_BIN/pg_ctl.exe" -D "$KATYSHOP303_PG_DATA_DIR" -l "C:/Users/Ronny/Desktop/entornos/katyshop303_pg18_auth/server.log" -w start
"$KATYSHOP303_PYTHON" -B manage.py check
"$KATYSHOP303_PYTHON" -B manage.py makemigrations --check --dry-run
"$KATYSHOP303_PYTHON" -B manage.py test applications.user.tests applications.order.tests applications.home.tests applications.product.tests tests_postgres.test_integration tests_postgres.test_f05a tests_postgres.test_f05b tests_postgres.test_f05c tests_postgres.test_f05d tests_postgres.test_f06 -v 1
"$KATYSHOP303_PYTHON" -B -m unittest tests_postgres.runner_safety_checks -v
"$KATYSHOP303_PYTHON" -B -m unittest discover -s tests_isolation -v
"$KATYSHOP303_PG_BIN/pg_ctl.exe" -D "$KATYSHOP303_PG_DATA_DIR" -m fast -w stop
```

Si el clúster ya está activo, omitir `start`; si se necesitan varias sesiones de prueba, detenerlo solo al terminar. `postgres_test` exige todos los valores anteriores, comprueba versión, host, puerto y directorio de datos antes de abrir operaciones Django y usa secretos sintéticos y correo en memoria. El ejecutor rechaza `--keepdb`, pruebas paralelas y cualquier base temporal preexistente. Crea `test_katyshop303_f04`, habilita `pg_trgm` **antes** de aplicar migraciones y comprueba identificador y marca de propiedad antes de eliminarla; si no puede acreditar su identidad, falla sin borrarla. Las comprobaciones de recuperación se ejecutan por separado, fuera de `manage.py test`. `pg_trgm` se habilitó exclusivamente en `katyshop303_f04` y en las bases temporales creadas por cada ejecución. En un despliegue futuro, verificar su disponibilidad y habilitarla únicamente en la base de KatyShop303 mediante un procedimiento autorizado antes de usar la búsqueda.

## Integraciones y límites

F-05C fija una identidad de operación por formulario: repetir el mismo envío reutiliza el pedido; tras cambiar el carrito o completar una compra, una nueva visita al checkout genera otra identidad. Cada reintento externo queda en `PaymentAttempt`; los enlaces Stripe con caducidad conocida no se reutilizan vencidos, y PayPal consulta el estado del pedido externo antes de ofrecer de nuevo su enlace. El comprador puede iniciar expresamente otro intento, conservando los anteriores. Los cobros adicionales quedan en `Review` para conciliación, sin repetir inventario ni puntos. Admin muestra intentos, eventos, motivos y notas de revisión; el reenvío de un aviso interrumpido exige registrar antes la comprobación de que no llegó.

F-05D coteja método, dirección, artículos, precios, cantidades, puntos y totales antes de reutilizar una `checkout_key`. Los nuevos intentos PayPal guardan un `invoice_id` determinista por pedido e intento; las órdenes PayPal anteriores conservan su identificador original. Si un intento ya pagado recibe otra captura, el evento de revisión conserva el nuevo ID, importe, moneda y motivo sin alterar la captura original ni aplicar de nuevo inventario o puntos.

PayPal selecciona explícitamente `sandbox` o `live` mediante `KATYSHOP303_PAYPAL_ENVIRONMENT` en settings productivos; usa solo los hosts oficiales correspondientes y requiere `KATYSHOP303_PAYPAL_SANDBOX_MERCHANT_ID` o `KATYSHOP303_PAYPAL_LIVE_MERCHANT_ID` y los secretos separados `PAYPAL_SANDBOX_CLIENT_ID`/`PAYPAL_SANDBOX_CLIENT_SECRET` o `PAYPAL_LIVE_CLIENT_ID`/`PAYPAL_LIVE_CLIENT_SECRET`. Stripe usa `KATYSHOP303_STRIPE_ENVIRONMENT` (`test` o `live`) y secretos separados `STRIPE_TEST_PRIVATE_KEY`/`STRIPE_TEST_ENDPOINT_SECRET` o `STRIPE_LIVE_PRIVATE_KEY`/`STRIPE_LIVE_ENDPOINT_SECRET`; el prefijo de la clave privada debe corresponder al entorno. `postgres_test`, `dev` y `test` usan secretos sintéticos que no habilitan llamadas. `postgres_sandbox` es un módulo separado para una futura prueba autorizada con credenciales sandbox externas. La configuración y las integraciones reales deben verificarse antes del despliegue.

### F-06: preparación de Stripe Test Mode y PayPal Sandbox

La suite `tests_postgres.test_f06` usa PostgreSQL 18.6 local y ningún proveedor externo. Comprueba la firma Stripe con el SDK instalado (16.0.0), incluida una firma inválida y un evento `livemode=true`; respuestas PayPal y errores HTTP se interceptan con mocks. Un fallo detectado al recibir un objeto `stripe.Event` firmado se corrigió en la vista. Se probaron resultados tardíos no pagados, idempotencia y búsqueda de eventos `review` en Admin. **No se ha ejecutado ninguna prueba real de Stripe Test Mode ni PayPal Sandbox.**

Para la prueba real se necesita autorización expresa del propietario, una cuenta Stripe de pruebas y su clave `sk_test_`, un secreto `whsec_` del listener de pruebas, una cuenta PayPal Business sandbox con client ID, client secret y merchant ID, y una cuenta PayPal Personal sandbox distinta para comprar. El identificador de PayPal no distingue por sí solo sandbox de producción: el propietario debe comprobar que proviene del panel Sandbox. Las credenciales se cargan solo en el entorno del proceso, fuera de Git, ZIP y documentación. No activar variables `KATYSHOP303_*_LIVE_*`.

F-06 creó exclusivamente en el clúster local verificado la base **nueva** `katyshop303_f06_sandbox`, propiedad de `katyshop303_owner`, con comentario `katyshop303-f06-sandbox-only` y extensión `pg_trgm`; aplicó todas las migraciones y confirmó cero usuarios, productos, pedidos, intentos y eventos. El módulo `postgres_sandbox` exige ese nombre, marcador, versión 18.6, ruta de datos, rol, puerto y host local; falla si falta alguno. Estos comandos Git Bash solo comprueban configuración local; no contactan proveedores:

```bash
export KATYSHOP303_PYTHON="../../entornos/katyshop303/Scripts/python.exe"
export DJANGO_SETTINGS_MODULE=katyshop303.settings.postgres_sandbox
export KATYSHOP303_ALLOW_SANDBOX_COMMANDS=1
export KATYSHOP303_PG_HOST=127.0.0.1
export KATYSHOP303_PG_PORT=55432
export KATYSHOP303_PG_DATABASE=katyshop303_f06_sandbox
export KATYSHOP303_PG_USER=katyshop303_owner
export KATYSHOP303_PG_DATA_DIR="C:/Users/Ronny/Desktop/entornos/katyshop303_pg18_data"
export KATYSHOP303_PG_PASSWORD_FILE="C:/Users/Ronny/Desktop/entornos/katyshop303_pg18_auth/password.txt"
"$KATYSHOP303_PYTHON" -B manage.py check
"$KATYSHOP303_PYTHON" -B manage.py migrate --plan
```

Tras autorizar específicamente las llamadas de prueba y configurar las cinco variables externas `KATYSHOP303_STRIPE_TEST_PRIVATE_KEY`, `KATYSHOP303_STRIPE_TEST_ENDPOINT_SECRET`, `KATYSHOP303_PAYPAL_SANDBOX_CLIENT_ID`, `KATYSHOP303_PAYPAL_SANDBOX_CLIENT_SECRET` y `KATYSHOP303_PAYPAL_SANDBOX_MERCHANT_ID`, se habilita `KATYSHOP303_SANDBOX_PROVIDER_CALLS=1` solo en la sesión local de ensayo. Para retornos PayPal, se requiere un túnel HTTPS de confianza hacia `127.0.0.1:8000` y `KATYSHOP303_SANDBOX_PUBLIC_HOST` con su hostname exacto; el proceso Django debe permanecer enlazado a localhost. Antes de usarlo hay que confirmar que el túnel envía `X-Forwarded-Proto: https` y que el navegador, CSRF y los retornos funcionan. Stripe CLI, si está disponible y autorizada, puede reenviar eventos al endpoint local `/webhook-stripe/`; el `whsec_` debe corresponder a ese listener. No registrar claves ni tokens en logs.

Solo después de esa autorización, con la sesión Git Bash anterior y la base migrada, se puede iniciar el servidor local con `export KATYSHOP303_SANDBOX_PROVIDER_CALLS=1` y `"$KATYSHOP303_PYTHON" -B manage.py runserver 127.0.0.1:8000`. En otra sesión autorizada, la [CLI oficial de Stripe](https://github.com/stripe/stripe-cli/wiki/Listen-command) puede ejecutar `stripe listen --forward-to localhost:8000/webhook-stripe/`. La CLI no estaba instalada en `PATH` durante F-06; no se instaló. Su secreto de firma se configura en la variable del proceso Django, sin imprimirlo. Las instrucciones de retorno HTTPS de PayPal deben verificarse con un túnel confiable antes de crear una orden remota.

La matriz pendiente en sandbox incluye creación/cancelación/caducidad de Checkout Session, pago y webhook firmado, duplicados y eventos fuera de orden, fallo de red y respuesta perdida; para PayPal incluye creación, aprobación con comprador ficticio, captura, consulta, repetición, `ORDER_ALREADY_CAPTURED`, importes/monedas/merchant discrepantes y varios intentos. Tras cada escenario hay que cotejar `Order`, `PaymentAttempt`, `PaymentEvent`, `PaymentNotification`, `PaymentOperation`, inventario, puntos e IDs en la base exclusiva. La transición a producción requiere cerrar esas pruebas, verificar IIS/WSGI/ASGI y acordar conciliación y compensación de cobros `Review`.

### F-06B: datos ficticios y acceso local

`seed_f06b_sandbox.py` carga una sola vez, y solo en la base F-06 vacía y verificada, un administrador, dos compradores activos, dos productos limitados, direcciones y puntos ficticios. Requiere tres contraseñas distintas de al menos 16 caracteres en `KATYSHOP303_F06B_ADMIN_PASSWORD`, `KATYSHOP303_F06B_BUYER1_PASSWORD` y `KATYSHOP303_F06B_BUYER2_PASSWORD`; no imprimirlas ni guardarlas en Git o el ZIP. Rechaza la ejecución si hay datos previos, un host público o llamadas a proveedores habilitadas.

Para comprobar el login local con las claves reCAPTCHA sintéticas, se puede establecer `KATYSHOP303_SANDBOX_LOCAL_CAPTCHA=1` al ejecutar `runserver 127.0.0.1:8000` bajo `postgres_sandbox`, sin `KATYSHOP303_SANDBOX_PUBLIC_HOST` ni `KATYSHOP303_SANDBOX_PROVIDER_CALLS`. Solo el formulario de login servido desde el host y la dirección locales utiliza un campo sintético. Nunca usar ese modo con un túnel público. Producción conserva reCAPTCHA; la configuración sandbox rechaza combinar esta opción con un host público.

En F-06B se verificaron login, catálogo, carrito y vista de checkout por HTTP local. No se iniciaron pagos. El webhook Stripe ahora exige un valor booleano explícito de `livemode` acorde al entorno; una prueba de firma válida sin ese campo se rechaza. Las credenciales y cuentas externas de prueba, el retorno HTTPS de PayPal y la autorización expresa del propietario siguen pendientes antes de contactar Stripe Test Mode o PayPal Sandbox.

### F-06C: compatibilidad y arquitectura

La tienda conserva un monolito Django MVT con seis aplicaciones (`user`, `home`, `product`, `cart`, `points`, `order`); checkout e integridad de pagos usan servicios ORM separados de las vistas. En producción, **solo al seleccionar expresamente `live` para cada proveedor**, `secret_source` resuelve `PAYPAL_LIVE_CLIENT_ID`/`PAYPAL_LIVE_CLIENT_SECRET` desde `PAYPAL_CLIENT_ID`/`PAYPAL_CLIENT_SECRET`, y `STRIPE_LIVE_PRIVATE_KEY`/`STRIPE_LIVE_ENDPOINT_SECRET` desde `STRIPE_PRIVATE_KEY`/`STRIPE_ENDPOINT_SECRET`. Si ambos nombres existen con valores distintos, la configuración falla. Los valores originales, SMTP, reCAPTCHA y `STRIPE_PUBLIC_KEY` se conservan. Esta última clave no tiene consumidor activo en el Checkout alojado actual, pero puede ser necesaria para código o despliegue externo aún no verificado. Ninguna correspondencia heredada se aplica en sandbox, `dev` o `test`; no se selecciona `live` automáticamente. El merchant ID sigue siendo una configuración explícita y separada por entorno.

Las dos claves PayPal Sandbox añadidas por el propietario al JSON privado **no se cargan automáticamente** en `postgres_sandbox`, que sigue sin abrir ese archivo. En una sesión interactiva de Git Bash, tras identificar en el [Dashboard de PayPal](https://developer.paypal.com/api/get-started/) la aplicación Sandbox asociada a la cuenta Business ficticia y consultar de forma privada los valores, introducirlos sin ponerlos en el historial:

```bash
set +x
read -r -s -p 'PayPal Sandbox client ID: ' KATYSHOP303_PAYPAL_SANDBOX_CLIENT_ID; echo
read -r -s -p 'PayPal Sandbox client secret: ' KATYSHOP303_PAYPAL_SANDBOX_CLIENT_SECRET; echo
read -r -s -p 'PayPal Sandbox Business merchant ID: ' KATYSHOP303_PAYPAL_SANDBOX_MERCHANT_ID; echo
export KATYSHOP303_PAYPAL_SANDBOX_CLIENT_ID KATYSHOP303_PAYPAL_SANDBOX_CLIENT_SECRET KATYSHOP303_PAYPAL_SANDBOX_MERCHANT_ID
```

Si falta el merchant ID, en el Developer Dashboard abrir **Testing Tools > Sandbox Accounts**, elegir la cuenta **Business** asociada a la aplicación y abrir **View/Edit Account**. Iniciar sesión con esa cuenta en `sandbox.paypal.com`; en **Account Settings > Business information** buscar **PayPal Merchant ID**. Confirmar que no pertenece a la cuenta Personal ni al modo Live. Las [cuentas Sandbox](https://developer.paypal.com/sandbox-testing/accounts) y la [ubicación del merchant ID](https://developer.paypal.com/platforms/checkout/save-payment-methods/onboarding/platform/) están documentadas por PayPal. La presencia de las variables solo valida preparación local; comprobar su procedencia y hacer peticiones externas requiere la autorización expresa indicada arriba. Al acabar, ejecutar `unset KATYSHOP303_PAYPAL_SANDBOX_CLIENT_ID KATYSHOP303_PAYPAL_SANDBOX_CLIENT_SECRET KATYSHOP303_PAYPAL_SANDBOX_MERCHANT_ID`.

El PayPal de retorno necesita un único hostname HTTPS estable, la misma sesión del comprador y CSRF válido para la captura POST; el parámetro `token` por sí solo no confirma un pago. Con `KATYSHOP303_SANDBOX_PUBLIC_HOST`, las cookies de sesión y CSRF se marcan `Secure`. Desactivar `KATYSHOP303_SANDBOX_LOCAL_CAPTCHA` antes de habilitar un host público y proteger adicionalmente el acceso al túnel. `wsgi.py` y `asgi.py` aún usan `katyshop303.settings` como valor predeterminado; verificar la configuración efectiva de IIS/Windows Server antes del despliegue. No se cambiaron esos puntos de entrada sin conocer la instalación real.

La búsqueda de productos ya no materializa todos los resultados para decidir si existen: usa `EXISTS` con `LIMIT 1` y deja la paginación sobre un QuerySet sin evaluar. Medido en PostgreSQL sandbox: una consulta de comprobación antes y después, pero antes quedaba el resultado completo en memoria y después no. El contexto del carrito autenticado hizo cuatro consultas de lectura y ya carga sus productos con `select_related`; no se introdujo caché. La actualización de precios en el admin recorre carritos y merece revisión de rendimiento e integridad sobre un volumen representativo. La estructura de índices y otros refactors generales quedan para una tarea con evidencia adicional.

Stripe sigue creando Checkout Sessions alojadas con importe, descuento, `order_id`, `attempt_id`, firma de webhook e idempotencia. Respecto al código original, ahora usa `customer_email` en vez de buscar o reutilizar el `id_customer_stripe` persistido; la continuidad de clientes Stripe debe decidirse y probarse en Test Mode antes de afirmar equivalencia. No se cambió ese contrato sin evidencia de proveedor.

Stripe, PayPal, Google reCAPTCHA y SMTP requieren servicios externos y configuración separada; sus flujos reales no se probaron. El editor activo es `django-prose-editor`. Una compatibilidad local permite aplicar la migración histórica de CKEditor 4 sin instalar ese paquete; `product.0003` solo actualiza el estado de migraciones y no transforma el HTML almacenado. Editar una descripción sí aplica la nueva sanitización y puede cambiar atributos HTML legados no admitidos: revisar una copia autorizada antes de desplegar. F-04 verificó trigramas y concurrencia en PostgreSQL 18.6 local; eso no valida producción ni datos reales. La carpeta `media/` debe preservarse por separado de la base. No usar datos ni credenciales reales en desarrollo.

El diagnóstico de modernización se conserva como documento local privado y se incluye únicamente en el ZIP de auditoría.
