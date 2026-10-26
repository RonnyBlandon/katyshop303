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

PayPal selecciona explícitamente `sandbox` o `live` mediante la configuración Django; los servicios solo usan el host del entorno elegido. `postgres_sandbox` lee del `secret.json` central únicamente `PAYPAL_SANDBOX_CLIENT_ID`, `PAYPAL_SANDBOX_CLIENT_SECRET` y `PAYPAL_SANDBOX_MERCHANT_ID` para uso de pagos. La configuración productiva conserva `PAYPAL_CLIENT_ID` y `PAYPAL_CLIENT_SECRET` originales; el merchant ID Live debe estar configurado por separado en el cargador antes de iniciar pagos Live. Stripe Checkout alojado conserva sus identificadores y obtiene en producción los valores originales `STRIPE_PRIVATE_KEY` y `STRIPE_ENDPOINT_SECRET` mediante la compatibilidad del cargador. No se habilitan credenciales Stripe Live en el sandbox. `postgres_test`, `dev` y `test` usan secretos sintéticos que no habilitan llamadas. La configuración y las integraciones reales deben verificarse antes del despliegue.

### F-06: preparación de Stripe Test Mode y PayPal Sandbox

La suite `tests_postgres.test_f06` usa PostgreSQL 18.6 local y ningún proveedor externo. Comprueba la firma Stripe con el SDK instalado (16.0.0), incluida una firma inválida y un evento `livemode=true`; respuestas PayPal y errores HTTP se interceptan con mocks. Un fallo detectado al recibir un objeto `stripe.Event` firmado se corrigió en la vista. Se probaron resultados tardíos no pagados, idempotencia y búsqueda de eventos `review` en Admin. Stripe Test Mode sigue sin una prueba real.

Para la prueba real de PayPal se necesita una cuenta Business Sandbox con la aplicación REST y merchant ID correspondientes, y una cuenta Personal Sandbox distinta para comprar. El propietario ya colocó las tres claves PayPal Sandbox en el `secret.json` privado; no se copian a variables de entorno, Git, ZIP ni documentación. Debe comprobarse su procedencia en el panel Sandbox, pues el identificador por sí solo no distingue Sandbox de Live. Tres compras ficticias se completaron en PayPal Sandbox y el retorno local a `http://127.0.0.1:8000` funcionó en el mismo navegador. Stripe Test Mode es una prueba independiente y no se necesita para PayPal.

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

El cargador de `postgres_sandbox` abre el `secret.json` local durante el arranque, conserva para Django valores sintéticos de sesión y correo, y expone al servicio de pagos solo las tres claves PayPal Sandbox permitidas. Falla si falta cualquiera de ellas; no vuelve a PayPal Live ni carga las claves Stripe productivas. `KATYSHOP303_SANDBOX_PROVIDER_CALLS=1` habilita llamadas externas solo durante un ensayo autorizado: es un interruptor, no una credencial. El retorno a `http://127.0.0.1:8000` funcionó en el mismo navegador durante la prueba Sandbox; no se necesitó un túnel público. Si un retorno futuro exige un host público, usar únicamente un túnel HTTPS de confianza y `KATYSHOP303_SANDBOX_PUBLIC_HOST` con su hostname exacto; Django debe permanecer enlazado a localhost. Ese host exige claves reCAPTCHA válidas para él y nunca admite el modo local sintético. No registrar claves ni tokens en logs.

Solo después de verificar las cuentas ficticias, el retorno y la autorización de llamadas, con la sesión Git Bash anterior y la base migrada se puede iniciar el servidor local con `export KATYSHOP303_SANDBOX_PROVIDER_CALLS=1` y `"$KATYSHOP303_PYTHON" -B manage.py runserver --noreload --insecure 127.0.0.1:8000`. Comprobar que solo ese proceso escucha el puerto 8000; `--insecure` sirve estáticos únicamente en este ensayo local. Desactivar de nuevo las llamadas al proveedor al terminar. Las pruebas Stripe y su listener quedan para su autorización y configuración separadas.

En la prueba real posterior, PayPal Sandbox confirmó una captura ficticia de USD 15.00 para el pedido local #1. PostgreSQL registró el intento `Paid`, el pedido `On hold`, una reducción de una unidad de inventario y un único abono de 15 puntos. El retorno original mostraba un segundo botón manual; ahora presenta una pantalla transitoria que envía un POST interno con CSRF y redirige a un resultado específico del pedido. La suite automatizada simula PayPal y cubre retorno, captura, repetición, CSRF, fallos y revisión. El recorrido externo completo con esta interfaz nueva sigue pendiente de una prueba autorizada; no se creó otra orden ni captura externa durante la corrección.

En la validación siguiente se autorizó una segunda compra ficticia de USD 12.00: una sola orden y una sola captura `COMPLETED` en PayPal Sandbox, pedido local #2 `On hold`, intento `Paid`, una unidad de inventario descontada y 12 puntos acreditados una vez. Un servidor `runserver` antiguo seguía ocupando el puerto 8000 y atendió ese retorno con el código anterior, que redirigió al historial; por ello la captura inicial **no** valida el POST automático de la versión nueva. Tras detener ese proceso e iniciar el código actualizado, repetir por GET el retorno pagado mostró «Compra confirmada» sin botón ni nueva captura. La nueva captura no tiene `PaymentEvent` porque la procesó el servidor antiguo. Antes de otro ensayo externo se debe comprobar el PID que escucha en 8000 y su hora de inicio. Los fallos del retorno actualizado registran etapa y categoría sin texto de excepciones ni respuestas de proveedor.

La matriz pendiente en sandbox incluye creación/cancelación/caducidad de Checkout Session, pago y webhook firmado, duplicados y eventos fuera de orden, fallo de red y respuesta perdida; para PayPal incluye creación, aprobación con comprador ficticio, captura, consulta, repetición, `ORDER_ALREADY_CAPTURED`, importes/monedas/merchant discrepantes y varios intentos. Tras cada escenario hay que cotejar `Order`, `PaymentAttempt`, `PaymentEvent`, `PaymentNotification`, `PaymentOperation`, inventario, puntos e IDs en la base exclusiva. La transición a producción requiere cerrar esas pruebas, verificar IIS/WSGI/ASGI y acordar conciliación y compensación de cobros `Review`.

### F-06B: datos ficticios y acceso local

`seed_f06b_sandbox.py` carga una sola vez, y solo en la base F-06 vacía y verificada, un administrador, dos compradores activos, dos productos limitados, direcciones y puntos ficticios. Requiere tres contraseñas distintas de al menos 16 caracteres en `KATYSHOP303_F06B_ADMIN_PASSWORD`, `KATYSHOP303_F06B_BUYER1_PASSWORD` y `KATYSHOP303_F06B_BUYER2_PASSWORD`; no imprimirlas ni guardarlas en Git o el ZIP. Rechaza la ejecución si hay datos previos, un host público o llamadas a proveedores habilitadas.

