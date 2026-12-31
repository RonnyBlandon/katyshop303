"""Keep historical local pages from loading external services or resources."""

from django.core.exceptions import ImproperlyConfigured


def verify_historical_connection(sender, connection, **kwargs):
    if connection.alias != 'default':
        raise ImproperlyConfigured('El ensayo solo permite la conexión default.')
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), host(inet_server_addr()), "
                       "inet_server_port(), current_setting('server_version')")
        identity = cursor.fetchone()
    if identity != ('katyshop303_migracion', '127.0.0.1', 5432, '18.7'):
        connection.close()
        raise ImproperlyConfigured('La conexión no identifica el ensayo local PostgreSQL 18.7.')


class HistoricalBrowserIsolationMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "connect-src 'self'; frame-src 'none'; object-src 'none'; "
            "form-action 'self'; base-uri 'self'"
        )
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        return response
