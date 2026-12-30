# KatyShop303

Tienda de comercio electrónico existente, recuperada y modernizada como proyecto profesional de portafolio. Permite explorar productos, gestionar cuentas y direcciones, comprar con descuentos por puntos y administrar pedidos e inventario. Conserva la arquitectura Django MVT y la organización de la tienda original.

**Estado al cierre F-16, 26 de octubre de 2026:** modernización general concluida para portafolio, con regresión local en PostgreSQL 18.6. La instalación productiva y las integraciones externas requieren validación y autorización independientes; este repositorio no acredita un despliegue realizado.

**Preparación de despliegue, 2 de noviembre de 2026:** código preparado para un ensayo de despliegue autorizado; **el corte a producción todavía está condicionado** a verificar IIS/proceso Python/TLS, respaldo reciente y restauración final, integridad, reversión y activación de proveedores. La auditoría local corrigió la publicación de estáticos heredados del Admin. El procedimiento vigente y los bloqueantes están al final de este README y en `docs/MODERNIZACION.md`, sección «Auditoría final de preparación para despliegue». No se accedió al VPS ni se desplegó.

**Configuración vigente (29 de diciembre de 2026): PayPal es el único proveedor activo.** Stripe está retirado en desarrollo y producción, incluso si permanecen sus antiguos flags o credenciales. Los pedidos, intentos, eventos y métodos históricos de Stripe se conservan; cualquier pago pendiente requiere revisión manual, sin iniciar otro cobro. El endpoint anterior devuelve HTTP 410. Las secciones históricas F-14/Stripe de este documento describen pruebas anteriores, no instrucciones operativas vigentes. No habilitar flags de Stripe. Las claves privadas del proveedor anterior no se cargan.

## Comprobantes de compra

El pago confirmado genera automáticamente un comprobante HTML responsive para el comprador y un aviso administrativo, ambos con versión de texto plano, logo incorporado y enlaces al pedido. No son facturas fiscales. La nota opcional del comprador se conserva desde el checkout (máximo 1000 caracteres), aparece en los dos correos si existe y en el detalle del pedido. La migración aditiva `order.0009_order_notes` añade la columna con valor vacío en pedidos anteriores. No se reconstruyen comentarios que nunca se almacenaron. Aplicar únicamente sobre una copia de trabajo o el entorno de despliegue autorizado; no modificar la restauración histórica.

## Funcionalidades

- Registro, activación por enlace firmado, login, recuperación de contraseña, perfil y direcciones.
- Catálogo por categorías, búsqueda PostgreSQL por trigramas, imágenes y descripciones HTML saneadas.
- Carrito de visitante en cookie, combinación con el carrito autenticado e importes recalculados en el servidor.
- Checkout con snapshot de artículos, dirección, precios, descuento y puntos; identidad para evitar pedidos duplicados.
- PayPal Orders v2 con intentos y eventos persistentes; historial Stripe conservado.
- Confirmación transaccional de pago, inventario y movimientos de puntos; reintentos y pagos adicionales sujetos a revisión.
- Historial y detalle de pedidos exclusivos del comprador, seguimiento y notificaciones por correo.
- Administración Django de catálogo, inventario, pedidos y conciliación; interfaz responsive en inglés y español.

## Tecnología y organización

