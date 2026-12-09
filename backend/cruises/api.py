"""Public read-only JSON endpoints (docs/05 T3: /api/catalog/<kind>/, /api/cruises/...).

GET only, no login required, safe fields only: no passenger, reservation, payment or draft
data. In DEBUG, DRF shows them as browsable pages.
"""

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from core.api import json_ready
from core.errors import NotFound

from . import queries

CATALOGS = {
    "ports": queries.list_ports,
    "staterooms": queries.list_stateroom_types,
    "packages": queries.list_packages,
    "dining": queries.list_restaurants_with_meals,
}


@api_view(["GET"])
@permission_classes([AllowAny])
def catalog(request, kind: str):
    """Ports, stateroom types, packages or restaurants with their meals."""
    loader = CATALOGS.get(kind)
    if loader is None:
        raise NotFound(f"Unknown catalog. Use one of: {', '.join(CATALOGS)}.")
    return Response({"results": json_ready(loader())})


@api_view(["GET"])
@permission_classes([AllowAny])
def cruise_list(request):
    """Open cruises with future boarding. ?sort=departure|-departure|price|-price|nights|-nights"""
    trips = queries.list_open_future_trips(request.query_params.get("sort"))
    return Response({"results": json_ready(trips)})


@api_view(["GET"])
@permission_classes([AllowAny])
def cruise_detail(request, trip_id: int):
    """One public cruise with itinerary and offered fares (404 if draft, closed or past)."""
    trip = queries.get_public_trip(trip_id)
    if trip is None:
        raise NotFound("Cruise not found.")
    return Response(json_ready(trip))
