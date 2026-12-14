from django.apps import AppConfig


class AdministrationConfig(AppConfig):
    """Administrator workspace (ADM-01, ADM-03; docs/03 F7): dashboard, user management and
    the audit log. No models: accounts are GSC_USER (accounts app) and the audit log is the
    SQL-managed GSC_AUDIT_LOG. Account changes go through accounts.services."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "administration"
