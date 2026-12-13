from django.apps import AppConfig


class PaymentsConfig(AppConfig):
    """Payments: customer card payments and receipts (PAY-01), payment history (PAY-02).

    Every payment, online or offline, is written by GSC_SP_RECORD_PAYMENT through
    payments.services.record_payment. This app has no models: GSC_PAYMENT is SQL-managed.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "payments"
