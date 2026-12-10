from django.urls import path

from . import api

urlpatterns = [
    path("catalog/<slug:kind>/", api.catalog, name="api-catalog"),
    path("cruises/", api.cruise_list, name="api-cruise-list"),
    path("cruises/<int:trip_id>/", api.cruise_detail, name="api-cruise-detail"),
]
