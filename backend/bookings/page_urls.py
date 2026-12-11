"""Customer pages (CUS-01 to CUS-05). URL names are what ``core/navigation.py`` links to."""

from django.urls import path

from . import views

app_name = "bookings"

urlpatterns = [
    path("dashboard/", views.dashboard, name="dashboard"),
    path("travellers/", views.traveller_list, name="travellers"),
    path("travellers/add/", views.traveller_add, name="traveller-add"),
    path("travellers/<int:passenger_id>/edit/", views.traveller_edit, name="traveller-edit"),
    path("travellers/<int:passenger_id>/delete/", views.traveller_delete, name="traveller-delete"),
]
