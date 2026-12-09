from django.apps import AppConfig


class SchemaConfig(AppConfig):
    """Migrations-only app that applies the SQL-managed schema (docs/02 D5 item 2).

    It has no models. Its migrations run the files in ``database/`` with ``RunSQL`` so one
    ``manage.py migrate`` builds the whole database and ``django_migrations`` records what
    was applied. Django never generates DDL for the GSC_ tables.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "schema"
    verbose_name = "SQL-managed schema"
