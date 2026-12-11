"""Public website pages (PUB-01 to PUB-03, docs/03 F2).

Guests and customers only: every view is ``@public_page``, which sends employees to their
own portal (docs/03 F1). Pages show real database rows through ``cruises.queries`` and
never passenger, reservation, payment or draft data.
"""

from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import render
from django.urls import NoReverseMatch, reverse

from accounts.guards import public_page

from . import queries
from .forms import CruiseSearchForm

PAGE_SIZE = 10


def _book_url(trip_id: int) -> str | None:
    """The booking wizard for this cruise, once CUS-03 adds it (None until then)."""
    try:
        return reverse("bookings:wizard", args=[trip_id])
    except NoReverseMatch:
        return None


@public_page
def home(request):
    trips = queries.list_open_future_trips("departure")
    return render(
        request,
        "cruises/home.html",
        {
            "featured": [t for t in trips if t["AVAILABLE_ROOMS"]][:3] or trips[:3],
            "trip_count": len(trips),
            "port_count": len(queries.list_public_ports()),
        },
    )


@public_page
def cruise_search(request):
    form = CruiseSearchForm(request.GET or None)
    filters = form.filters()
    sort = form.cleaned_data.get("sort") if form.is_bound and hasattr(form, "cleaned_data") else None
    trips = queries.list_open_future_trips(sort or "departure", filters)
    page = Paginator(trips, PAGE_SIZE).get_page(request.GET.get("page"))

    query = request.GET.copy()
    query.pop("page", None)
    return render(
        request,
        "cruises/search.html",
        {
            "form": form,
            "page": page,
            "total": len(trips),
            "filtered": bool(filters),
            "room_filtered": any(k in filters for k in ("room_type", "beds", "max_fare")),
            "querystring": query.urlencode(),
        },
    )


@public_page
def cruise_detail(request, trip_id: int):
    trip = queries.get_public_trip(trip_id)
    if trip is None:  # draft, closed, cancelled, past or missing: not public
        raise Http404
    for fare in trip["FARES"]:
        fare["TRIP_FARE"] = fare["NIGHTLY_FARE"] * trip["NIGHTS"]  # per guest, whole cruise
    try:
        beds = min(max(int(request.GET.get("beds", 1)), 1), 6)
    except ValueError:
        beds = 1
    rooms = queries.list_available_rooms(trip_id, beds)
    available = sum(f["AVAILABLE_ROOMS"] for f in trip["FARES"])
    book_url = _book_url(trip_id) if available else None
    return render(
        request,
        "cruises/detail.html",
        {
            "trip": trip,
            "rooms": rooms,
            "beds": beds,
            "bed_choices": range(1, 7),
            "available": available,
            "book_url": book_url,
            "booking_open": _book_url(trip_id) is not None,
        },
    )


# --------------------------------------------------------------------------- catalogs (PUB-01)


@public_page
def ports(request):
    return render(request, "cruises/ports.html", {"ports": queries.list_ports()})


@public_page
def staterooms(request):
    return render(request, "cruises/staterooms.html", {"types": queries.list_stateroom_types()})


def _clock(value) -> str:
    """MySQL TIME arrives as a timedelta (or time); show it as e.g. 7:30 AM."""
    if hasattr(value, "total_seconds"):
        minutes = int(value.total_seconds()) // 60
        hour, minute = divmod(minutes, 60)
    else:
        hour, minute = value.hour, value.minute
    suffix = "AM" if hour % 24 < 12 else "PM"
    return f"{(hour % 12) or 12}:{minute:02d} {suffix}"


def _hours(open_time, close_time) -> str:
    # docs/01 B2 #21: the 24-hour cafe is stored as 00:00:00 to 23:59:59.
    if _clock(open_time) == "12:00 AM" and _clock(close_time) == "11:59 PM":
        return "Open 24 hours"
    return f"{_clock(open_time)} – {_clock(close_time)}"


@public_page
def dining(request):
    restaurants = queries.list_restaurants_with_meals()
    for r in restaurants:
        r["HOURS"] = _hours(r["OPEN_TIME"], r["CLOSE_TIME"])
    return render(request, "cruises/dining.html", {"restaurants": restaurants})


@public_page
def activities(request):
    return render(request, "cruises/activities.html", {"activities": queries.list_activities()})


@public_page
def packages(request):
    return render(request, "cruises/packages.html", {"packages": queries.list_packages()})


@public_page
def decks(request):
    return render(request, "cruises/decks.html", {"decks": queries.deck_directory()})
