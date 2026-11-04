"""Protect local management commands from selecting production by accident."""

from __future__ import annotations


def validate_cli_settings(environ, argv=()):
    module = environ.get('DJANGO_SETTINGS_MODULE')
    options = list(argv)
    for index, option in enumerate(options):
        if option.startswith('--settings='):
            selected = option.partition('=')[2]
        elif option == '--settings':
            selected = options[index + 1] if index + 1 < len(options) else None
        else:
            continue
        if selected != module:
            raise RuntimeError('--settings debe coincidir con DJANGO_SETTINGS_MODULE.')
    if module == 'katyshop303.settings.test':
        raise RuntimeError('Configuración retirada: use postgres_test en 5432; no utilice SQLite.')
    if module in {
        'katyshop303.settings.dev',
        'katyshop303.settings.postgres_test',
    }:
        if module == 'katyshop303.settings.dev' and 'test' in options:
            raise RuntimeError('Use postgres_test para pruebas; no utilice los datos históricos.')
        if module == 'katyshop303.settings.postgres_test' and options:
            if options[0] not in {'test', 'check', 'makemigrations'} or (
                    options[0] == 'makemigrations' and
                    not {'--check', '--dry-run'}.issubset(options)):
                raise RuntimeError('postgres_test solo admite test, check y makemigrations --check --dry-run.')
        return module
    if module == 'katyshop303.settings.postgres_sandbox':
        if 'test' in options:
            raise RuntimeError('Use postgres_test para pruebas automatizadas sin proveedores.')
        if environ.get('KATYSHOP303_ALLOW_SANDBOX_COMMANDS') == '1':
            return module
        raise RuntimeError('Los comandos sandbox requieren KATYSHOP303_ALLOW_SANDBOX_COMMANDS=1.')
    if module == 'katyshop303.settings.postgres_stripe_test':
        if 'test' in options:
            raise RuntimeError('Use postgres_test para pruebas automatizadas sin proveedores.')
        if environ.get('KATYSHOP303_ALLOW_STRIPE_TEST_COMMANDS') == '1':
            return module
        raise RuntimeError('Stripe Test commands require KATYSHOP303_ALLOW_STRIPE_TEST_COMMANDS=1.')
    if module == 'katyshop303.settings.prod':
        if environ.get('KATYSHOP303_ALLOW_PRODUCTION_COMMANDS') == '1':
            return module
        raise RuntimeError(
            'Los comandos de producción requieren '
            'KATYSHOP303_ALLOW_PRODUCTION_COMMANDS=1 explícito.'
        )
    raise RuntimeError(
        'Defina DJANGO_SETTINGS_MODULE como katyshop303.settings.dev o '
        'katyshop303.settings.postgres_test '
        'antes de ejecutar manage.py.'
    )
