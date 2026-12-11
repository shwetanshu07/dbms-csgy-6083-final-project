"""Public website pages (PUB-01 to PUB-03). The JSON API stays under /api/ (cruises/urls.py).

URL names are what ``core/navigation.py`` links to; keep them in sync.
"""

from django.urls import path

from . import views

app_name = "cruises"

urlpatterns = [
    path("", views.home, name="home"),
    path("cruises/", views.cruise_search, name="search"),
    path("cruises/<int:trip_id>/", views.cruise_detail, name="detail"),
    path("ports/", views.ports, name="ports"),
    path("staterooms/", views.staterooms, name="staterooms"),
    path("onboard/dining/", views.dining, name="dining"),
    path("onboard/activities/", views.activities, name="activities"),
    path("onboard/packages/", views.packages, name="packages"),
    path("onboard/decks/", views.decks, name="decks"),
]
