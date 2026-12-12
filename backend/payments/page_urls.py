"""Customer payment pages (PAY-01, PAY-02), mounted under /my/ next to bookings.page_urls.

URL names are what ``core/navigation.py`` and the reservation page link to.
"""

from django.urls import path

from . import views

app_name = "payments"

urlpatterns = [
    path("reservations/<int:trip_id>/<int:group_no>/pay/", views.pay, name="pay"),
    path("payments/", views.history, name="history"),
    path("payments/<int:payment_id>/", views.receipt, name="receipt"),
]