Python **3.15.2**, Django **6.1.4**, PostgreSQL **18.6**, Django Templates, Bootstrap **5.3.8** y JavaScript sin framework adicional. `requirements.txt` fija Django, django-prose-editor con nh3, django-model-utils, django-recaptcha, Pillow, psycopg 3, Requests y Stripe. Django 6.1.4 conserva el soporte oficial para Python 3.15 e incluye siete correcciones de seguridad publicadas el 2 de diciembre de 2026. [Notas de Django 6.1.4](https://docs.djangoproject.com/en/6.1/releases/6.1.4/)

El editor de productos usa **django-prose-editor 0.28.0** con **django-js-asset 5.0.0**, resuelto por el propio editor. Se retiró el pin transitivo temporal de 4.2.0. El controlador **psycopg 3.3.7** carga su componente binario de la misma versión. **Stripe SDK 16.1.0** envía explícitamente la API **2026-09-30.endive** para conservar el contrato de Checkout y cupones.

La regresión de la actualización integral del **3 de noviembre de 2026** pasó **448/448 pruebas**. Incluye 370 en PostgreSQL 18.6, 9 de seguridad del ejecutor, 59 de aislamiento y configuración productiva, y 10 de JavaScript. El Admin abrió el formulario de productos con un único import map y permitió guardar y editar contenido saneado. `pip check`, `check --deploy` con configuración sintética y las comprobaciones de migraciones también pasaron. Granian 2.8.7 sirvió el WSGI del proyecto en el Windows local. El ensayo en Windows Server 2022 queda pendiente. El inventario y el procedimiento de reversión están en `docs/MODERNIZACION.md`.

| Carpeta | Responsabilidad |
| --- | --- |
| `katyshop303/` | Rutas, entrada WSGI/ASGI y configuración por entorno |
| `applications/user/` | Cuenta, autenticación, recuperación, direcciones y presentación de compras |
| `applications/product/` | Catálogo, búsqueda, imágenes, editor y saneamiento HTML |
| `applications/cart/` | Carritos, cantidades y cálculo de importes |
| `applications/points/` | Configuración, saldo, descuentos e historial |
| `applications/order/` | Checkout, pedidos, proveedores, confirmación transaccional y conciliación |
| `applications/home/` | Inicio, contacto e información pública |
| `templates/`, `static/`, `locale/` | Presentación, recursos locales y traducciones |
| `tests_postgres/`, `tests_isolation/` | Integración PostgreSQL y protección de configuración |

Las vistas coordinan formularios y servicios ORM. `checkout_service.py` prepara pedidos; `payment_service.py` confirma resultados verificados sin contactar proveedores. El retorno del navegador no acredita por sí solo un pago. No hay microservicios, colas ni infraestructura de CI/CD añadida.

## Desarrollo local

Leer el `AGENTS.md` del directorio padre. KatyShop303 utiliza exclusivamente su entorno externo `../../entornos/katyshop303`, con Python 3.15.2 y Django 6.1.4. Verificar ejecutable, versión y `sys.prefix` antes de pruebas o instalaciones. No crear `.venv` dentro del repositorio, cambiar versiones para resolver fallos ni compartir el entorno con otro proyecto. La preparación de un entorno nuevo o cambios de dependencias requieren su tarea autorizada.

Con el entorno virtual existente activado, desde Git Bash basta:

```bash
python manage.py runserver 127.0.0.1:8001
```

Abrir http://localhost:8001/ para registro, inicio de sesión y perfil: la clave reCAPTCHA TEST autoriza localhost, no 127.0.0.1. El arranque selecciona desarrollo por defecto, la base existente `katyshop303_local` y PayPal Sandbox. No carga credenciales Live ni Stripe. Gmail protegido está activo en desarrollo local para el comprador autorizado y el aviso administrativo de su pedido; para trabajar sin correos reales use `KATYSHOP303_DEV_SMTP_TEST=0`. El comprador autorizado sigue siendo el único habilitado para compras locales; los datos históricos no se alteran. Para trabajar offline puede desactivar PayPal con `KATYSHOP303_DEV_PAYPAL_SANDBOX=0`. Para consultar la restauración histórica se mantiene su selección explícita y aislamiento sin pagos. Producción sigue requiriendo selección y autorización expresas para comandos administrativos. Las pruebas automatizadas con base de datos no se ejecutan contra las dos bases existentes.

`secret.json` conserva la convención privada original y permanece fuera de Git. No copiar secretos a documentación, pruebas ni paquetes. `prod` se conserva separado. `postgres_sandbox` y `postgres_stripe_test` están retirados: fallan antes de abrir una conexión y ya no dependen del clúster antiguo; usar `dev` para compras manuales PayPal Sandbox y `postgres_test` para regresiones con mocks. No se inicia ni crea ningún servidor adicional.

### Webhook de PayPal

El endpoint HTTPS de producción será `https://katyshop303.com/webhook-paypal/`. Registrar la URL en la misma aplicación REST de PayPal que crea los pedidos y suscribir `CHECKOUT.ORDER.APPROVED`, `PAYMENT.CAPTURE.COMPLETED`, `PAYMENT.CAPTURE.REFUNDED`, `PAYMENT.REFUND.PENDING` y `PAYMENT.REFUND.FAILED`. Guardar el identificador del webhook registrado en el `secret.json` privado como `PAYPAL_LIVE_WEBHOOK_ID` para producción Live o `PAYPAL_SANDBOX_WEBHOOK_ID` para Sandbox. En desarrollo también se admite `KATYSHOP303_PAYPAL_SANDBOX_WEBHOOK_ID` temporal en el proceso del servidor. Sin identificador, el endpoint rechaza notificaciones; el regreso normal desde PayPal sigue disponible.

El webhook comprueba la firma mediante la API oficial de PayPal y consulta el pedido en Orders v2. Solo captura un pedido vigente, pendiente y aprobado, compartiendo el mismo bloqueo y la identidad de captura del retorno del navegador. Un evento de captura completada solo reconcilia un cobro existente; no inicia otro. La confirmación reutiliza el servicio de pedido, inventario, puntos y notificación existente. Los eventos repetidos no duplican cobros, stock ni correo. Si el proveedor o el bloqueo no están disponibles, responde 503 para permitir el reintento. Los casos dudosos conservan sus referencias y quedan en revisión.

No usar el simulador como prueba de firma real: verificar con un evento Sandbox auténtico y su reenvío en PayPal. En el VPS definitivo registrar su URL HTTPS, no una URL temporal. Nunca conectar el webhook de Sandbox a las claves Live.

### Compra manual local con PayPal Sandbox y Gmail

Preparación del **31 de octubre de 2026**, autorizada exclusivamente sobre `katyshop303_local`. PayPal Sandbox está habilitado por defecto en la copia local; SMTP real protegido también está habilitado por defecto en la copia local. `KATYSHOP303_DEV_PAYPAL_SANDBOX=1` carga solo `PAYPAL_SANDBOX_CLIENT_ID`, `PAYPAL_SANDBOX_CLIENT_SECRET` y `PAYPAL_SANDBOX_MERCHANT_ID` del JSON privado; reutiliza Orders v2. `KATYSHOP303_DEV_SMTP_TEST=0` desactiva Gmail y usa memoria si se necesita trabajar offline. Los flags solo admiten `0`/`1`. No editar credenciales ni usar cuentas PayPal reales.

Desde **Git Bash**, abrir una consola dedicada:

```bash
cd '/c/Users/Ronny/Desktop/Django projects/katyshop303'
KATYSHOP303_PYTHON='/c/Users/Ronny/Desktop/entornos/katyshop303/Scripts/python.exe'
"$KATYSHOP303_PYTHON" -B -c 'import sys,django; print(sys.executable); print(sys.version); print(sys.prefix); print(django.get_version())'
export DJANGO_SETTINGS_MODULE=katyshop303.settings.dev
export KATYSHOP303_DEV_DATABASE=katyshop303_local
export KATYSHOP303_DEV_PAYPAL_SANDBOX=1
export KATYSHOP303_DEV_SMTP_TEST=1
"$KATYSHOP303_PYTHON" -B manage.py check
"$KATYSHOP303_PYTHON" -B manage.py check_local_commercial
# Diagnóstico opcional explícito: OAuth Sandbox y UN correo sintético real.
# Ya se verificaron ambos; repetir este comando envía otro mensaje.
# "$KATYSHOP303_PYTHON" -B manage.py check_local_commercial --paypal-auth --send-email
"$KATYSHOP303_PYTHON" -B manage.py runserver 127.0.0.1:8001
```

Abrir `http://localhost:8001/`; se usa 8001 porque ya había un servidor en 8000. No se modificó ni detuvo aquel proceso. Un servidor anterior no hereda los flags de esta consola; reiniciar el proceso correspondiente para cambiar configuración. El dominio `localhost` debe estar autorizado en las claves reCAPTCHA v3 TEST existentes. Se conservan acción, umbral 0.5, hostname y token obligatorio, sin bypass. Si hay variables Live o endpoint PayPal personalizado heredados, la activación falla: retirarlas de esta consola dedicada antes de continuar.

Cada conexión comercial y cada operación del proveedor comprueba la base efectiva y la identidad real del servidor: PostgreSQL **18.6**, `katyshop303_local`, `127.0.0.1:5432`. Se rechazan la restauración, otros hosts/puertos/versiones y bases de pruebas. PayPal exige el endpoint fijo `https://api-m.sandbox.paypal.com`; se bloquean redirecciones de la API. Stripe está retirado. El checkout local solo admite al usuario cuyo email almacenado coincide exactamente con el correo configurado en `LOCAL_TEST_BUYER_EMAIL`, los proveedores de prueba habilitados y pedidos nuevos con identidad de checkout. No se modifican pedidos ni emails históricos para habilitarlo.

El backend central `katyshop303.local_mail.EmailBackend` valida **todo el lote antes de abrir SMTP**, incluidos To/CC/BCC y cabeceras alternativas, sin redirigir direcciones. Los mensajes del comprador solo admiten el correo configurado en `LOCAL_TEST_BUYER_EMAIL`. Para ensayar registro, activación y recuperación se admite exclusivamente el alias +katytest de ese mismo buzón, solo para la plantilla de autenticación y nunca para pedidos. Los avisos administrativos de pedidos solo admiten **katyshop303@gmail.com**, siempre que sea el administrador original configurado y que la base verifique un pedido con `checkout_key` del comprador autorizado. Se conserva la procedencia interna de la plantilla y se impide mezclar destinatarios de ambos roles. Se rechazan otros usuarios, pedidos históricos sin identidad de checkout y avisos genéricos sin procedencia (stock, cuentas, contacto plano). No se cambian emails almacenados ni el funcionamiento productivo de notificaciones.

La primera compra manual ya fue completada satisfactoriamente **según confirmó el propietario**, y recibió el correo del comprador. La consulta de solo lectura encontró el pedido **14299** en `On hold`, con `PaymentNotification=Failed`, `attempts=1` y `last_error=SMTPException`; el administrador configurado coincide con el autorizado. El bloqueo local anterior explica la ausencia del aviso administrativo. **No se modificó esa notificación, no se reenvió el par y no se repitió el pago.** El registro conserva su fallo parcial; una respuesta duplicada no lo convierte en pendiente ni reenvía. Antes de cualquier recuperación futura comprobar qué mensajes llegaron; no utilizar el reenvío conjunto para un mensaje ya recibido.

En la solicitud del 2 de noviembre de 2026 el propietario confirmó que **PayPal Sandbox ya fue validado manualmente**, incluidos Paid, On hold, inventario, puntos y ambos correos. El procedimiento siguiente se conserva como referencia; esta tarea no repite esa compra ni reenvía el pedido 14299:

1. Iniciar sesión en la tienda con la cuenta autorizada. La comprobación de lectura confirmó una cuenta activa. Usar la contraseña existente o recuperación normal; no cambiar credenciales históricas mediante scripts.
2. Anotar el carrito/saldo actuales de esa cuenta. Añadir un producto original desde el catálogo y modificar cantidad, por ejemplo 1 → 2 → 1. Para comprobar decremento físico elegir un producto con `amount_stock` entero suficiente. `NULL` conserva la regla existente: disponibilidad limitada a 10 por compra, sin decremento de una cantidad desconocida; no modificar el catálogo para forzar el caso.
3. Comprobar subtotal = suma de precio × cantidad, descuento y total. Sin canje, descuento cero. Con puntos disponibles y configuración válida, descuento = puntos utilizables / tasa de canje, redondeado hacia abajo a centavos y limitado para conservar total mínimo de USD 5; el canje efectivo se redondea hacia arriba. Los puntos a ganar se fijan en el snapshot del pedido según la tasa vigente. No inventar saldo ni modificar el historial.
4. Introducir una dirección **ficticia** en checkout (por ejemplo nombre Prueba Sandbox, ciudad San Juan, calle Calle Ficticia 123, código 00901 y un país/estado válidos del formulario). Revisar que no queden datos personales precargados en el envío. Aceptar términos y elegir PayPal.
5. Continuar a `www.sandbox.paypal.com`, entrar con una cuenta **Personal Sandbox** distinta de la Business vendedora y aprobar. Su email ficticio puede ser distinto del Gmail de la tienda: no cambiar el usuario ni el destinatario de KatyShop303. Obtener/consultar esa cuenta en el [panel de cuentas Sandbox](https://developer.paypal.com/sandbox-testing/accounts).
6. Al volver a la tienda, esperar la confirmación automática: JavaScript consulta el estado y realiza el POST protegido por CSRF sin abandonar la pantalla. El GET de retorno por sí solo no acredita pago. Comprobar resultado confirmado, un pedido nuevo `On hold`, intento `Paid`, ID de captura, totales y dirección del snapshot.
7. Verificar descuento de stock finito por la cantidad comprada, movimientos de canje/acreditación una sola vez y retiro de los artículos comprados del carrito. El saldo aumenta al confirmar pago según el comportamiento existente; no se espera al envío.
8. Comprobar **ambos buzones**: confirmación en el buzón privado configurado y aviso «New order» en `katyshop303@gmail.com`, incluidos spam. Verificar que ambos asuntos corresponden al **mismo pedido nuevo** y registrar su recepción por separado. `Sent` solo acredita aceptación del backend. Recargar el resultado no debe enviar otro par. Ante `Failed` o entrega parcial, revisar antes de solicitar reenvío en Admin.
9. Recargar resultado y consultar el mismo pedido/intento. Si se repite la confirmación, debe conservar la captura y los efectos locales. No crear intencionadamente otro intento para probar el reenvío del mismo. Comprobar que no aparecen pedidos, movimientos de puntos ni descuentos de inventario adicionales. Los reintentos concurrentes, respuesta perdida y duplicados se cubren además con mocks en PostgreSQL; repetir la prueba manual no certifica todas esas condiciones.
10. En otro checkout de prueba, cancelar en PayPal antes de aprobar/capturar. Debe volver al flujo de reintento, sin pedido pagado, captura, acreditación ni decremento y con el carrito conservado. `Pending` local tras cancelar la aprobación es el comportamiento esperado; no equivale a captura ni a anulación remota certificada. No editar pedidos históricos.

PayPal usa `intent=CAPTURE`: la aprobación del comprador se captura en el retorno confirmado; no es una integración adicional de autorización diferida. `PayPal-Request-Id` estable permite reintentos; ante resultado incierto no abrir otro pago sin conciliar. Sus [notificaciones Sandbox](https://developer.paypal.com/sandbox-testing/calls/) se consultan en el panel Sandbox, separadas de los correos SMTP que genera la tienda. No se esperan esos avisos simulados de PayPal en Gmail.

**Registro histórico de la preparación anterior, conservado sin reinterpretar sus resultados:** identidad DB y esquema sin migraciones pendientes; 12 productos disponibles; OAuth PayPal Sandbox aceptado, **sin creación/captura de orden en aquella tarea**; un correo sintético aceptado por Gmail con código `f58b5ddbb035` y recepción en **Recibidos confirmada por el propietario**. La compra manual posterior fue confirmada por el propietario como se indica arriba. En esta corrección no se hizo otro pago ni se enviaron correos reales; la recepción del aviso administrativo corregido sigue pendiente de la nueva compra manual.

**Registro histórico de la regresión anterior; sustituido como estado vigente por la nueva validación documentada al final:**

| Bloque | Descubiertas | Ejecutadas | Aprobadas | Fallidas | Errores | Omitidas |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Suite Django PostgreSQL 18.6 aislado | 342 | 342 | 340 | 2 | 0 | 0 |
| Seis nuevas comerciales, incluidas en la anterior | 6 | 6 | 6 | 0 | 0 | 0 |
| Aislamiento sin DB | 48 | 48 | 48 | 0 | 0 | 0 |
| Seguridad del ejecutor PostgreSQL | 4 | 4 | 4 | 0 | 0 | 0 |

Total sin sumar el subconjunto: **394 descubiertas/ejecutadas, 392 aprobadas, 2 fallidas, 0 errores, 0 omitidas**. No se utilizó SQLite. Los dos fallos son `test_f08.StorefrontTests.test_category_keeps_product_card_and_navigation` y `test_spanish_catalog_and_language_attribute`: aún esperan «View product»/«Ver producto», retirados en la fase anterior. Se conservan las tarjetas aceptadas y las pruebas anteriores sin alterarlas para aprobar. La suite global **no está verde**. Se documentan los intentos iniciales y correcciones en MODERNIZACION.md. `check`, `makemigrations --check --dry-run`, AST de 138 Python, 17 inicializadores vacíos y `git diff --check HEAD`: correctos. Las suites usaron bases nuevas del clúster aislado existente en 55432, con secretos reales y red externa bloqueados; nunca las copias históricas. El clúster iniciado para estas comprobaciones se detiene al cerrar la tarea.

Para desactivar: detener este servidor con Ctrl+C y ejecutar en la misma consola:

```bash
unset KATYSHOP303_DEV_PAYPAL_SANDBOX KATYSHOP303_DEV_SMTP_TEST
unset KATYSHOP303_DEV_STRIPE_TEST KATYSHOP303_DEV_STRIPE_WEBHOOK_SECRET
unset KATYSHOP303_DEV_DATABASE
"$KATYSHOP303_PYTHON" -B manage.py runserver 127.0.0.1:8001
```

Se vuelve a `dev` con `katyshop303_local`, correo en memoria y pagos deshabilitados. No seleccionar la base `katyshop303_migracion` para comprar. `manage.py test` con `dev` rechaza ambas copias; el procedimiento vigente siguiente usa una base temporal nueva del servidor existente en **5432** y proveedores simulados.

### Ensayo local con datos históricos

`KATYSHOP303_DEV_DATABASE` solo admite `katyshop303_local` o `katyshop303_migracion`; si no está definida se usa siempre la primera, incluso si el nombre guardado en el JSON privado era la restauración. No hace falta editar credenciales. Ejecutar desde la raíz del repositorio, en una consola local dedicada:

```powershell
$env:DJANGO_SETTINGS_MODULE = 'katyshop303.settings.dev'
$env:KATYSHOP303_DEV_DATABASE = 'katyshop303_migracion'
& 'C:\Users\Ronny\Desktop\entornos\katyshop303\Scripts\python.exe' -B manage.py migrate --plan
& 'C:\Users\Ronny\Desktop\entornos\katyshop303\Scripts\python.exe' -B manage.py runserver 127.0.0.1:8000
```

Abrir `http://127.0.0.1:8000/`. Esta opción exige PostgreSQL **18.6**, base `katyshop303_migracion`, dirección `127.0.0.1` y puerto `5432`; cada conexión Django comprueba esa identidad. Reutiliza internamente solo las credenciales locales de PostgreSQL. El correo queda en memoria, Stripe y PayPal están deshabilitados, reCAPTCHA rechaza envíos sin contactar a Google y la política CSP bloquea cargas externas automáticas del navegador. Los formularios que requieren reCAPTCHA quedan indisponibles; no se añade una vía alternativa de autenticación. No publicar este servidor ni abrir enlaces comerciales externos. Las ediciones manuales en el sitio o Admin sí pueden modificar esta copia histórica.

Tras detener el servidor con Ctrl+C, volver a la selección predeterminada con `Remove-Item Env:KATYSHOP303_DEV_DATABASE`. Reiniciar Django para cambiar de base. No ejecutar suites automatizadas contra datos históricos; `manage.py test` rechaza esa combinación y las pruebas con base siguen requiriendo `postgres_test` y su base desechable exclusiva.

Ensayo realizado el **30 de octubre de 2026**: respaldo custom PostgreSQL 15.3 leído íntegramente con `pg_restore` 18.6 y cotejado con las 27 tablas restauradas. Se aplicaron `cart.0003`, `product.0003` y `order.0005`–`0008`: 35 migraciones registradas, ninguna pendiente, 31 tablas. Se conservaron todos los valores de las columnas comerciales históricas: 12 productos, 7 categorías, 52 usuarios, 81 pedidos, 92 líneas, 2 direcciones de cuenta, 81 direcciones de pedido, 35 saldos y 18 movimientos de puntos. Inventario sumado: 5; puntos: 2164. Las cuatro tablas nuevas de pagos están vacías. No se reconstruyeron referencias de productos ni importes/puntos nuevos en pedidos antiguos.

La auditoría posterior comprobó 36 claves foráneas sin huérfanos, seis CHECK sin infracciones y cero índices inválidos/restricciones sin validar. Permanecen anomalías anteriores: 11 productos con stock nulo, una línea con importe incoherente, un pedido con diferencia entre total y subtotal menos descuento, y un pedido con diferencia entre subtotal y suma de líneas; estos últimos conteos pueden corresponder al mismo pedido. No se corrigieron ni recalcularon datos. Esta migración de esquema no certifica que todos los registros históricos sean aptos para nuevos flujos comerciales ni verifica los archivos multimedia.

Pruebas finales de esta tarea: **48 descubiertas, ejecutadas y aprobadas; 0 fallidas, 0 omitidas** (35 de aislamiento sin DB y 13 de reCAPTCHA con `settings.test`, sin crear/abrir SQLite). La migración y las consultas de conservación se verificaron en PostgreSQL 18.6 sobre la restauración expresamente autorizada. La regresión automatizada PostgreSQL no se ejecutó: no había listener en `127.0.0.1:55432`; no se inició ningún clúster/servicio ni se usó la restauración para sustituir su base de pruebas.

### reCAPTCHA v3 por entorno

| Configuración | Clave pública en `secret.json` | Clave privada en `secret.json` |
| --- | --- | --- |
| `katyshop303.settings.dev` | `RECAPTCHA_TEST_PUBLIC_KEY` | `RECAPTCHA_TEST_PRIVATE_KEY` |
| `katyshop303.settings.prod` | `RECAPTCHA_PUBLIC_KEY` | `RECAPTCHA_PRIVATE_KEY` |

En el desarrollo predeterminado, el cargador de `dev` asigna el par TEST a los nombres internos `RECAPTCHA_PUBLIC_KEY` / `RECAPTCHA_PRIVATE_KEY` usados por django-recaptcha. Ambas claves TEST son obligatorias y no vacías; no hay alternativa con claves productivas. La selección histórica usa valores sintéticos y bloquea la verificación externa. El prefijo TEST identifica las credenciales propias de desarrollo, no las claves públicas de prueba v2 de Google. `postgres_test` usa valores sintéticos; `settings.test` y los antiguos módulos operativos del clúster separado están retirados y fallan sin abrir conexiones.

En la consola privada de Google, comprobar que el par de desarrollo pertenece a la misma credencial **v3**, con `localhost` autorizado; usar ese hostname en el navegador y reiniciar el proceso Django tras cambiar claves. Esta propiedad externa no puede deducirse del formato de las claves y no se verificó accediendo a la cuenta. Google recomienda [claves distintas para desarrollo y producción](https://developers.google.com/recaptcha/docs/faq). El widget genera un token al enviar el formulario; según [Google v3](https://developers.google.com/recaptcha/docs/v3), los tokens caducan a los dos minutos y las puntuaciones pueden diferir en entornos de pruebas.

Se mantienen token obligatorio, acción (`register`, `login`, `profile`, `contact`), puntuación mínima **0.5**, hostname permitido y rechazo de errores del proveedor. Si persiste el fallo, consultar solo la categoría del registro: `invalid_token`, `expired_or_reused_token`, `provider_credentials`, `provider_error`, `action_mismatch`, `score_rejected` o `hostname_mismatch`; `verification unavailable` indica transporte o respuesta no interpretable. `provider_credentials` orienta a revisar el par en Google, pero no prueba por sí sola una mezcla de claves. Google agrupa caducidad y reutilización en `timeout-or-duplicate`; no se distinguen inventando una causa. No imprimir tokens ni respuestas completas, ni reducir automáticamente el umbral por poco tráfico.

Verificación de este ajuste (27 de octubre de 2026): **35 pruebas descubiertas y ejecutadas, 35 aprobadas, 0 fallidas, 0 omitidas por el ejecutor**: 27 de aislamiento con unittest y 8 de validación v3 sin base de datos (`manage.py test applications.user.test_captcha` con `settings.test`). Esta última usa configuración SQLite, sin crear ni abrir una base. Se importaron `dev` y `prod` en procesos separados con JSON ficticio y red bloqueada, verificando las claves del HTML y de `client.submit` en los cuatro formularios. No hubo llamadas a Google/SMTP ni lectura del JSON privado. Las regresiones con base de datos de autenticación/registro no se ejecutaron: el puerto del clúster aislado `127.0.0.1:55432` estaba cerrado; no se inició ni modificó ningún servicio/base existente. No se certifica PostgreSQL ni el registro real con Google en esta entrega.

### Pruebas PostgreSQL en el único servidor local: 5432

**Instrucciones vigentes, sustituyen definitivamente el procedimiento F-04.** No iniciar el clúster antiguo, crear otro ni usar su autenticación. Los registros de lo ejecutado antes se conservan como historia en este README y en MODERNIZACION.md.

El ejecutor de Django usa `postgres` exclusivamente como base de mantenimiento y crea **test_katyshop303 desde template0**, nunca un clon comercial. Solo después de registrar OID y marca aleatoria de esta ejecución habilita `pg_trgm` y aplica migraciones sobre esa base nueva. Verifica versión **18.6**, IP **127.0.0.1**, puerto **5432**, destino efectivo y rol. El borrado solo admite la misma base, OID y marca. Se rechazan bases preexistentes, nombres inesperados o protegidos, templates comerciales, mirrors, alias adicionales, `--keepdb` y paralelismo. `katyshop303_local` y `katyshop303_migracion` no son destinos del ejecutor.

El cargador consume internamente `USER`/`PASSWORD` de la configuración PostgreSQL local existente, sin imprimirlos ni modificarlos; no utiliza archivos de autenticación externos al proyecto. Si el rol carece de CREATEDB o acceso necesario, la suite se detiene y se informa: no modifica roles/permisos/servicios. Si queda una base de pruebas tras una interrupción, no borrarla ni reutilizarla a ciegas: el ejecutor falla antes de sobrescribirla. No ejecutar suites simultáneas ni cambiar a otra base para eludir una protección.

En **Git Bash**, desde una consola dedicada:

```bash
cd '/c/Users/Ronny/Desktop/Django projects/katyshop303'
KATYSHOP303_PYTHON='/c/Users/Ronny/Desktop/entornos/katyshop303/Scripts/python.exe'
"$KATYSHOP303_PYTHON" -B -c 'import sys,django; print(sys.executable); print(sys.version); print(sys.prefix); print(django.get_version())'
export DJANGO_SETTINGS_MODULE=katyshop303.settings.postgres_test
export KATYSHOP303_PG_HOST=127.0.0.1
export KATYSHOP303_PG_PORT=5432
export KATYSHOP303_PG_DATABASE=postgres
export KATYSHOP303_PG_TEST_DATABASE=test_katyshop303
unset KATYSHOP303_PG_USER
unset KATYSHOP303_DEV_PAYPAL_SANDBOX KATYSHOP303_DEV_SMTP_TEST
"$KATYSHOP303_PYTHON" -B manage.py check
"$KATYSHOP303_PYTHON" -B manage.py makemigrations --check --dry-run
"$KATYSHOP303_PYTHON" -B manage.py test applications.user.tests applications.user.test_captcha applications.order.tests applications.home.tests applications.product.tests applications.cart.tests applications.points.tests tests_postgres --noinput -v 1
"$KATYSHOP303_PYTHON" -B -m unittest discover -s tests_isolation -v
# Solo después de terminar la suite Django y eliminar su base:
"$KATYSHOP303_PYTHON" -B -m unittest tests_postgres.runner_safety_checks -v
git diff --check HEAD
```

`postgres_test` solo admite por manage.py `test`, `check` y `makemigrations --check --dry-run`. No lanzar `migrate`, `flush`, servidor ni shell con la base de mantenimiento. Las migraciones de pruebas las dirige Django dentro del ejecutor sobre la base temporal. Al finalizar se elimina únicamente su temporal; **no se detiene el servidor PostgreSQL existente**. Para volver a la tienda usar otra consola con `DJANGO_SETTINGS_MODULE=katyshop303.settings.dev` y los flags comerciales de la sección anterior.

Registro de validación de la corrección administrativa y del cambio a un único servidor (**31 de octubre de 2026**); la regresión nueva figura al final:

| Bloque | Descubiertas | Ejecutadas | Aprobadas | Fallidas | Errores | Omitidas |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Suite Django PostgreSQL 18.6 en 5432 | 346 | 346 | 346 | 0 | 0 | 0 |
| Focalizada correo/tarjetas, incluida en la anterior | 18 | 18 | 18 | 0 | 0 | 0 |
| Aislamiento sin DB (50 en discovery + una focalizada nueva) | 51 | 51 | 51 | 0 | 0 | 0 |
| Seguridad del ejecutor, en 5432 | 9 | 9 | 9 | 0 | 0 | 0 |

Total sin duplicar subconjuntos: **406 descubiertas/ejecutadas/aprobadas, cero fallidas, errores y omitidas**. Se actualizaron las dos expectativas de tarjetas para exigir enlace nativo `stretched-link`, un único enlace, POST de carrito fuera del enlace y ausencia del botón redundante; se conserva la prueba real de POST/CSRF/carrito. No se cambió el diseño. `check`, comprobación de migraciones, AST de 140 Python, 17 inicializadores vacíos y `git diff --check HEAD`: correctos. Los pagos y SMTP fueron simulados; la recepción real del par de avisos corregido queda pendiente de la compra manual nueva elegida por el propietario. La notificación del pedido 14299 permanece sin intervenir.

## Interacción de tarjetas de productos

Inicio, catálogo, resultados de búsqueda y categorías comparten `templates/includes/product-card.html`. El título es un enlace semántico con `stretched-link` de Bootstrap que cubre la tarjeta; se retiró la acción redundante «Ver producto» / «View product». El botón de carrito conserva su POST con CSRF y queda sobre el enlace mediante CSS. El foco de teclado señala la tarjeta y el botón conserva su foco independiente. Se mantienen imágenes, precios, disponibilidad, estilos responsive y transiciones; la tarjeta destacada del hero ya era un enlace completo. Las filas del carrito y minicarrito conservan sus controles específicos.

Verificación del ajuste (30 de octubre de 2026): **4 pruebas temporales de plantillas descubiertas, ejecutadas y aprobadas; 0 fallidas y 0 omitidas**. Cubren ambos idiomas, cuatro estados de stock, enlace al slug correcto, formulario de carrito y render de las cuatro secciones con datos ficticios. Se bloquearon conexiones salientes y apertura de bases. `settings.test` configura SQLite, pero no se creó ni abrió ninguna base; no se certifica PostgreSQL ni una operación comercial de carrito. `git diff --check HEAD` correcto.

La comprobación visual/interactiva quedó pendiente: el navegador de la app agotó la conexión a la vista previa y después bloqueó las acciones por su política de navegación al quedar en una página interna de error. El servidor temporal llegó a responder HTTP 200 desde PowerShell, pero eso no verifica clics en imagen/título/precio/espacio vacío, Tab/Enter, foco efectivo, carrito independiente en navegador, tamaños de escritorio/móvil ni tacto. No se cambiaron protecciones del navegador para continuar. No se ejecutaron suites con base ni se usó `katyshop303_local` o `katyshop303_migracion`.

## Validación del cierre

| Bloque F-16 | Descubiertas | Ejecutadas | Aprobadas | Fallidas / errores | Omitidas |
| --- | ---: | ---: | ---: | ---: | ---: |
| Regresión Django PostgreSQL 18.6 | 323 | 323 | 323 | 0 | 0 |
| Específicas F-16, incluidas en la global | 12 | 12 | 12 | 0 | 0 |
| Aislamiento, sin base de datos | 20 | 20 | 20 | 0 | 0 |
| Seguridad del ejecutor PostgreSQL | 4 | 4 | 4 | 0 | 0 |

No se suman los subconjuntos como pruebas independientes. Se aplicaron todas las migraciones sobre bases desechables nuevas; Django no detectó cambios de modelos sin migración. `check`, sintaxis de 127 Python y diez JavaScript propios, 15 inicializadores propios vacíos y `git diff --check HEAD`: correctos.

`check --deploy` sobre `postgres_test` produce deliberadamente `mail.E001` por locmem y cuatro advertencias HTTPS/cookies/HSTS del entorno HTTP local. La comprobación de `prod` con secretos exclusivamente sintéticos dio cero problemas, sin conexión a su base ni a SMTP; no certifica TLS, proxy, servidor o configuración privada real.

F-16 corrigió tres defectos reproducidos previamente en PostgreSQL: recálculo del carrito al editar precios desde Admin; validación del nombre del destinatario frente a los 60 caracteres de la dirección histórica; tracking que sobrescribía estados de pedido. Se conservan modelos, migraciones históricas, reglas de puntos y snapshots de pedidos. Las pruebas incluyen rollback de producto/carrito y conservación de estados al registrar tracking.

## Límites conocidos y trabajo posterior

- Stripe y PayPal se prueban automáticamente con respuestas simuladas. Hubo compras ficticias PayPal Sandbox en una fase anterior, pero no certifican la matriz externa completa ni producción. Stripe Test Mode, webhook real, duplicados externos y primer pago Live siguen pendientes de autorización y validación en su entorno.
- SMTP/reCAPTCHA reales, recepción/spam/rebotes, dominios, cuotas y política de cuenta no se certifican con locmem o mocks. Se conservan los nombres originales privados de claves y la configuración SMTP/STARTTLS, con timeout.
- `Sent` representa aceptación por el backend para los avisos del pedido; no garantiza entrega al buzón. Una recepción parcial o una interrupción exige verificar ambos destinatarios antes de reenviar. No se promete entrega exactamente una vez.
- Las respuestas de cuenta son neutrales; persisten diferencias temporales y no hay limitación general de abuso por IP. El esquema histórico conserva ciertas restricciones incompletas; los flujos comerciales rechazan datos incoherentes y requieren revisión de anomalías históricas antes de una migración real.
- La página de puntos describe acreditación tras pago y envío; el código acredita al confirmar el pago. La propietaria debe decidir qué regla prevalece antes de cambiar texto o comportamiento. También debe acordar conciliación y compensación de cobros adicionales en `Review`.
- La revisión visual previa cubrió ambos idiomas y cinco anchos; F-16 añadió comprobaciones representativas locales. La emulación efectiva de movimiento reducido, lectores de pantalla, dispositivos físicos y presentación de 403/500 siguen sin certificación integral. Son límites de validación, no una declaración de conformidad WCAG.
- Se ensayó la migración del respaldo histórico PostgreSQL 15.3 restaurado localmente a PostgreSQL 18.6, dentro del alcance anterior. La anonimización, IIS/WSGI/ASGI, TLS, estáticos/media, una restauración independiente de reversión y el despliegue siguen pendientes. No se accedió al VPS ni se modificó producción.

La modernización para portafolio está concluida dentro de la validación local descrita. La aprobación independiente de la entrega y cualquier puesta en producción son pasos separados.

## Confirmación de pagos y preparación Stripe Test (2 de noviembre de 2026)

**Estado vigente de Stripe (auditoría del 2 de noviembre de 2026): implementación técnicamente auditada mediante simulaciones, sin validación contra el proveedor.** No hay acceso autorizado a la cuenta de la propietaria; solo existen credenciales de producción privadas. No se solicitan claves Test, no se instala Stripe CLI, no se autentica ni se consultan credenciales Live. Stripe Live permanece bloqueado fuera de producción y la activación local Test existente queda apagada durante esta auditoría. Las comprobaciones privadas narradas en fases anteriores son registros históricos; no se repitieron.

El indicador original tenía keyframes válidos. Su regla `prefers-reduced-motion: reduce` establece `animation: none`, y el estilo compartido reduce la duración a `.01ms !important`. El navegador disponible declaró esa preferencia y mostró `animationName=none`, duración `1e-05s`, ancho 40px. Esa es la causa de inmovilidad comprobada en ese entorno. Además, el retorno anterior enviaba inmediatamente un formulario mediante navegación y el resultado Pending mostraba un reloj estático sin consultar cambios posteriores. La posible congelación adicional durante la navegación no quedó medida.

Ahora PayPal usa un POST con `fetch`, CSRF e idempotencia del servidor, manteniendo visible la página; Stripe reutiliza el mismo componente y controlador. El mensaje es «Estamos confirmando tu pago» y «Por favor, esperá mientras verificamos tu transacción. No actualicés la página ni intentés realizar otro pago», con equivalente inglés, `role=status` y `aria-live`. La rotación CSS queda activa con movimiento normal y se conserva un indicador estático con texto cuando se solicita movimiento reducido.

`GET /payment/<UUID>/status/` requiere sesión y propiedad del pedido, no usa proveedores ni escribe registros y responde sin caché. Solo presenta evidencia persistida. Consulta cada cinco segundos, sin solapamientos, hasta 18 lecturas automáticas o 90 segundos; cada lectura tiene timeout de ocho segundos. Después muestra el aviso de demora y permite «Consultar nuevamente el estado», que únicamente hace GET. Tres errores consecutivos detienen las consultas automáticas; el error inicial habilita la recuperación sin enviar una captura. Una respuesta terminal navega al resultado del intento. Se distinguen Pending, Paid confirmado, Failed, Cancelled, Review, Expired, Refunded e intento sustituido; Shipped conserva la confirmación del pago.

La captura PayPal tiene timeout de cliente de 45 segundos y no se reenvía automáticamente ante incertidumbre. La marca de sesión evita el envío automático tras recargar; el bloqueo PostgreSQL, `PayPal-Request-Id` estable y el registro persistente `paypal_capture_started` protegen también otras pestañas y navegadores sin almacenamiento. Un POST repetido puede leer y conciliar la misma orden remota, pero no vuelve a capturar si ya existe esa marca. Una caída entre guardar la marca y llegar al proveedor exige conciliación operativa: no se elimina la marca para intentar de nuevo a ciegas. La consulta GET no concilia PayPal remoto; un Pending del proveedor requiere evidencia posterior por el flujo existente o revisión. La página de reintento rechaza crear otro intento mientras haya una identidad externa Pending, incluso si la caducidad local ya venció. El botón de consultar no crea órdenes ni reintenta cobros.

Stripe conserva Checkout alojado, centavos y descuento calculados por el backend, metadata y claves estables por intento. Su retorno solo muestra el estado. El webhook verifica firma SDK sobre el cuerpo original, entorno, sesión/intento/pedido, importe/moneda y evento compatible; en dev exige también `livemode=false` explícito en la sesión y un pedido nuevo del comprador autorizado. El servicio transaccional existente aplica stock, puntos y notificación una sola vez; un fallo transitorio revierte y permite reentregar el evento. Se mantiene la evidencia Snapshot firmada; no se incorpora consulta remota por GET ni se cambia el tratamiento de Review. Los controles locales verifican PostgreSQL 18.6 / `katyshop303_local` / 127.0.0.1:5432 antes de las llamadas; `katyshop303_migracion` queda excluida.

### Auditoría Stripe sin credenciales ni solicitudes al proveedor

En esa auditoría se verificaron **stripe-python 16.0.0**, Python **3.14.9**, Django **6.1.2** y los métodos `StripeClient.v1.coupons.create`, `v1.checkout.sessions.create` y `Webhook.construct_event`. El transporte en memoria confirmó que el SDK enviaba **2026-09-30.endive** por defecto. La aplicación ahora fija esa misma versión de API de forma explícita. La versión del endpoint webhook se comprueba por separado en la cuenta. [Versionado oficial de Stripe](https://docs.stripe.com/sdks/versioning)

| Requisito y documentación oficial | Evidencia local / resultado |
| --- | --- |
| [Checkout](https://docs.stripe.com/payments/checkout) y [creación de Sessions](https://docs.stripe.com/api/checkout/sessions/create) | Checkout alojado, `mode=payment`, solo `card`; importes ORM, cantidades, USD y descuento calculados en servidor. Respuesta cotejada con pedido/intento, importe y entorno antes de devolver URL. |
| [Idempotencia](https://docs.stripe.com/api/idempotent_requests) | Claves distintas y estables por UUID para cupón/sesión; líneas ordenadas por PK. Incertidumbre registrada sin datos sensibles; después de 24 horas se exige conciliación. |
| [Webhooks](https://docs.stripe.com/webhooks) | Firma SDK sobre bytes originales, secreto sintético en pruebas, modo Test/Live, metadata y sesión; 400 ante firma inválida, 503 reintentable ante fallo temporal. Duplicados/concurrencia y eventos tardíos ejercitan PostgreSQL real. |
| [Fulfillment](https://docs.stripe.com/checkout/fulfillment.md?ui=full-page) | Solo `payment_status=paid` confirma. `completed` impago queda pendiente; éxito/fallo asíncronos y expiración están cubiertos defensivamente. Se conserva el servicio transaccional común a PayPal. |
| [Pruebas automatizadas](https://docs.stripe.com/automated-testing) | Respuestas simuladas, serialización real SDK sin HTTP y eventos firmados localmente. No acredita una integración externa de extremo a extremo. |
| [Claves y entornos](https://docs.stripe.com/keys) | Suites sin claves de proveedores; transporte Stripe aislado, correo en memoria. Live prohibido en desarrollo. No se accedió a claves reales. |

**Correcciones comprobadas:** (1) `order_items.all()` no fijaba orden; una precarga inversa cambiaba los parámetros del mismo reintento: ahora se ordenan por PK. (2) una respuesta de creación con metadata, referencia, modo u objeto ajenos podía devolver URL si el importe coincidía: ahora se rechaza y conserva la identidad recibida en el diario. Las pruebas nuevas fallaron antes de ambas correcciones. No se atribuyen a un fallo observado en Stripe real. Se completaron dos fixtures antiguos con los campos documentados; se conservaron sus aserciones. La guía anterior de activación/CLI se sustituyó por este alcance y el checklist futuro.

El pago confirmado cambia intento a Paid y pedido a On hold, descuenta stock y puntos canjeados, acredita puntos, actualiza carrito y registra un único aviso de pedido tras commit. Se verifican las plantillas reales de comprador/administrador con locmem; el aviso existente de stock bajo también se conserva. Una falla SMTP deja evidencia Failed sin deshacer el pago ni reenviar automáticamente. Reenviar exige comprobar entrega; locmem no acredita recepción Gmail.

**Límites:** se usa el snapshot firmado del webhook y el snapshot local, sin recuperar Session/line_items por API como en la receta oficial de fulfillment. Eso evita introducir llamadas adicionales, pero deja pendiente contrastar el estado remoto y la configuración real. Sin reserva de inventario, un cobro tardío sin stock/puntos o un cobro adicional se conserva en Review para conciliación; no se promete impedir todo cobro remoto duplicado ni reembolso automático. Precios finales, moneda, descuentos y métodos efectivos requieren comprobación autorizada; los mínimos de cobro dependen de la moneda de liquidación de la cuenta ([monedas Stripe](https://docs.stripe.com/currencies)).

### Checklist pendiente antes de activar Stripe

Solo con acceso y autorización futuros de la propietaria:

1. Verificar credenciales activas, cuenta/modo y permisos de Checkout/cupones; no usar Live desde localhost.
2. Comprobar versión efectiva de API y versión Snapshot del endpoint; contrastarlas con el contrato probado `2026-09-30.endive`.
3. Verificar endpoint HTTPS `/webhook-stripe/`, secreto de firma correspondiente y suscripciones a `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `checkout.session.async_payment_failed` y `checkout.session.expired`.
4. Confirmar que la cuenta admite tarjeta/USD, descuentos y sus límites; no habilitar métodos asíncronos adicionales sin ampliar la validación externa.
5. Realizar una compra de prueba expresamente autorizada y verificar recepción real de eventos, asociación/importe, Paid/On hold, stock, puntos, carrito, ambos avisos y reentrega sin efectos duplicados. Probar también rechazo y cancelación sin otro cobro.

Ninguno de estos pasos externos se realizó en esta tarea. No se solicita resolverlos para completar la auditoría técnica actual. El detalle, archivos y regresión vigente están en `docs/MODERNIZACION.md`, sección «Auditoría Stripe sin acceso a la cuenta».

### Regresión anterior: confirmación de pagos

| Bloque | Descubiertas | Ejecutadas | Aprobadas | Fallidas | Errores | Omitidas |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Global Django PostgreSQL 18.6:5432 (118.173 s) | 357 | 357 | 357 | 0 | 0 | 0 |
| Aislamiento sin DB (31.847 s) | 56 | 56 | 56 | 0 | 0 | 0 |
| Seguridad del ejecutor PostgreSQL (4.517 s) | 9 | 9 | 9 | 0 | 0 | 0 |
| Controlador JavaScript, Node con DOM/red/reloj sintéticos | 10 | 10 | 10 | 0 | 0 | 0 |

Total **432 descubiertas, ejecutadas y aprobadas; cero fallidas, errores y omitidas**. La focalizada previa pasó 103/103 y está contenida en la global. El primer lanzamiento restringido falló al abrir TCP local **antes de descubrir/ejecutar pruebas**; se repitió con el permiso de acceso local autorizado. Se usó únicamente `postgres_test`, mantenimiento `postgres`, temporal nueva `test_katyshop303` desde template0, proveedores sintéticos y SMTP simulado; no SQLite ni datos comerciales. `check` pasó y `makemigrations --check --dry-run` no detectó cambios.

Las dos pruebas antiguas del retorno se ajustaron a la nueva carga del controlador y al mensaje solicitado; la de reinicio de una sesión vencida ahora exige conciliación y ausencia de una nueva sesión, reforzando la protección. Se conservaron las demás aserciones comerciales. Las nuevas pruebas comprueban propietario, GET sin escrituras ni proveedor, estados, recarga, firma/entorno, CSRF, captura incierta no repetida y los dos sobres de correo Stripe; Node verifica límites, timeout, doble envío, recarga, back/forward y recuperación.

Se abrió una vista sintética real en el navegador de la app (sin DB, credenciales ni pagos) y se comprobó la pantalla española de escritorio con movimiento reducido. La rotación con movimiento normal y móvil quedan **pendientes**: el navegador de la app usa movimiento reducido y, al intentar contrastar en Chrome, el control se detuvo porque no pudo determinar su URL con seguridad. No se cambiaron esas protecciones. Los timeouts iniciales de localhost se resolvieron ejecutando únicamente la vista sintética fuera del sandbox. Esto no certifica una compra Stripe Test, webhook externo o recepción Gmail: los tres siguen pendientes manuales.

No se hicieron compras, SMTP real, acceso al VPS/producción, cambios de modelos/migraciones, tarjetas de productos, dependencias, servicios, commits ni push. El ZIP único `../katyshop303_revision.zip` incluye todo el delta pendiente desde HEAD, cambios previos, AGENTS.md y MODERNIZACION.md, con manifiesto, CRC y SHA-256 verificados antes de sustituirlo.

### Regresión vigente: auditoría Stripe sin credenciales (2 de noviembre de 2026)

| Bloque | Descubiertas | Ejecutadas | Aprobadas | Fallidas | Errores | Omitidas |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Django global, PostgreSQL 18.6 / 127.0.0.1:5432 (118.569 s) | 364 | 364 | 364 | 0 | 0 | 0 |
| Aislamiento, sin DB (32.006 s) | 56 | 56 | 56 | 0 | 0 | 0 |
| Seguridad del ejecutor PostgreSQL (4.396 s) | 9 | 9 | 9 | 0 | 0 | 0 |
| JavaScript, Node con DOM/fetch/reloj sintéticos | 10 | 10 | 10 | 0 | 0 | 0 |
| **Total sin duplicar focalizadas** | **439** | **439** | **439** | **0** | **0** | **0** |

Las 50 focalizadas Stripe pasaron y son subconjunto de la global. Se agregaron siete pruebas; la reproducción definitiva anterior a corregir el código dio cinco métodos aprobados y dos fallidos (nueve aserciones/subcasos), demostrando los dos defectos descritos. Un primer intento restringido no pudo abrir el socket PostgreSQL local y no descubrió ni ejecutó pruebas; se repitió con acceso local autorizado y un wrapper temporal que bloquea sockets/DNS externos. Cada ejecución con DB creó su temporal nueva desde template0 y el ejecutor retiró exclusivamente la que le pertenecía. No se usaron SQLite, datos comerciales, claves reales Stripe, SMTP real ni CLI. La validación externa de Stripe continúa pendiente.

`check`: cero problemas; `makemigrations --check --dry-run`: sin cambios; AST de 143 Python válido, 17 inicializadores propios vacíos y `git diff --check HEAD` correcto. El único ZIP externo contiene el delta completo, AGENTS.md y MODERNIZACION.md con manifiesto, CRC32 y SHA-256; las exclusiones de seguridad no omiten código necesario. No hubo commits ni push. Mensaje sugerido: `fix: validar asociación de Stripe y estabilizar reintentos de Checkout`.

## Preparación final para despliegue (2 de noviembre de 2026)

La aplicación pasa la preparación local pertinente con Python 3.14.9, Django 6.1.2 y PostgreSQL 18.6. `pip check` no detecta dependencias rotas y las ocho dependencias directas siguen fijadas. **Esto permite pasar al ensayo autorizado del servidor, no autoriza ni certifica el corte productivo.** No se repitieron las auditorías comerciales aprobadas ni compras; las 439 pruebas de la fase anterior conservan su fecha y alcance.

Se demostró un defecto nuevo: `STATICFILES_DIRS=[BASE_DIR/'static']` encontraba primero copias heredadas de `static/admin`, distintas del Django instalado, y publicaba también CKEditor retirado. En prod se recogen ahora únicamente los namespaces propios `css`, `img` y `js`; los finders de aplicaciones aportan Admin y ProseMirror actuales. No se borraron archivos ni se tocaron tarjetas o reglas comerciales. En el despliegue se debe generar **staticfiles nuevo y vacío por release**, mapear `/static/` allí y evitar servir directamente `static/` o reutilizar una colección antigua con archivos sobrantes. MEDIA_ROOT no se limpia ni forma parte de collectstatic ([despliegue de estáticos Django](https://docs.djangoproject.com/en/6.1/howto/static-files/deployment/)).

| Clasificación | Pendiente real |
| --- | --- |
| Bloqueante para el corte | Inspección autorizada de IIS y del servidor WSGI o ASGI en el entorno productivo con Python 3.15.2, rutas/ACL, HTTPS/proxy, mapa estáticos/media y arranque/reinicio. La versión del servidor del VPS queda pendiente de comprobar. |
| Bloqueante para el corte | Respaldo final reciente de base y media, restauración verificada, control de pagos en tránsito, aceptación de anomalías históricas y reversión ensayada. **Ni katyshop303_local con compras ficticias ni el respaldo de octubre son la base del corte definitivo.** |
| Validación externa | PayPal Live, Stripe de la propietaria, SMTP/reCAPTCHA productivos, DNS/certificado y recepción real de eventos/avisos. PayPal Sandbox aprobado no certifica Live. La configuración productiva prevista conserva PayPal y Stripe Live; la activación efectiva de ambos se realizará en el despliegue autorizado, sin exigir claves Stripe Test. |
| Observación no bloqueante por sí sola | Inventario NULL histórico con regla existente, observaciones visuales residuales y ausencia de recuperación automática de Session cuando se mantiene el contrato de pago actual. No se reabren defectos resueltos. |

Los callables WSGI/ASGI arrancaron con **configuración productiva sintética**, sin conectarse a servicios. El operador debe fijar `DJANGO_SETTINGS_MODULE=katyshop303.settings.prod`, PYTHONPATH/entorno y directorio de trabajo raíz de la release: el default heredado de los entrypoints no selecciona prod y `secret.json` se busca respecto al directorio de trabajo. No se inspeccionó web.config privado ni se inventó un archivo IIS. [Microsoft advierte que WFastCGI no se mantiene](https://learn.microsoft.com/en-us/visualstudio/python/configure-web-apps-for-iis-windows?view=visualstudio); si el VPS lo usa, queda pendiente resolver y probar ese componente, sin instalarlo como solución aquí.

Se conservaron DEBUG=False, dominio permitido `katyshop303.com`, redirección HTTPS, cookies Secure/SameSite=Lax y HSTS. Same-origin CSRF pasa y origen ajeno se rechaza; no hace falta agregar CSRF_TRUSTED_ORIGINS para el mismo origen. `www`, subdominios, HSTS/preload y detección HTTPS detrás de proxy se deciden al conocer el servidor; no se confía ciegamente en X-Forwarded-Proto.

**Stripe y fulfillment:** la guía recupera Session con line_items; el [handler Snapshot oficial](https://docs.stripe.com/webhooks#snapshot-event-handler) también permite consumir data.object autenticado. La evaluación para KatyShop303 no encuentra una corrección de pagos necesaria por esa diferencia: productos/cantidades/descuento son del backend, el Admin no altera líneas del pedido, no hay ajustes de cantidad/promociones/impuestos dinámicos y se cotejan firma, identidades, monto, moneda y paid. Es una conclusión técnica condicionada a conservar ese contrato, no validación externa ni cumplimiento literal de la receta. Si se permiten cambios remotos de líneas, Payment Links o precios dinámicos, revisar el contrato e incorporar recuperación/paginación antes de habilitarlos. No se agregaron llamadas remotas ni infraestructura.

Procedimiento futuro, **sin ejecutar ahora**:

1. Autorizar inspección y fijar responsables, topología, ventana, umbrales de aceptación y reversión. Preparar release completa y entorno exclusivo; el ZIP de auditoría es un delta, no un instalador completo.
2. Ensayar con respaldo reciente autorizado en un destino separado y protegido. No reutilizar las bases locales ni exportar datos personales al equipo de desarrollo.
3. Cerrar nuevas compras/escrituras de web, Admin y tareas; conciliar pagos/sesiones en tránsito y planificar reentregas. Mantener el sitio viejo recuperable.
4. Obtener dump final reciente de la base original y copia coordinada de media, configuraciones y release anterior; verificar hashes, permisos y restaurabilidad en almacenamiento privado.
5. Restaurar con herramientas 18.6 en la base final nueva autorizada, con roles/extensiones/encoding/collation revisados; aplicar migraciones reales, sin fake ni saneamiento comercial implícito.
6. Comparar datos, importes, secuencias, constraints y hashes/rutas de media antes/después. Registrar anomalías existentes y aprobar su tratamiento; cualquier diferencia nueva no explicada bloquea abrir la tienda.
7. Configurar IIS/TLS, secreto privado y proveedores inicialmente deshabilitados; collectstatic en destino nuevo. Ejecutar check --deploy, migrate --check y pruebas de humo controladas antes de abrir escrituras. Activar cada proveedor solo con validación y autorización separadas.
8. Aceptar el corte o revertir la pareja código/configuración/base y mapa media/estáticos. Si hubo escrituras o cobros nuevos, cerrar de nuevo y conciliar primero: volver ciegamente al dump anterior perdería operaciones. No usar migraciones inversas para borrar registros de pagos.

El procedimiento detallado, comandos con parámetros pendientes y matriz de integridad/reversión se encuentran en MODERNIZACION.md. Las anomalías del respaldo de octubre —11 stocks NULL, una línea con importe incoherente y dos comprobaciones de totales de pedidos, posiblemente solapadas— se conservan; no se volvieron a consultar ni modificar registros comerciales.

| Comprobaciones de esta fase | Descubiertas | Ejecutadas | Aprobadas | Fallidas | Errores | Omitidas |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Aislamiento, incluidas 2 nuevas de producción | 58 | 58 | 58 | 0 | 0 | 0 |
| PostgreSQL: grafo/migraciones/constraints y Admin | 3 | 3 | 3 | 0 | 0 | 0 |
| **Total pertinente, sin repetir subconjuntos** | **61** | **61** | **61** | **0** | **0** | **0** |

El check --deploy de prod pasó con secretos sintéticos y red/DB bloqueadas; collectstatic real sobre un temporal autorizado cotejó bytes de todos los recursos propios y Admin instalado y excluyó CKEditor. PostgreSQL usó exclusivamente 127.0.0.1:5432 y test_katyshop303 nueva desde template0, retirada por su ejecutor; tras aplicar migraciones el grafo quedó con plan vacío y makemigrations --check --dry-run no detectó cambios. No se usó SQLite ni las bases comerciales. El defecto estático falló antes de la corrección; un intento intermedio de colección encontró permisos del temporal del sandbox y se repitió en una ubicación autorizada. La regresión comercial global anterior no se declara ejecutada de nuevo.

Se cotejaron las ocho versiones instaladas con requirements.txt; AST de 144 Python válido, 17 inicializadores propios vacíos y git diff --check HEAD correcto. El ZIP único conserva todo el delta desde HEAD con manifiesto, CRC32 y SHA-256; no es una release completa ni respaldo de media/base. Mensaje sugerido, sin commit ni push: `fix: preparar estáticos de producción y documentar despliegue y reversión`.

## Stripe Live definitivo en producción (2 de noviembre de 2026)

**El código actual ya admite PayPal y Stripe Live juntos. No fue necesario modificar settings.prod, el cargador, formularios, clientes ni webhook en esta fase.** Se añadieron pruebas de configuración y se precisó la documentación; no se debilitaron controles. No se exige acceso al Dashboard ni credenciales Test para arrancar la aplicación productiva. Los datos reales de la cuenta/endpoint siguen pendientes de comprobación externa, sin realizarla aquí.

Variables del proceso de KatyShop303 que deberán configurarse en el VPS durante el despliegue autorizado:

```text
DJANGO_SETTINGS_MODULE=katyshop303.settings.prod
KATYSHOP303_PAYPAL_ENVIRONMENT=live
KATYSHOP303_STRIPE_ENVIRONMENT=live
KATYSHOP303_STRIPE_LIVE_ENABLED=1
```

Mantener el entorno/PYTHONPATH y directorio de trabajo de la release verificados según el runbook. KATYSHOP303_ALLOW_PRODUCTION_COMMANDS=1 solo habilita los comandos administrativos autorizados de manage.py; no sustituye estos selectores ni es requisito del proceso web. No configurar flags locales DEV/Sandbox para activar producción.

En el despliegue autorizado, iniciar o reiniciar únicamente el proceso de KatyShop303 después de definir las variables: flags y alias se resuelven al cargar la configuración. No se cambió ningún proceso ahora.

Las credenciales continúan en el `secret.json` privado de la instalación, sin copiarlas a variables nuevas, código o ZIP:

| Nombre existente en JSON | Nombre resuelto en memoria con el selector live |
| --- | --- |
| STRIPE_PRIVATE_KEY | STRIPE_LIVE_PRIVATE_KEY |
| STRIPE_ENDPOINT_SECRET | STRIPE_LIVE_ENDPOINT_SECRET |

El cliente consume la clave privada Live y el webhook el secreto de firma a través de esos alias. No es necesario renombrar ni duplicar las claves existentes. Si ambos nombres de una credencial ya existen con valores distintos, el cargador rechaza el conflicto deliberadamente. La clave privada debe corresponder a Live (`sk_live_` o `rk_live_`); el secreto `whsec_` debe pertenecer al endpoint Live correcto. Aquí solo se verificó la resolución con valores sintéticos, no su validez real. PayPal conserva sus nombres actuales PAYPAL_CLIENT_ID, PAYPAL_CLIENT_SECRET y PAYPAL_LIVE_MERCHANT_ID; no se modificó su integración.

El checkout ofrece las opciones internas `Paypal` y `Stripe` (tarjeta) cuando ambos proveedores están completos, los dos indicadores Stripe están activos y la conexión efectiva es una PostgreSQL productiva. El rechazo de bases de pruebas o de un gate Live apagado es una protección, no una exigencia de claves Test. Dev y postgres_test siguen rechazando seleccionar Live; en las pruebas de producción solo se usan configuraciones y secretos ficticios con transportes/red bloqueados.

**Endpoint productivo existente:** `https://katyshop303.com/webhook-stripe/`, POST, barra final. No se creó otra ruta. El responsable con acceso autorizado a Stripe debe comprobar en su cuenta Live:

- Que el endpoint entrega exactamente a esa URL, con HTTPS válido y sin redirección/login; IIS/proxy debe preservar el cuerpo y Stripe-Signature.
- Que STRIPE_ENDPOINT_SECRET corresponde a ese endpoint Live; el prefijo por sí solo no acredita cuenta/entorno.
- Formato Snapshot y versión efectiva de API compatible con los campos utilizados. El cliente de stripe-python 16.1.0 envía `2026-09-30.endive`. La versión que usa el endpoint se comprueba por separado en la cuenta.
- Suscripción a checkout.session.completed, checkout.session.async_payment_succeeded, checkout.session.async_payment_failed y checkout.session.expired; se mantiene el pago por tarjeta.
- Permisos de la clave para Sessions/cupones y recepción/reintentos efectivos. Confirmar una operación real solo mediante autorización futura separada; no se hizo ni se propone ejecutarla en esta fase.

La falta actual de acceso al Dashboard deja esas comprobaciones pendientes; **no elimina Stripe del checkout productivo previsto ni introduce claves Test como requisito**. Se conservan firma oficial del cuerpo original, modo, identidades, importe/USD, paid, idempotencia, Review y transacción compartida de inventario/puntos/carrito/avisos. La activación efectiva queda reservada al despliegue autorizado.

| Regresión de esta fase | Descubiertas | Ejecutadas | Aprobadas | Fallidas | Errores | Omitidas |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Stripe PostgreSQL 18.6:5432, incluidas 6 nuevas (16.398 s) | 56 | 56 | 56 | 0 | 0 | 0 |
| Aislamiento, incluida nueva carga productiva con alias (41.088 s) | 59 | 59 | 59 | 0 | 0 | 0 |
| **Total sin duplicar focalizadas** | **115** | **115** | **115** | **0** | **0** | **0** |

La nueva carga real de prod se verificó con JSON sintético y sin ORM/red; las pruebas PostgreSQL modelan el contrato productivo sin cambiar settings/DB efectivos del ejecutor. El checkout real muestra ambos radios; la creación simulada usa el alias Live y el webhook firmado ficticio confirma Paid/On hold una sola vez con inventario, puntos y avisos. Firmas/entornos incorrectos se rechazan e importe/moneda incorrectos van a Review. No se usó SQLite, proveedores, SMTP real ni datos comerciales. Se conservaron todos los cambios anteriores y el ZIP único con manifiesto, CRC32 y SHA-256; no hubo commit ni push. Mensaje sugerido: `test: verificar Stripe Live y PayPal en el checkout productivo`.

Verificación estática final: 146 Python con AST válido, 17 inicializadores propios vacíos y git diff --check HEAD correcto. No se excluye código necesario del delta por seguridad.

### Reembolsos PayPal
En Admin → Orders → PayPal refunds: importe restante para devolución total o menor para parcial, motivo y unidades realmente devueltas/no enviadas a reponer. La transacción y pedido originales se conservan. Las notificaciones de devolución se verifican con la API REST, incluso para operaciones hechas en el dashboard de PayPal; éstas no reponen inventario sin instrucciones del administrador. Confirmación proporcional de puntos por total acumulado; la parte de puntos ganados ya gastada queda registrada como no recuperada, sin saldo negativo. Si PayPal no respondió con certeza, verificar el ID del reembolso en su panel y usar Verify with PayPal; no se vuelve a enviar automáticamente. Los correos al cliente y administrador tienen estado separado. No usar credenciales Live en desarrollo. Los pagos Stripe históricos o sin captura PayPal verificable requieren gestión manual.

La aplicación Sandbox vigente es KatyShop303 Prueba, separada de Fortuna303 y vinculada al mismo vendedor Sandbox que figura como beneficiario del cobro. El Client ID, secreto y merchant ID deben corresponder al mismo comercio; no mezclar aplicaciones de distintos vendedores. Registrar el webhook en esa aplicación al desplegar.

## Revisión de seguridad de diciembre de 2026

Django 6.1.4 corrige las siete alertas de Django 6.1.3. Pillow 13.0.0 todavía tiene el aviso CVE-2026-137940 (ImageMath); no hay versión estable corregida al 30/12/2026 y KatyShop303 no utiliza las operaciones ImageMath afectadas. Revisar cuando exista un parche oficial. Las claves de prueba sintéticas encontradas en dos commits de tests PostgreSQL no corresponden a credenciales reales. No publicar bases de datos, archivos privados, respaldos ni credenciales.