Para comprobar el login local con las claves reCAPTCHA sintéticas, se puede establecer `KATYSHOP303_SANDBOX_LOCAL_CAPTCHA=1` al ejecutar `runserver 127.0.0.1:8000` bajo `postgres_sandbox`, sin `KATYSHOP303_SANDBOX_PUBLIC_HOST` ni `KATYSHOP303_SANDBOX_PROVIDER_CALLS`. Solo el formulario de login servido desde el host y la dirección locales utiliza un campo sintético. Nunca usar ese modo con un túnel público. Producción conserva reCAPTCHA; la configuración sandbox rechaza combinar esta opción con un host público.

En F-06B se verificaron login, catálogo, carrito y vista de checkout por HTTP local. El webhook Stripe exige un valor booleano explícito de `livemode` acorde al entorno; una prueba de firma válida sin ese campo se rechaza. Después se autorizó el recorrido PayPal Sandbox, se cambió su fuente de credenciales al JSON privado y se completaron tres compras ficticias con retorno local. El login público y el retorno HTTPS no se han probado. Stripe Test Mode sigue pendiente por separado.

### F-06C: compatibilidad y arquitectura

La tienda conserva un monolito Django MVT con seis aplicaciones (`user`, `home`, `product`, `cart`, `points`, `order`); checkout e integridad de pagos usan servicios ORM separados de las vistas. En producción, las claves originales del JSON permanecen intactas: PayPal Live usa `PAYPAL_CLIENT_ID` y `PAYPAL_CLIENT_SECRET`; Stripe Live conserva `STRIPE_PRIVATE_KEY` y `STRIPE_ENDPOINT_SECRET` mediante la compatibilidad del cargador. El cargador mantiene las correspondencias internas de F-06C únicamente con selección expresa `live` y rechaza valores contradictorios; no modifica el JSON. `STRIPE_PUBLIC_KEY` se conserva, aunque el Checkout alojado actual no la consume. Ninguna correspondencia Live se aplica en sandbox, `dev` o `test`. El merchant ID de cada entorno permanece separado y es obligatorio para iniciar un pago PayPal.

