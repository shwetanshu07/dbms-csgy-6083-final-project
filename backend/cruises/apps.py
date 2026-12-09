from django.apps import AppConfig


class CruisesConfig(AppConfig):
    """Public discovery, trips, ports, staterooms and onboard catalogs (docs/05 T1)."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "cruises"
