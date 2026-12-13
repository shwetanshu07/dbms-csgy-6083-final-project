"""Operations workspace pages (OPS-01 to OPS-05), mounted under /staff/.

The namespace and URL names are what ``core/navigation.py`` links to; keep them in sync.
Administrators use the same pages (docs/03 F7) through their own sidebar.
"""

from django.urls import path

from . import staff_views, trip_views

app_name = "operations"

urlpatterns = [
    path("operations/", staff_views.dashboard, name="dashboard"),
    # Ports and catalogs (OPS-01)
    path("ports/", staff_views.port_list, name="ports"),
    path("ports/add/", staff_views.port_add, name="port-add"),
    path("ports/<int:port_id>/edit/", staff_views.port_edit, name="port-edit"),
    path("ports/<int:port_id>/delete/", staff_views.port_delete, name="port-delete"),
    path("catalogs/", staff_views.catalogs, name="catalogs"),
    path("catalogs/dining/<int:restaurant_id>/edit/", staff_views.restaurant_edit, name="restaurant-edit"),
    path("catalogs/activities/<int:activity_id>/edit/", staff_views.activity_edit, name="activity-edit"),
    path("catalogs/rooms/<int:type_id>/photo/", staff_views.room_type_photo, name="room-type-photo"),
    # Trips: drafts and itinerary (OPS-02)
    path("trips/", trip_views.trip_list, name="trips"),
    path("trips/add/", trip_views.trip_add, name="trip-add"),
    path("trips/<int:trip_id>/", trip_views.trip_detail, name="trip-detail"),
    path("trips/<int:trip_id>/rename/", trip_views.trip_rename, name="trip-rename"),
    path("trips/<int:trip_id>/delete/", trip_views.trip_delete, name="trip-delete"),
    path("trips/<int:trip_id>/photo/", trip_views.trip_photo, name="trip-photo"),
    path("trips/<int:trip_id>/stops/add/", trip_views.stop_add, name="stop-add"),
    path("trips/<int:trip_id>/stops/<int:seq>/edit/", trip_views.stop_edit, name="stop-edit"),
    path("trips/<int:trip_id>/stops/<int:seq>/remove/", trip_views.stop_remove, name="stop-remove"),
    path("trips/<int:trip_id>/stops/<int:seq>/move/", trip_views.stop_move, name="stop-move"),
    # Trips: draft fares (OPS-03)
    path("trips/<int:trip_id>/fares/", trip_views.trip_fares, name="trip-fares"),
    path("trips/<int:trip_id>/fares/standard/", trip_views.load_standard, name="load-standard"),
    # Trips: publication and lifecycle (OPS-04), POST only
    path("trips/<int:trip_id>/publish/", trip_views.trip_lifecycle, {"action": "publish"}, name="trip-publish"),
    path("trips/<int:trip_id>/close/", trip_views.trip_lifecycle, {"action": "close"}, name="trip-close"),
    path("trips/<int:trip_id>/complete/", trip_views.trip_lifecycle, {"action": "complete"}, name="trip-complete"),
    path("trips/<int:trip_id>/cancel/", trip_views.trip_lifecycle, {"action": "cancel"}, name="trip-cancel"),
    # Room inventory, reservations and manifest, read-only (OPS-05)
    path("inventory/", staff_views.inventory, name="inventory"),
    path("reservations/", staff_views.reservation_list, name="reservations"),
    path("reservations/<int:trip_id>/<int:group_no>/", staff_views.reservation_detail, name="reservation-detail"),
    path("manifest/", staff_views.manifest, name="manifest"),
]
