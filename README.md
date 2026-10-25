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

El Bootstrap local permanece en `5.3.0-alpha1`: las otras páginas aún utilizan sus clases y no se sustituyó toda la hoja sin una comprobación de compatibilidad de esas páginas. La cabecera nueva ya no necesita su JavaScript. Se retiró la carga global de Stripe.js, que no era utilizada por el Checkout alojado y causaba una petición externa al abrir cualquier página. No se modificó el inicio de Checkout, pagos, inventario ni puntos.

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
