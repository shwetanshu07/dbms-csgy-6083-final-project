"""Customer pages (CUS-01 to CUS-05). URL names are what ``core/navigation.py`` links to."""

from django.urls import path

from . import views, wizard_views

app_name = "bookings"

urlpatterns = [
    path("dashboard/", views.dashboard, name="dashboard"),
    path("travellers/", views.traveller_list, name="travellers"),
    path("travellers/add/", views.traveller_add, name="traveller-add"),
    path("travellers/<int:passenger_id>/edit/", views.traveller_edit, name="traveller-edit"),
    path("travellers/<int:passenger_id>/delete/", views.traveller_delete, name="traveller-delete"),
    # Booking wizard (CUS-03); cruises/views._book_url links to "wizard".
    path("book/<int:trip_id>/", wizard_views.start, name="wizard"),
    path("book/<int:trip_id>/travellers/", wizard_views.travellers_step, name="wizard-travellers"),
    path("book/<int:trip_id>/rooms/", wizard_views.rooms_step, name="wizard-rooms"),
    path("book/<int:trip_id>/packages/", wizard_views.packages_step, name="wizard-packages"),
    path("book/<int:trip_id>/review/", wizard_views.review_step, name="wizard-review"),
]
