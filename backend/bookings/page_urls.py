"""Customer pages (CUS-01 to CUS-05). URL names are what ``core/navigation.py`` links to."""

from django.urls import path

from . import views

app_name = "bookings"

urlpatterns = [
    path("dashboard/", views.dashboard, name="dashboard"),
]
