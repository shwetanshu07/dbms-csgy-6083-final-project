from django.apps import AppConfig


class BookingsConfig(AppConfig):
    """Customer area: dashboard, travellers, booking wizard and reservations (CUS-01..05)."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "bookings"
