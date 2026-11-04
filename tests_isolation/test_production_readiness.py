"""Production bootstrap and collected assets, using synthetic secrets and no I/O services."""

import os
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP = '''
from pathlib import Path
import sys
from unittest.mock import patch

def guard(event, arguments):
    if event in ('socket.connect', 'socket.getaddrinfo'):
        raise AssertionError('External services forbidden')
    if event == 'open' and isinstance(arguments[0], (str, bytes)):
        if Path(arguments[0]).resolve() == Path.cwd() / 'secret.json':
            raise AssertionError('Private configuration forbidden')

sys.addaudithook(guard)
fixture = dict(
    SECRET_KEY='synthetic-production-readiness-key-with-more-than-fifty-characters-only',
    DB_NAME='synthetic_never_opened', USER='synthetic', PASSWORD='synthetic',
    HOST='127.0.0.1', PORT='5432', EMAIL='synthetic@example.invalid',
    PASS_EMAIL='synthetic', RECAPTCHA_PUBLIC_KEY='synthetic', RECAPTCHA_PRIVATE_KEY='synthetic')
with patch('katyshop303.settings.secret_source.load_secret', return_value=fixture):
    import django
    django.setup()
from django.conf import settings
from django.core.management import call_command
from django.db.backends.base.base import BaseDatabaseWrapper
from django.test import override_settings, RequestFactory
'''


class ProductionReadinessTests(unittest.TestCase):
    def run_probe(self, code):
        environment = os.environ.copy()
        environment.update(DJANGO_SETTINGS_MODULE='katyshop303.settings.prod',
                           KATYSHOP303_PAYPAL_ENVIRONMENT='', KATYSHOP303_STRIPE_ENVIRONMENT='',
                           KATYSHOP303_STRIPE_LIVE_ENABLED='0', PYTHONPATH=str(ROOT))
        result = subprocess.run([sys.executable, '-B', '-c', BOOTSTRAP + code],
                                cwd=ROOT, env=environment, capture_output=True, text=True,
                                timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_production_check_entrypoints_hosts_https_and_csrf_without_services(self):
        self.run_probe('''
from django.core.exceptions import DisallowedHost
from django.http import HttpResponse
from django.middleware.csrf import CsrfViewMiddleware
from django.middleware.security import SecurityMiddleware
from katyshop303.wsgi import application as wsgi
from katyshop303.asgi import application as asgi
with patch.object(BaseDatabaseWrapper, 'ensure_connection', side_effect=AssertionError('DB forbidden')):
    call_command('check', deploy=True, verbosity=0)
    assert callable(wsgi) and callable(asgi)
    assert settings.DEBUG is False
    assert settings.DATABASES['default']['ENGINE'] == 'django.db.backends.postgresql'
    assert settings.STRIPE_LIVE_ENABLED is False
    assert settings.PAYPAL_ENVIRONMENT == settings.STRIPE_ENVIRONMENT == ''
    assert settings.SESSION_COOKIE_SECURE and settings.CSRF_COOKIE_SECURE
    assert settings.SESSION_COOKIE_HTTPONLY
    assert settings.SESSION_COOKIE_SAMESITE == settings.CSRF_COOKIE_SAMESITE == 'Lax'
    host = 'katyshop303.com'
    factory = RequestFactory()
    security = SecurityMiddleware(lambda request: HttpResponse('synthetic'))
    assert security(factory.get('/', HTTP_HOST=host)).status_code == 301
    secure_response = security(factory.get('/', secure=True, HTTP_HOST=host))
    assert secure_response.status_code == 200
    assert 'max-age=31536000' in secure_response['Strict-Transport-Security']
    try:
        factory.get('/', HTTP_HOST='untrusted.invalid').get_host()
    except DisallowedHost:
        pass
    else:
        raise AssertionError('Untrusted host accepted')
    csrf = CsrfViewMiddleware(lambda request: HttpResponse())
    def post(origin):
        request = factory.post('/', secure=True, HTTP_HOST=host, HTTP_ORIGIN=origin,
                               HTTP_X_CSRFTOKEN='a' * 32)
        request.COOKIES[settings.CSRF_COOKIE_NAME] = 'a' * 32
        csrf.process_request(request)
        return csrf.process_view(request, lambda request: HttpResponse(), (), {})
    assert post('https://' + host) is None
    assert post('https://untrusted.invalid').status_code == 403
''')

    def test_collection_uses_installed_admin_and_excludes_retired_editor(self):
        self.run_probe('''
import tempfile
from django.contrib import admin
from django.contrib.staticfiles import finders
current_admin = Path(admin.__file__).parent / 'static' / 'admin'
assert Path(finders.find('admin/css/base.css')).resolve() == current_admin / 'css/base.css', \
    'Production shadows installed Django admin with legacy static/admin'
with tempfile.TemporaryDirectory(prefix='.katyshop303-static-readiness-',
                                 dir=settings.BASE_DIR.parent) as output:
    assert Path(output).resolve().parent == settings.BASE_DIR.parent.resolve()
    with override_settings(STATIC_ROOT=output), patch.object(
            BaseDatabaseWrapper, 'ensure_connection', side_effect=AssertionError('DB forbidden')):
        call_command('collectstatic', interactive=False, verbosity=0)
    target = Path(output)
    for source in current_admin.rglob('*'):
        if source.is_file():
            assert (target / 'admin' / source.relative_to(current_admin)).read_bytes() == source.read_bytes()
    for namespace in ('css', 'img', 'js'):
        for source in (settings.BASE_DIR / 'static' / namespace).rglob('*'):
            if source.is_file():
                assert (target / namespace / source.relative_to(
                    settings.BASE_DIR / 'static' / namespace)).read_bytes() == source.read_bytes()
    assert (target / 'django_prose_editor/editor.js').is_file()
    assert not (target / 'ckeditor').exists(), 'Retired editor must not be published'
''')