El propietario mantiene `PAYPAL_SANDBOX_CLIENT_ID`, `PAYPAL_SANDBOX_CLIENT_SECRET` y `PAYPAL_SANDBOX_MERCHANT_ID` directamente en el `secret.json` privado. Django los carga desde ahí al seleccionar `katyshop303.settings.postgres_sandbox`; no hay que exportarlos en Git Bash. El archivo debe permanecer fuera de Git y del ZIP. La aplicación no comprueba por sí sola si el merchant ID corresponde a una cuenta Business Sandbox: el propietario debe verificar la asociación de la aplicación REST y la cuenta Business en el [Dashboard de PayPal](https://developer.paypal.com/api/get-started/), y disponer de una cuenta Personal Sandbox distinta. No compartir los valores por chat ni registrarlos en logs.

El retorno PayPal requiere la misma sesión del comprador y CSRF válido para la captura POST; el parámetro `token` por sí solo no confirma un pago. En localhost funcionó con `http://127.0.0.1:8000`, sin túnel. Si se usa un host público, debe tener HTTPS estable: con `KATYSHOP303_SANDBOX_PUBLIC_HOST`, las cookies de sesión y CSRF se marcan `Secure` y reCAPTCHA toma sus claves del JSON privado. Desactivar `KATYSHOP303_SANDBOX_LOCAL_CAPTCHA` antes de habilitar un host público y proteger adicionalmente el acceso al túnel. `wsgi.py` y `asgi.py` aún usan `katyshop303.settings` como valor predeterminado; verificar la configuración efectiva de IIS/Windows Server antes del despliegue. No se cambiaron esos puntos de entrada sin conocer la instalación real.

La búsqueda de productos ya no materializa todos los resultados para decidir si existen: usa `EXISTS` con `LIMIT 1` y deja la paginación sobre un QuerySet sin evaluar. Medido en PostgreSQL sandbox: una consulta de comprobación antes y después, pero antes quedaba el resultado completo en memoria y después no. El contexto del carrito autenticado hizo cuatro consultas de lectura y ya carga sus productos con `select_related`; no se introdujo caché. La actualización de precios en el admin recorre carritos y merece revisión de rendimiento e integridad sobre un volumen representativo. La estructura de índices y otros refactors generales quedan para una tarea con evidencia adicional.

Stripe sigue creando Checkout Sessions alojadas con importe, descuento, `order_id`, `attempt_id`, firma de webhook e idempotencia. Respecto al código original, ahora usa `customer_email` en vez de buscar o reutilizar el `id_customer_stripe` persistido; la continuidad de clientes Stripe debe decidirse y probarse en Test Mode antes de afirmar equivalencia. No se cambió ese contrato sin evidencia de proveedor.

Stripe, Google reCAPTCHA en host público y SMTP requieren servicios externos y configuración separada; sus flujos reales no se probaron. PayPal Sandbox sí se probó con datos ficticios, sin validar PayPal Live. El editor activo es `django-prose-editor`. Una compatibilidad local permite aplicar la migración histórica de CKEditor 4 sin instalar ese paquete; `product.0003` solo actualiza el estado de migraciones y no transforma el HTML almacenado. Editar una descripción sí aplica la nueva sanitización y puede cambiar atributos HTML legados no admitidos: revisar una copia autorizada antes de desplegar. F-04 verificó trigramas y concurrencia en PostgreSQL 18.6 local; eso no valida producción ni datos reales. La carpeta `media/` debe preservarse por separado de la base. No usar datos ni credenciales reales en desarrollo.

La tercera compra ficticia PayPal Sandbox autorizada (pedido local #3, USD 15.00) confirmó el retorno actualizado: GET mostró la pantalla de procesamiento, el navegador envió un POST interno con CSRF y recibió «Compra confirmada», sin botón adicional. PayPal Orders v2 informó orden y captura `COMPLETED`; PostgreSQL registró un único intento `Paid`, un evento `paid`, una disminución de inventario y un movimiento de puntos. Repetir solo el GET de retorno no volvió a capturar ni cambió esos registros. El servidor se inició con `--noreload`, se verificó un único proceso en el puerto 8000 y los estáticos respondieron HTTP 200.

El diagnóstico de modernización se conserva como documento local privado y se incluye únicamente en el ZIP de auditoría.

### F-07: presentación del retorno PayPal

Las pantallas de procesamiento, compra confirmada, pago pendiente y pedido en revisión comparten `templates/order/paypal-layout.html`, el resumen del pedido y `static/css/paypal-flow.css`. La interfaz usa los colores del logotipo, un indicador de actividad que respeta `prefers-reduced-motion`, mensajes en español e inglés y enlaces al pedido. «Seguir comprando» aparece solo tras una confirmación. La pantalla de procesamiento conserva el POST automático con CSRF y ofrece un enlace informativo al pedido si no avanza; no contiene un botón manual de captura. La lógica financiera y las rutas no cambiaron.

Se inspeccionaron en navegador los cuatro estados con datos sintéticos, en 360–390, 768 y 1366–1440 px; la hoja CSS respondió HTTP 200. El envío automático se probó en una base PostgreSQL temporal con proveedor simulado, sin contactar servicios de pago. La revisión visual de procesamiento utilizó una vista previa local de la misma plantilla con el envío desactivado solo para mantenerla visible durante la inspección.

### F-08: inicio y catálogo

La cabecera, el buscador, el minicarrito, el pie y el aviso de cookies comparten los colores y componentes de `static/css/site.css`. Inicio muestra categorías y productos activos reales; si no hay productos, informa el estado vacío. Tienda y categorías usan la misma tarjeta: imagen sin deformación, precio, disponibilidad y formularios POST con CSRF para agregar al carrito. Una búsqueda sin coincidencias muestra un mensaje y no vuelve al catálogo completo; continúa usando PostgreSQL `pg_trgm` y paginación. El selector de idioma mantiene inglés y español.

En F-08 se conservó Bootstrap local `5.3.0-alpha1` hasta revisar las demás páginas; F-13 lo actualiza a `5.3.8` estable tras esa comprobación transversal. La cabecera nueva ya no necesita su JavaScript. Se retiró la carga global de Stripe.js, que no era utilizada por el Checkout alojado y causaba una petición externa al abrir cualquier página. No se modificó el inicio de Checkout, pagos, inventario ni puntos.

### F-09: ficha de producto y correcciones F-08

Portada, tienda, categoría y minicarrito precargan imágenes con `Prefetch` y usan la lista precargada para la primera imagen. La prueba PostgreSQL con 1 y 12 productos (dos imágenes por producto) observó una sola consulta a `ProductImage` por página; con 12 productos en minicarrito fueron dos consultas de imágenes en portada: una para productos destacados y otra para el carrito. No se cambió el esquema ni se añadió caché. El aviso de cookies minimizado libera la página y conserva ese estado durante la navegación en la sesión, sin registrar aceptación; restaurar y aceptar mantienen la decisión anterior en `localStorage`.

La ficha usa la identidad visual F-08, galería con miniaturas accesibles, precio, disponibilidad, categorías, puntos y cantidad limitada por `available_limit` (10 cuando el stock es ilimitado). El formulario sigue siendo POST con CSRF y el backend valida inventario y cantidad; JavaScript solo facilita los controles y evita dobles envíos accidentales. Los productos inactivos dan 404. Las descripciones históricas se limpian al mostrarlas con `nh3`, conservando etiquetas de formato, enlaces HTTP/HTTPS/correo e imágenes, y descartando scripts, eventos HTML y enlaces peligrosos. No se reescribieron filas existentes.

Se inspeccionó en navegador real con producto e imágenes sintéticos sobre la base PostgreSQL desechable: 360, 390, 768, 1024 y 1440 px sin desbordamiento horizontal; español e inglés; cambio de miniatura, cantidad y alta al carrito con mensaje de éxito. En un origen local nuevo, minimizar el aviso permitió navegar sin aceptar, el estado siguió minimizado al cambiar de página, los controles funcionaron con teclado y aceptación persistió tras recargar. No hubo errores de consola. Las pruebas de servicios de pago y datos comerciales históricos no se modificaron.

Verificación F-09: 144/144 pruebas Django sobre PostgreSQL 18.6 aislado, 12/12 de aislamiento y 4/4 del ejecutor. `manage.py check` no encontró problemas y `makemigrations --check --dry-run` no detectó migraciones.

### F-10: carrito y checkout

El carrito presenta productos, imágenes o respaldo, precio unitario, cantidad, subtotal y resumen con importes calculados por el servidor. Las cantidades y la eliminación mantienen POST y CSRF; los errores y éxitos se muestran dentro de la página. Si un producto del carrito autenticado queda inactivo o sin stock suficiente, se muestra el problema y se oculta el acceso directo a checkout también en el minicarrito. El carrito de visitante sigue recalculando precios y validando su cookie en el servidor.

Checkout muestra dirección, notas, puntos, resumen, método de pago y términos con etiquetas y errores por campo. El canje y retiro de puntos usan los endpoints existentes y recargan los importes autorizados por Django; JavaScript no decide el total. Las opciones PayPal y Stripe solo aparecen cuando el entorno y las credenciales del proveedor correspondiente están habilitados. `postgres_test` conserva opciones sintéticas para pruebas con proveedores simulados; `postgres_sandbox` requiere la habilitación explícita existente y solo puede mostrar credenciales Sandbox. No se modificaron los servicios financieros, las capturas, inventario ni puntos. Los archivos visuales usan la versión `f10` de URL para evitar CSS/JS antiguo en caché.

La revisión visual usó PostgreSQL 18.6 desechable y datos sintéticos en navegador a 360, 390, 768, 1024 y 1440 px, español e inglés, con carrito lleno/vacío y checkout. Se comprobaron imágenes y respaldo, cambios de cantidad, eliminación, dirección, selección de pago y canje/retiro de puntos; no se inició ningún pago. La regresión F-10 descubrió y aprobó 158/158 pruebas Django sobre PostgreSQL 18.6 aislado (144 previas y 14 nuevas), 12/12 de aislamiento y 4/4 del ejecutor. `check` dio cero problemas y `makemigrations --check --dry-run` no detectó cambios.

### F-11: área de cliente y pedidos

Perfil, direcciones, pedidos y puntos comparten un layout de cuenta con navegación activa del servidor, menú lateral en escritorio y enlaces compactos en móvil. Las pantallas reutilizan los tokens de la tienda, muestran etiquetas asociadas a campos, errores, confirmaciones y cancelación. El perfil conserva el correo de acceso de solo lectura y el flujo de contraseña existente. Cerrar sesión ahora exige POST con CSRF. Se retiraron las cinco hojas y scripts heredados de cuenta sin consumidores.

Las listas de pedidos y puntos exigen autenticación explícita; el detalle continúa filtrado por comprador y devuelve 404 para pedidos ajenos o identificadores inválidos. El historial mantiene 20 registros por página, orden estable y estados vacíos. El pago se presenta separado del estado del pedido: un cobro completado no equivale a envío. Se consultan intentos y eventos de revisión sin exponer sus motivos privados, transacciones ni respuestas del proveedor. Los pedidos históricos conservan nombres, cantidades, precios y direcciones; el seguimiento presenta todas las entradas, incluso sin enlace, y solo enlaza URLs HTTP/HTTPS válidas sin credenciales.

El editor actual sigue trabajando sobre la primera dirección guardada; ahora conserva otras direcciones del comprador en vez de sobrescribirlas. No incorpora operaciones nuevas de alta múltiple, selección o eliminación. Las direcciones de pedidos anteriores permanecen intactas. Los límites de longitud de los campos se validan contra los tamaños ya existentes del modelo, también en el formulario compartido de checkout. No se cambian modelos, migraciones, servicios de pago, inventario ni movimientos de puntos.

La cobertura F-11 está en `tests_postgres.test_f11` y requiere el ejecutor PostgreSQL aislado. Incluye autorización, perfil, direcciones, CSRF, estados, seguimiento, paginación, traducciones y consultas sin N+1. Para la regresión completa, usar los módulos de aplicaciones con su nombre completo, evitando que el descubrimiento por carpeta importe `product.tests` fuera de `applications`:

```bash
"$KATYSHOP303_PYTHON" -B manage.py test applications.user.tests applications.order.tests applications.home.tests applications.product.tests applications.cart.tests applications.points.tests tests_postgres --settings=katyshop303.settings.postgres_test -v 1
```

La revisión visual real utilizó datos sintéticos en PostgreSQL desechable a 360, 390, 768, 1024 y 1440 px: perfil, direcciones, errores, historial, detalle, puntos y estados vacíos, con español e inglés. Se verificaron guardado y cancelación, estado obligatorio por país, paginación, teclado, foco y navegación móvil. El captcha se sustituyó únicamente dentro del proceso temporal de vista previa para evitar contacto con Google; el formulario entregado conserva reCAPTCHA. No se contactaron proveedores de pago ni se abrieron enlaces externos de seguimiento. Las validaciones de Stripe Test Mode, PayPal Live y despliegue conservan su alcance pendiente independiente.

Verificación final F-11: 183/183 pruebas Django sobre PostgreSQL 18.6 aislado (25 nuevas), 12/12 de aislamiento y 4/4 de seguridad del ejecutor; cero fallidas u omitidas en esos bloques finales. `check`, sintaxis y comprobación de migraciones pasaron. No se utilizó SQLite. La incidencia inicial de descubrimiento y su corrección de comando están registradas en la documentación privada de modernización.

### F-12: autenticación y cierre visual verificados

Se retomaron los cambios existentes sobre `f25bb63c37dbc38522423360df23db11c8eac1d2`, sin reiniciar el desarrollo. Login, registro, activación y recuperación comparten el diseño F-08/F-11, formularios con etiquetas, errores por campo, traducciones y controles de contraseña. Se conservan reCAPTCHA, el carrito de visitante, la sesión y el retorno seguro al checkout. El registro normaliza el correo, valida tamaños y contraseñas y serializa altas concurrentes por correo en PostgreSQL; usuario y carrito se crean en la misma transacción.

La activación usa tokens Django con `PASSWORD_RESET_TIMEOUT` (valor predeterminado de Django: 259200 segundos, tres días), confirmación mediante POST y CSRF, bloqueo de usuario e invalidación tras activar o reenviar. Los enlaces históricos de seis caracteres no contienen fecha de emisión: `User.modified` no acredita su antigüedad y no se acepta como caducidad retroactiva. Se conserva la ruta antigua y presenta acceso al reenvío para obtener un enlace firmado nuevo; las cuentas y los datos se conservan. El reenvío responde de forma neutral para cuentas desconocidas, activas e inactivas y aplica un intervalo mínimo de 60 segundos con bloqueo de fila. El intervalo usa la fecha de modificación existente y puede alargarse si otra operación modifica al usuario; no se añadió un campo ni migración.

La recuperación conserva `default_token_generator`, comprobación en GET y POST y consumo transaccional. Los avisos administrativos de registro, activación y cambio de contraseña se mantienen con sus destinatarios originales y solo el ID interno en el cuerpo; no incluyen nombres, correos de compradores, contraseñas ni tokens. Todas las pruebas utilizaron exclusivamente correo `locmem`. Un fallo de entrega no expone la excepción SMTP ni revierte una cuenta ya creada: se permite solicitar el reenvío. La corrección de presentación F-11 hace prevalecer `Refunded` sobre un evento histórico de revisión, manteniendo advertencia si existe un intento actualmente `Review`; el modelo no permite afirmar la resolución de un evento solo por sus notas.

CSRF se verificó en el navegador de la app sobre un servidor temporal nuevo: un formulario fresco inició sesión y un formulario abierto antes de otro login recibió 403 por token anterior a la rotación. Recargar obtiene el token vigente. Las pruebas cubren también ausencia de token y origen ajeno (403) y POST válidos del mismo origen. No se deshabilitó CSRF, no se añadió `csrf_exempt` y no se cambiaron `trusted origins` ni cookies productivas. La causa exacta del rechazo de la conversación interrumpida no puede reconstruirse con la evidencia disponible.

Validación del 25 de octubre de 2026: **219 descubiertas, ejecutadas y aprobadas** en la regresión Django sobre PostgreSQL 18.6 desechable; **12/12** de aislamiento y **4/4** del ejecutor; cero fallidas u omitidas. Primero pasaron las **36/36** específicas de F-12, incluidas concurrencia de registro, activación, reenvío y recuperación. `manage.py check`: cero problemas; `makemigrations --check --dry-run`: sin cambios; sintaxis de nueve archivos Python y `auth.js`, 14 `__init__.py` vacíos y `git diff --check`: correctos. No se utilizó SQLite, no se contactaron proveedores y no se hicieron commits ni push.

La primera entrega dejó pendiente la matriz responsive porque la herramienta mantuvo unos 1100 px y Computer Use detuvo el intento de Chrome. Esas capturas siguen sin acreditar tamaños móviles. En la continuación de cierre, la capacidad documentada del navegador de la app sí adoptó los cinco tamaños: `window.innerWidth` fue 360, 390, 768, 1024 y 1440, con `documentElement.clientWidth` de 345, 375, 753, 1009 y 1425 px por la barra vertical. Se revisaron 15 pantallas/estados en cada idioma, 150 combinaciones, sin desbordamiento horizontal; también 150 recorridos Tab con orden correcto y foco visible de 3 px. Los estados incluyen errores y confirmaciones generados por las vistas reales con datos sintéticos, POST protegido y correo locmem; su inspección visual utiliza instantáneas de esas respuestas, sin volver a enviar contraseñas en el navegador.

Se corrigieron dos defectos visuales demostrados: faltaba la traducción española de la confirmación neutral de recuperación y el borde de los campos tenía contraste 2.08:1 sobre blanco; ahora es 3.50:1. Se actualizó a `auth.css?v=f12.1` tras observar que el navegador conservaba el color anterior en caché. No cambian geometría, backend, tokens, CSRF ni sesiones. La confirmación y los bordes finales se verificaron de nuevo a los cinco tamaños; los siete CSS y cuatro JS respondieron HTTP 200 y no aparecieron errores/advertencias en la consola observada. Mostrar/ocultar contraseña funciona con Espacio, el menú móvil con Enter/Escape y el selector de idioma conserva su POST existente.

**F-12 cerrada dentro de su alcance local.** Tras la traducción pasaron 7/7 pruebas de recuperación; después del último ajuste visual pasaron las dos específicas de plantilla/idioma y la regresión F-12 final de 36/36, sin fallidas ni omitidas en cada bloque. La regresión global anterior de 219/219, aislamiento 12/12 y ejecutor 4/4 se reutilizan: no se repitieron porque solo cambiaron un borde, su versión de CSS y una traducción. El catálogo MO conserva todas sus entradas previas y añade únicamente la traducción corregida. `git diff --check` correcto. La vista previa se cerró, eliminó su base desechable y restauró el viewport; el clúster existente se conserva. La revisión no certifica lector de pantalla, dispositivos físicos, reCAPTCHA externo ni despliegue. No se inicia F-13.

### F-13: Bootstrap estable y coherencia visual

Bootstrap local pasa de `5.3.0-alpha1` a **5.3.8**, última estable de la serie 5 confirmada en la documentación oficial al ejecutar la tarea. Se reemplazaron los 44 archivos distribuidos existentes (32 CSS/mapas y 12 JavaScript/mapas), con licencia MIT y sin instalar herramientas ni cambiar dependencias Python. La tienda carga una sola hoja local `bootstrap.min.css?v=5.3.8`; sus componentes propios no requieren cargar JavaScript Bootstrap. Los 44 recursos coinciden byte por byte con la distribución oficial.

Se corrigieron defectos observados de presentación: contacto adopta los tokens compartidos, etiquetas y errores por campo; términos, privacidad y reglas conservan sus textos con títulos y contraste legibles; 404 conserva su estado HTTP y ofrece navegación común traducida. Los bordes de formularios compartidos alcanzan 3.50:1 sobre blanco, el foco usa azul de 3 px y el foco de cantidades queda dentro del control para evitar recortes. Se actualizaron las versiones de URL de las hojas afectadas. No cambian modelos, autenticación, sesiones, pagos, inventario ni puntos.

Se abrieron 34 pantallas/estados en inglés y español a **360, 390, 768, 1024 y 1440 px efectivos**: 340 combinaciones finales sin desbordamiento horizontal, con `innerWidth` y `clientWidth` registrados. Incluyen tienda, cuenta, autenticación, contacto, información legal, errores y cuatro resultados PayPal sintéticos. Pasaron 110 recorridos de teclado y 20 comprobaciones adicionales del foco de cantidades; se comprobaron menú, minicarrito, cookies, buscador, idioma, galería, cantidades y retorno de autenticación a checkout. Los 27 CSS/JS referenciados respondieron HTTP 200 y no se observaron errores o advertencias de consola. La vista previa usó exclusivamente datos sintéticos y PostgreSQL aislado, correo locmem y red externa bloqueada; ya está cerrada y su base temporal eliminada.

Validación final: **226 pruebas Django descubiertas/ejecutadas/aprobadas** sobre PostgreSQL 18.6 (incluye siete nuevas F-13), **12/12** de aislamiento y **4/4** del ejecutor; cero fallidas u omitidas en los bloques finales. Primero pasaron las siete específicas F-13. `check`, comprobación de migraciones, sintaxis de 120 archivos Python y 16 JavaScript, 15 `__init__.py` vacíos y `git diff --check` correctos. Un primer intento del bloque de seguridad se lanzó por error mientras seguía activa la suite global y falló en cuatro comprobaciones de preparación al encontrar su base ocupada; las protecciones conservaron la base y la repetición secuencial final pasó 4/4.

**Pendiente concreto:** probar en navegador `prefers-reduced-motion: reduce`; las reglas CSS están presentes y revisadas, pero la herramienta disponible no ofrece emulación de esa preferencia y no se certifica su ejecución. En Chrome: DevTools → More tools → Rendering → Emulate CSS media feature prefers-reduced-motion → reduce; en una vista previa aislada de procesamiento, comprobar indicador estático, transiciones ausentes y navegación operativa, manteniendo desactivado el POST automático exclusivamente en esa vista previa. Las páginas genéricas 403/500 no se modernizaron ni se certificaron visualmente. Esta revisión no certifica lectores de pantalla, dispositivos físicos ni servicios externos. La documentación privada detalla evidencia y límites; no se inicia otra fase ni se hace commit o push.

### Cierre puntual de F-13: reglas de puntos

La vista pública de reglas ahora obtiene directamente las tasas de configuración para visitantes y compradores; el ejemplo de $100 refleja esa misma tasa. Si no hay configuración válida, omite las cifras de conversión en vez de mostrar importes vacíos o inventados. El encabezado «reserve of law» queda fuera del párrafo precedente. No se cambian las reglas ni los servicios de puntos, pagos o inventario. La frase contractual que sitúa la acreditación después del envío sigue intacta: su discrepancia aparente con el crédito tras el pago queda para decisión de la propietaria.

El navegador de Windows interrumpió la comprobación de movimiento reducido porque Computer Use no pudo determinar la URL activa con confianza. **No se ha comprobado `reduce` en navegador.** Para completarla en Chrome, abrir únicamente una vista previa local aislada con datos sintéticos y procesamiento sin envío automático, activar DevTools → More tools → Rendering → Emulate CSS media feature `prefers-reduced-motion: reduce` y comprobar que el indicador está inmóvil, las transiciones generales son inmediatas y menú móvil/minicarrito siguen abriendo y cerrando. No usar una página de pago real para esta comprobación.

Validación del cierre puntual: dos pruebas nuevas de puntos 2/2, regresión Django PostgreSQL 18.6 **228/228** (incluye las nuevas), aislamiento **12/12** y seguridad del ejecutor **4/4**; sin fallidas ni omitidas en los bloques finales. `check` y migraciones correctos. La vista previa y su base desechable se cerraron y el clúster local iniciado para esta comprobación se detuvo.

### F-14: preparación local de Stripe Test Mode

**Preparación local comprobada con mocks y eventos sintéticos; Stripe externo sigue pendiente.** No se leyó ni modificó `secret.json`, no se inició sesión en Stripe ni se crearon sesiones o pagos externos. Checkout alojado, modelos, migraciones y PayPal se conservan.

El código ya seleccionaba `STRIPE_ENVIRONMENT=test/live`, comprobaba el prefijo de la clave privada y verificaba firmas y `livemode` del evento. El cargador sandbox solo admitía PayPal: ahora puede exponer también **`STRIPE_TEST_PRIVATE_KEY`** (`sk_test_…`) y **`STRIPE_TEST_ENDPOINT_SECRET`** (`whsec_…`) del JSON central, exclusivamente al seleccionar **`KATYSHOP303_SANDBOX_STRIPE_TEST=1`**. Son los nombres Test que ya esperaban los consumidores; no se requiere clave pública para el Checkout alojado. Ese selector no contiene credenciales ni habilita llamadas. Sin él se conserva la carga anterior; con él ambas claves son obligatorias y no hay alternativa Live. `STRIPE_PUBLIC_KEY`, `STRIPE_PRIVATE_KEY` y `STRIPE_ENDPOINT_SECRET` originales permanecen intactos. `postgres_test` nunca carga claves del JSON, aunque se active ese selector.

El prefijo `whsec_` no identifica Test o Live: el propietario debe verificar la cuenta y el origen del secreto. El cargador rechaza reutilizar un secreto de webhook Live conocido en el mismo JSON; no puede acreditar por sí solo la procedencia de un valor etiquetado incorrectamente. El listener de Stripe CLI usa su propio secreto, distinto del endpoint del Dashboard. No copiar valores al chat, variables de entorno, argumentos de comandos, Git, logs ni ZIP.

El ensayo Stripe dispone del módulo **`katyshop303.settings.postgres_stripe_test`**, independiente del sandbox PayPal: fija PostgreSQL 18.6, clúster/ruta/rol/puerto locales y la base **nueva** `katyshop303_f14_stripe_test` con comentario `katyshop303-f14-stripe-test-only`. Exige `KATYSHOP303_ALLOW_STRIPE_TEST_COMMANDS=1`, rechaza el ejecutor automatizado y cualquier destino distinto. Por defecto no abre el JSON ni habilita pagos; no carga claves PayPal y deja ese proveedor deshabilitado. La carga del par Test requiere el selector anterior; las llamadas y recepción de webhooks requieren además `KATYSHOP303_STRIPE_TEST_PROVIDER_CALLS=1`, que no habilita PayPal. Para login sin Google se puede activar `KATYSHOP303_STRIPE_TEST_LOCAL_CAPTCHA=1`, restringido al host/puerto `127.0.0.1:8000` o `localhost:8000` y solicitudes loopback; no se admite host público en esta configuración. Se comprobó el módulo sobre una base recién creada: migraciones completas, siete tablas comerciales vacías y posterior eliminación tras cotejar OID y marca, sin leer el JSON.

F-14 valida el importe y moneda del snapshot del intento antes de crear cupones/sesiones y rechaza respuestas con `livemode` incorrecto o ausente, importes/monedas discrepantes, enlaces fuera de Checkout y caducidad pasada. `PaymentOperation` registra inicio, ID recibido y error por categoría, junto a las claves de idempotencia estables, sin serializar excepciones, respuestas, enlaces ni datos del comprador. Si la respuesta se pierde, el webhook firmado puede recuperar la sesión desde `order_id`/`attempt_id`; el reintento conserva las claves. La creación de un intento de 24 horas o más queda bloqueada para conciliación manual, incluso si no consta una llamada previa: es una barrera conservadora para intentos históricos. Stripe permite eliminar claves de idempotencia tras 24 horas; reutilizarlas después puede crear otra operación. [Contrato oficial de idempotencia](https://docs.stripe.com/api/idempotent_requests).

Los eventos Stripe aceptados guardan ID, resultado y datos financieros disponibles en `PaymentEvent`, en la misma transacción que la confirmación. Un éxito asíncrono no marcado pagado deja evidencia idempotente de revisión. Firmas incorrectas o vencidas, entorno incorrecto, referencias ajenas y payloads inválidos se rechazan; duplicados y resultados tardíos conservan los efectos comerciales una sola vez. Volver por éxito/cancelación en el navegador no acredita un pago ni anula la sesión remota. `customer_email` sigue siendo el contrato vigente; no se ha probado externamente continuidad de clientes Stripe históricos.

Pruebas específicas reproducibles, con las variables PostgreSQL aisladas de F-04 y el intérprete aprobado:

```bash
"$KATYSHOP303_PYTHON" -B manage.py test tests_postgres.test_f14 --settings=katyshop303.settings.postgres_test -v 1
```

La regresión completa usa el comando de F-11, que descubre también F-14. Ejecutar después, secuencialmente, `python -B -m unittest tests_postgres.runner_safety_checks -v` con ese mismo intérprete y settings, y `python -B -m unittest discover -s tests_isolation -v`. No usar SQLite ni ejecutar seguridad del ejecutor mientras la suite utiliza su base temporal.

Para la **primera prueba externa futura**, pendiente de autorización expresa:

1. El propietario debe autorizar cuenta/entorno Stripe Test, acceso, listener y una compra ficticia, e introducir privadamente las dos claves Test indicadas en `secret.json`. No se han comprobado su existencia ni procedencia. La CLI no estaba en PATH durante F-14; no se instaló ni autenticó.
2. Crear una **base PostgreSQL 18.6 nueva y desechable** en el clúster local verificado, propiedad de `katyshop303_owner`, con el nombre y comentario F-14 indicados, y habilitar `pg_trgm` exclusivamente allí. Si ya existe, detenerse: no reutilizarla ni borrarla por nombre. No tocar `katyshop303_f06_sandbox`, que conserva el historial PayPal. Seleccionar el nuevo módulo y ejecutar `check` y `migrate --noinput` con la carga del JSON y llamadas desactivadas. Crear administrador, comprador, dirección, tasas de puntos y un producto de stock limitado enteramente ficticios. No copiar usuarios, productos o datos existentes.
3. Con cuenta autorizada, correo locmem, acceso local y Test seleccionado, habilitar `KATYSHOP303_SANDBOX_STRIPE_TEST=1` y `KATYSHOP303_STRIPE_TEST_PROVIDER_CALLS=1`; iniciar un único proceso local sin autoreload. Mantener el mismo origen de retorno durante los reintentos. Las credenciales permanecen en el JSON; el selector genérico PayPal no es necesario. La sesión local de configuración se muestra debajo: las opciones de carga y llamadas solo se activan después de la autorización externa.
4. Tras autorizar e instalar/autenticar la CLI para la cuenta Test correcta, usar `stripe listen --events checkout.session.completed,checkout.session.async_payment_succeeded,checkout.session.async_payment_failed,checkout.session.expired --forward-to http://127.0.0.1:8000/webhook-stripe/`, **sin `--live`**. Guardar privadamente el secreto de ese listener en `STRIPE_TEST_ENDPOINT_SECRET` y reiniciar el proceso para recargarlo. Alternativamente, registrar un endpoint HTTPS Test con payload **Snapshot** y su propio secreto. [Webhooks y listener oficiales](https://docs.stripe.com/webhooks).
5. Crear una compra pequeña ficticia desde el checkout de la aplicación; pagar solo con una [tarjeta de prueba oficial](https://docs.stripe.com/testing). Comprobar en Stripe y localmente sesión, `payment_intent`, evento firmado, importe/moneda y `livemode=false`. Cotejar `Order`, `PaymentAttempt`, `PaymentEvent`, `PaymentOperation`, `PaymentNotification`, inventario y movimientos de puntos; repetir la entrega del mismo evento y confirmar que no se duplican. Probar cancelación y expiración por separado. Los eventos de `stripe trigger` son sintéticos y no sustituyen una compra vinculada al pedido local.
6. Detener listener/servidor y desactivar los selectores de llamadas/carga al finalizar; eliminar únicamente la base desechable cuya identidad se verificó. No repetir las compras PayPal ni iniciar Stripe Live o despliegue.

Configuración Git Bash para esa futura base nueva, con el clúster local ya verificado y activo (estos valores no son credenciales):

```bash
export KATYSHOP303_PYTHON="../../entornos/katyshop303/Scripts/python.exe"
export DJANGO_SETTINGS_MODULE=katyshop303.settings.postgres_stripe_test
export KATYSHOP303_ALLOW_STRIPE_TEST_COMMANDS=1
export KATYSHOP303_PG_HOST=127.0.0.1
export KATYSHOP303_PG_PORT=55432
export KATYSHOP303_PG_DATABASE=katyshop303_f14_stripe_test
export KATYSHOP303_PG_USER=katyshop303_owner
export KATYSHOP303_PG_DATA_DIR="C:/Users/Ronny/Desktop/entornos/katyshop303_pg18_data"
export KATYSHOP303_PG_PASSWORD_FILE="C:/Users/Ronny/Desktop/entornos/katyshop303_pg18_auth/password.txt"
unset KATYSHOP303_SANDBOX_STRIPE_TEST KATYSHOP303_STRIPE_TEST_PROVIDER_CALLS
export KATYSHOP303_STRIPE_TEST_LOCAL_CAPTCHA=1
"$KATYSHOP303_PYTHON" -B manage.py check
"$KATYSHOP303_PYTHON" -B manage.py migrate --noinput
# Tras autorización externa y configuración privada del par Test/listener:
# export KATYSHOP303_SANDBOX_STRIPE_TEST=1
# export KATYSHOP303_STRIPE_TEST_PROVIDER_CALLS=1
# "$KATYSHOP303_PYTHON" -B manage.py runserver --noreload --insecure 127.0.0.1:8000
```

El acceso a la cuenta, las claves, el listener y la compra externa son pendientes explícitos; los mocks locales no los certifican. La base F-14 usada para comprobar configuración se eliminó: el ensayo futuro requiere crear otra nueva con identidad comprobada. Resultados finales y auditoría de esta fase constan en la documentación privada de modernización y el manifiesto del ZIP único.

Resultado final F-14: **252 descubiertas, ejecutadas y aprobadas** en Django PostgreSQL 18.6 (incluye **24/24** específicas), **18/18** de aislamiento y **4/4** del ejecutor; cero fallidas y omitidas. `check`, migraciones, sintaxis de diez Python y `git diff --check HEAD` correctos; 14 inicializadores propios vacíos. Ambas bases desechables se eliminaron y se detuvo el clúster iniciado para la fase. Sin SQLite ni pruebas externas Stripe.

### Stripe — Preparación productiva sin validación externa

F-14B (25 de octubre de 2026) prepara la integración conservando Django MVT, Checkout alojado y los servicios financieros. **No autoriza activar producción.** No hay acceso autorizado a la cuenta Stripe de la propietaria: no se ejecutaron sesiones, cobros ni webhooks externos, tampoco en Test. No se leyó `secret.json`, ni se modificaron PayPal, sus compras, modelos, migraciones o dependencias.

1. **Verificado localmente.** Python 3.14.9, Django 6.1.2, PostgreSQL 18.6 aislado y stripe-python 16.0.0. Se reforzaron las barreras locales/productivas, el formato de claves y secreto de firma, IDs, URLs nuevas/guardadas, centavos exactos y máximo de 100 líneas antes de crear cupones. `postgres_test` usa un transporte Stripe que impide HTTP incluso si se le inyecta una clave; `dev`, `test` y módulos desconocidos bloquean el inicio y la reutilización de enlaces.
2. **Contratos oficiales.** La serialización real del SDK 16.0.0, interceptada en memoria, usa `client.v1.coupons.create(params, options=...)` y `client.v1.checkout.sessions.create(params, options=...)`, con API `2026-09-30.endive`. Se contrastaron [sesiones](https://docs.stripe.com/api/checkout/sessions), [fulfillment](https://docs.stripe.com/checkout/fulfillment), [webhooks](https://docs.stripe.com/webhooks), [idempotencia](https://docs.stripe.com/api/idempotent_requests), [claves](https://docs.stripe.com/keys), [pruebas](https://docs.stripe.com/testing) y [versionado](https://docs.stripe.com/api/versioning). Se conserva el payload previo para no cambiar parámetros durante un reintento idempotente. El receptor usa payload **Snapshot** firmado; los ejemplos Thin/v2 no son intercambiables. La matriz y diferencias respecto a la receta de fulfillment constan en `docs/MODERNIZACION.md` privado.
3. **Simulado.** Pagos/pending/rechazo asíncrono/expiración, duplicados, segundo intento/cobro, eventos tardíos y fuera de orden, retorno antes/después del webhook, respuesta perdida, error SQL real controlado con rollback y repetición concurrente desde dos conexiones PostgreSQL. Un pago de USD 9 descuenta una unidad, canjea 35 puntos, acredita nueve y genera un aviso local una vez. No se garantiza entrega SMTP exactamente una vez ante una caída externa.
4. **Sin verificación externa.** Cuenta, permisos, claves reales, procedencia del secreto, compatibilidad efectiva del endpoint/API, método habilitado, TLS, llegada/reentrega de eventos, correo y primer pago siguen pendientes. No se consideran certificadas por los mocks. La presentación de moneda mediante Adaptive Pricing depende del Dashboard; la moneda de integración continúa siendo USD y debe revisarse antes de activar.
5. **Activación futura.** Conservar `STRIPE_PUBLIC_KEY`, `STRIPE_PRIVATE_KEY` y `STRIPE_ENDPOINT_SECRET` originales. La clave pública sigue sin consumirse en Checkout alojado. Live exige `katyshop303.settings.prod`, selección explícita `KATYSHOP303_STRIPE_ENVIRONMENT=live`, prefijo privado correspondiente y **`KATYSHOP303_STRIPE_LIVE_ENABLED=1`**, desactivado por defecto. Ese interruptor tampoco concede autorización humana. Se rechazan bases `test_*`, las tres bases locales conocidas y motores distintos de PostgreSQL, comprobando también la conexión efectiva. No existe alternativa automática Test/Live. El cliente admite `sk_` y `rk_` del entorno; el cargador Test operativo anterior mantiene su contrato `sk_test_`. Ningún prefijo acredita identidad de cuenta o permisos. Verificar cuenta titular, permisos de Checkout/cupones, par Live y secreto propio del endpoint, cuatro eventos suscritos, Snapshot y API del SDK, HTTPS/TLS y proxy/IIS, base productiva correcta, método `card`, recepción y entrega de eventos, responsables de conciliación y compensación. No habilitar nada en esta fase.
6. **Primer pago autorizado.** Solo tras autorización y verificaciones anteriores, relacionar pedido/intento con Session, PaymentIntent y evento en la misma cuenta y entorno. Cotejar USD/importe, metadata, referencias y estado de pago antes de entregar; comprobar `Order`, `PaymentAttempt`, `PaymentEvent`, `PaymentOperation`, inventario, puntos y `PaymentNotification`. Reentregar autorizadamente el evento y confirmar ausencia de nuevos efectos. Documentar evidencia operativa sin claves ni payloads privados. No marcar pedidos pagados por el retorno del navegador.
7. **Si falla el webhook.** Identificar HTTP: 400 para firma/payload/identidad inválidos; 503 para configuración deshabilitada, secreto ausente o fallo temporal; 200 para eventos procesados, duplicados o tipos ajenos. Corregir la causa y solicitar reentrega del evento desde Workbench con autorización; verificar de nuevo los efectos. Un 200 con `Review` exige intervención comercial. Si el resultado externo es incierto, conservar el intento y buscar por sus IDs/metadata en la cuenta autorizada antes de crear otro. Pasadas 24 horas no reintentar creación sin conciliación. No pegar firmas antiguas, cambiar estados por SQL ni realizar reembolsos automáticos. Un aviso `Sending` o de entrega incierta requiere comprobar recepción antes de reenviarlo.

Pruebas F-14B con el entorno PostgreSQL aislado de F-04 y sin SQLite:

```bash
"$KATYSHOP303_PYTHON" -B manage.py test tests_postgres.test_f14 tests_postgres.test_f14b --settings=katyshop303.settings.postgres_test -v 1
```

Después ejecutar la regresión completa de F-11 y, secuencialmente al finalizar, aislamiento y seguridad del ejecutor. Los resultados finales F-14B se registran en la documentación privada y `MANIFEST.txt` del ZIP único de auditoría.

Cierre F-14B: **271 descubiertas, ejecutadas y aprobadas** en Django PostgreSQL 18.6, **19/19** de aislamiento y **4/4** del ejecutor, sin fallidas ni omitidas. Las 43 Stripe y 50 focalizadas ampliadas son subconjuntos de la global. `check`, migraciones, sintaxis de siete Python y `git diff --check HEAD` correctos; 14 inicializadores propios vacíos. La base temporal y fixtures se eliminaron y el clúster iniciado se detuvo. No se utilizó SQLite ni se ejecutó integración externa Stripe.

### F-15: auditoría local de correo y reCAPTCHA (26 de octubre de 2026)

Se conservan Django MVT, django-recaptcha **4.1.0/v3**, SMTP por `MAILERS` y las claves originales `EMAIL`, `PASS_EMAIL`, `RECAPTCHA_PUBLIC_KEY` y `RECAPTCHA_PRIVATE_KEY` de `secret.json`. Su compatibilidad se comprobó con un cargador sintético; el JSON privado no se abrió. No cambian modelos, migraciones, proveedores de pago, inventario, puntos ni compensaciones.

- **Validado localmente:** destinatarios separados de comprador/administración, activación y recuperación firmadas con caducidad e invalidación, neutralidad de recuperación/reenvío y del registro válido repetido, aislamiento de fallos de correo respecto al pago confirmado y descarte de avisos al revertir la transacción. El registro mantiene una sola cuenta/carrito bajo concurrencia. La alerta de stock ahora espera `on_commit`; los avisos de contraseña solo incluyen el ID interno.
- **Defectos corregidos:** contacto imprimía excepciones SMTP y aceptaba un resultado cero como éxito; `PaymentNotification.last_error` guardaba texto privado de la excepción; el seguimiento administrativo fallaba sin dirección/tracking, no gestionaba SMTP y podía enviar enlaces inseguros. Los resultados cero del backend ya no acreditan envío. Se fija timeout SMTP de diez segundos, conservando Gmail/587/STARTTLS y los nombres privados existentes.
- **reCAPTCHA:** los cuatro formularios protegidos mantienen el widget/transporte existente y exigen `success=true`, ausencia de errores del proveedor, acción exacta (`login`, `register`, `profile`, `contact`), puntuación numérica finita de **0.5 a 1** y hostname permitido por `ALLOWED_HOSTS`. Token ausente, rechazo, repetición comunicada por Google, timeout o respuesta mal formada bloquean la operación con un error genérico. Timeout de verificación: diez segundos. La clave privada y las respuestas del proveedor no se imprimen. El modo sintético local de login conserva sus barreras; no se habilita en producción.
- **Simulado:** mensajes en locmem; backend SMTP real de Django con transporte totalmente mockeado, incluidos conexión/TLS/autenticación/envío fallidos; `siteverify` y errores HTTP/JSON/red/cuota. Los tokens reCAPTCHA no proceden de Google. [Google documenta verificación y uso único de tokens](https://developers.google.com/recaptcha/docs/verify); la aplicación verifica cada envío y depende del proveedor para caducidad y consumo. La [FAQ oficial](https://developers.google.com/recaptcha/docs/faq) advierte que ciertos excesos de cuota pueden devolver una puntuación fija alta: una respuesta con aviso de error también se rechaza.
- **Pendiente externo:** recepción SMTP, spam/rebotes, SPF/DKIM/DMARC, credenciales y TLS reales; cuenta/tipo de claves v3, dominios, proyecto/migración y cuota/facturación aplicables, carga JavaScript, puntuaciones y UX reales de reCAPTCHA. Los detalles y referencias oficiales están en `docs/MODERNIZACION.md` privado. No se migró una cuenta ni se activó un servicio externo.

`Sent` significa aceptación por el backend para los dos correos del pedido, no entrega al buzón. Si el comprador lo recibió y falló el aviso administrativo, el conjunto queda `Failed`: verificar **ambos** destinatarios antes de autorizar un reenvío. Los estados `Pending`/`Sending` tras una interrupción conservan la recuperación administrativa existente y no se reenvían automáticamente por duplicados de pago. El tracking es una acción manual repetible, sin garantía de envío único. Registro/recuperación/reenvío tienen respuesta pública neutral, pero no se han igualado tiempos SMTP ni implementado limitación general por IP; recuperación y reenvío conservan sus formularios sin captcha. Ninguna prueba local certifica ausencia total de enumeración por tiempos o abuso a gran escala.

Con las variables PostgreSQL aisladas de F-04 y su clúster activo, ejecutar primero:

```bash
"$KATYSHOP303_PYTHON" -B manage.py test tests_postgres.test_f15 tests_postgres.test_f12 applications.home.tests --settings=katyshop303.settings.postgres_test --noinput -v 1
```

Después, la regresión completa indicada en F-11 y, de forma secuencial, aislamiento y seguridad del ejecutor. Resultado F-15: **308 pruebas Django descubiertas, ejecutadas y aprobadas** en PostgreSQL 18.6, incluidas **37 nuevas F-15**; focalizadas **74/74**, aislamiento **20/20**, seguridad del ejecutor **4/4**. Cero fallidas y omitidas en esos bloques finales. `check`: cero problemas; comprobación de migraciones: sin cambios; sintaxis de 125 Python, 14 inicializadores vacíos y `git diff --check HEAD`: correctos. Base temporal y fixtures eliminados; clúster iniciado para la tarea detenido. Sin SQLite, correo real ni validación externa de reCAPTCHA. El ZIP único incluye todo el delta Git, instrucciones, documentación privada y manifiesto, con CRC y SHA-256 verificados. Sin commit, push ni despliegue.

### F-15B: correcciones menores de contacto y correo

`ContactForm.email` usa ahora `EmailField` para rechazar direcciones inválidas también mediante POST directo; conserva su widget y CSS. Se retiró el argumento explícito `fail_silently=False` de cuatro llamadas a `EmailMessage.send()`, conservando su valor predeterminado y el comportamiento SMTP existente. Las tres nuevas pruebas PostgreSQL comprueban correo inválido sin envío, correo válido y rechazo por reCAPTCHA ausente/inválido/no disponible. Verificación final: **311/311 Django PostgreSQL**, focalizadas **77/77**, aislamiento **20/20** y seguridad del ejecutor **4/4**, cero fallidas/omitidas. Check, migraciones, sintaxis y diff correctos; sin SQLite ni servicios externos. Se preservó F-15 y se detuvo el clúster iniciado para F-15B. Los detalles de reproducción y cierre constan en la sección F-15B de la documentación privada.
