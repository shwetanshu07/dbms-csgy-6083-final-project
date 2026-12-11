"""Customer pages (CUS-01 to CUS-05). URL names are what ``core/navigation.py`` links to."""

from django.urls import path

from . import reservation_views, views, wizard_views

app_name = "bookings"

urlpatterns = [
    path("dashboard/", views.dashboard, name="dashboard"),
    path("travelers/", views.traveler_list, name="travelers"),
    path("travelers/add/", views.traveler_add, name="traveler-add"),
    path("travelers/<int:passenger_id>/edit/", views.traveler_edit, name="traveler-edit"),
    path("travelers/<int:passenger_id>/delete/", views.traveler_delete, name="traveler-delete"),
    # Booking wizard (CUS-03); cruises/views._book_url links to "wizard".
    path("book/<int:trip_id>/", wizard_views.start, name="wizard"),
    path("book/<int:trip_id>/travelers/", wizard_views.travelers_step, name="wizard-travelers"),
    path("book/<int:trip_id>/rooms/", wizard_views.rooms_step, name="wizard-rooms"),
    path("book/<int:trip_id>/packages/", wizard_views.packages_step, name="wizard-packages"),
    path("book/<int:trip_id>/review/", wizard_views.review_step, name="wizard-review"),
    path("book/<int:trip_id>/confirm/", wizard_views.confirm_step, name="wizard-confirm"),
    path("book/<int:trip_id>/confirmed/<int:group_no>/", wizard_views.done, name="wizard-done"),
    # Reservations (CUS-05). A reservation is identified by its full key (trip, group).
    path("reservations/", reservation_views.reservation_list, name="reservations"),
    path(
        "reservations/<int:trip_id>/<int:group_no>/",
        reservation_views.reservation_detail,
        name="reservation-detail",
    ),
    path(
        "reservations/<int:trip_id>/<int:group_no>/cancel/",
        reservation_views.reservation_cancel,
        name="reservation-cancel",
    ),
    path(
        "reservations/<int:trip_id>/<int:group_no>/packages/",
        reservation_views.reservation_add_packages,
        name="reservation-packages",
    ),
    # Edit an unpaid reservation: the booking wizard steps in edit mode (wizard_views.Flow).
    path("reservations/<int:trip_id>/<int:group_no>/edit/", wizard_views.edit_start, name="reservation-edit"),
    path("reservations/<int:trip_id>/<int:group_no>/edit/travelers/", wizard_views.travelers_step, name="edit-travelers"),
    path("reservations/<int:trip_id>/<int:group_no>/edit/rooms/", wizard_views.rooms_step, name="edit-rooms"),
    path("reservations/<int:trip_id>/<int:group_no>/edit/packages/", wizard_views.packages_step, name="edit-packages"),
    path("reservations/<int:trip_id>/<int:group_no>/edit/review/", wizard_views.review_step, name="edit-review"),
    path("reservations/<int:trip_id>/<int:group_no>/edit/save/", wizard_views.save_step, name="edit-save"),
]
