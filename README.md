# KatyShop303

KatyShop303 es una tienda de comercio electrónico existente para una clienta real. Permite publicar productos, recibir pedidos y administrar compras, inventario y puntos. **F-04** validó localmente Python 3.14.9, Django 6.1.2 y PostgreSQL 18.6 en un clúster exclusivo con datos sintéticos. Conserva las correcciones F-02 de recuperación de contraseñas y autorización de pedidos. El despliegue y los datos reales siguen pendientes de validación.

## Funcionalidad comprobada en el código

- Cuenta de usuario propia, verificación por correo, perfil, direcciones y recuperación de contraseña.
- Catálogo, categorías, búsqueda por trigramas de PostgreSQL, imágenes y descripción HTML.
- Carrito en base de datos para usuarios y cookie para visitantes; descuentos por puntos.
- Checkout con creación de pedidos y conexiones con Stripe Checkout y PayPal; seguimiento de envío y correo.
- Panel administrativo Django, textos en inglés y catálogo de traducciones al español.

La existencia de código no acredita el funcionamiento de los proveedores ni del despliegue. Los flujos de pago y otros hallazgos de seguridad siguen pendientes; véase [docs/MODERNIZACION.md](docs/MODERNIZACION.md).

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
"$KATYSHOP303_PYTHON" -B manage.py test applications.user.tests applications.order.tests applications.home.tests applications.product.tests tests_postgres.test_integration -v 1
"$KATYSHOP303_PYTHON" -B -m unittest tests_postgres.runner_safety_checks -v
"$KATYSHOP303_PYTHON" -B -m unittest discover -s tests_isolation -v
"$KATYSHOP303_PG_BIN/pg_ctl.exe" -D "$KATYSHOP303_PG_DATA_DIR" -m fast -w stop
```

Si el clúster ya está activo, omitir `start`; si se necesitan varias sesiones de prueba, detenerlo solo al terminar. `postgres_test` exige todos los valores anteriores, comprueba versión, host, puerto y directorio de datos antes de abrir operaciones Django y usa secretos sintéticos y correo en memoria. El ejecutor rechaza `--keepdb`, pruebas paralelas y cualquier base temporal preexistente. Crea `test_katyshop303_f04`, habilita `pg_trgm` **antes** de aplicar migraciones y comprueba identificador y marca de propiedad antes de eliminarla; si no puede acreditar su identidad, falla sin borrarla. Las comprobaciones de recuperación se ejecutan por separado, fuera de `manage.py test`. `pg_trgm` se habilitó exclusivamente en `katyshop303_f04` y en las bases temporales creadas por cada ejecución. En un despliegue futuro, verificar su disponibilidad y habilitarla únicamente en la base de KatyShop303 mediante un procedimiento autorizado antes de usar la búsqueda.

## Integraciones y límites

Stripe, PayPal, Google reCAPTCHA y SMTP requieren servicios externos y configuración separada; sus flujos reales no se probaron. El editor activo es `django-prose-editor`. Una compatibilidad local permite aplicar la migración histórica de CKEditor 4 sin instalar ese paquete; `product.0003` solo actualiza el estado de migraciones y no transforma el HTML almacenado. Editar una descripción sí aplica la nueva sanitización y puede cambiar atributos HTML legados no admitidos: revisar una copia autorizada antes de desplegar. F-04 verificó trigramas y concurrencia en PostgreSQL 18.6 local; eso no valida producción ni datos reales. La carpeta `media/` debe preservarse por separado de la base. No usar datos ni credenciales reales en desarrollo.

El diagnóstico, los riesgos con referencias al código y el plan por fases están en [docs/MODERNIZACION.md](docs/MODERNIZACION.md).
