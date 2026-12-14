"""Operations workspace pages (OPS-01, OPS-05; docs/03 F6). Trip pages are in trip_views.py.

Employee pages: each view carries a guard from accounts/guards.py and extends
layouts/staff.html. Writes go through cruises/catalog_admin.py; reads through
cruises/staff_queries.py. Operations never sees payment amounts (docs/03 F1).
"""

import re

from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.guards import staff_permission_required, staff_required
from accounts.roles import ADMINISTRATOR, OPERATIONS_MANAGER
from core.errors import Conflict, NotFound, ValidationFailed
from core.navigation import url_or_none

from . import catalog_admin, queries, staff_queries
from .staff_forms import ActivityForm, PhotoForm, PortForm, RestaurantForm
from .views import _hours

OPERATIONS_STAFF = (OPERATIONS_MANAGER, ADMINISTRATOR)

# Dashboard quick links: shown only once their page exists.
QUICK_LINKS = (
    ("operations:trips", "Trip management", "Create drafts, set itineraries and fares, publish."),
    ("operations:inventory", "Room inventory", "Offered, occupied and free rooms per cruise."),
    ("operations:reservations", "Reservations", "Who is booked, rooms, packages and clearance."),
    ("operations:manifest", "Passenger manifest", "One row per traveler for a sailing."),
    ("operations:ports", "Port management", "Add ports and keep their details current."),
    ("operations:catalogs", "Onboard catalogs", "Rooms, packages, dining and activities."),
)


# --------------------------------------------------------------------------- dashboard


@staff_required(*OPERATIONS_STAFF)
def dashboard(request):
    sailings = staff_queries.upcoming_sailings()
    for s in sailings:
        s["OCCUPANCY"] = round(100 * s["OCCUPIED_ROOMS"] / s["OFFERED_ROOMS"]) if s["OFFERED_ROOMS"] else None
    offered = sum(s["OFFERED_ROOMS"] for s in sailings)
    occupied = sum(s["OCCUPIED_ROOMS"] for s in sailings)
    links = [
        {"url": url, "label": label, "text": text}
        for name, label, text in QUICK_LINKS
        if (url := url_or_none(name))
    ]
    return render(
        request,
        "operations/dashboard.html",
        {
            "sailings": sailings,
            "counts": staff_queries.trip_status_counts(),
            "reservations": sum(s["RESERVATIONS"] for s in sailings),
            "travelers": sum(s["TRAVELERS"] for s in sailings),
            "occupancy": round(100 * occupied / offered) if offered else None,
            "links": links,
        },
    )


# --------------------------------------------------------------------------- ports


@staff_permission_required("manage_ports_catalog")
def port_list(request):
    search = request.GET.get("q", "").strip()[:100]
    ports = staff_queries.list_ports(search)
    page = Paginator(ports, staff_queries.PORT_PAGE_SIZE).get_page(request.GET.get("page"))
    return render(
        request,
        "operations/ports.html",
        {"page": page, "total": len(ports), "search": search},
    )


def _port_or_404(port_id: int) -> dict:
    port = staff_queries.get_port(port_id)
    if port is None:
        raise Http404
    return port


@staff_permission_required("manage_ports_catalog")
def port_add(request):
    form = PortForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            catalog_admin.create_port(request.user.id, form.cleaned_data)
        except ValidationFailed as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, f"{form.cleaned_data['port_name']} was added.")
            return redirect("operations:ports")
    return render(request, "operations/port_form.html", {"form": form, "port": None})


@staff_permission_required("manage_ports_catalog")
def port_edit(request, port_id: int):
    port = _port_or_404(port_id)
    initial = {field: port[column] for field, column in catalog_admin.PORT_COLUMNS.items()}
    form = PortForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            changed = catalog_admin.update_port(request.user.id, port_id, form.cleaned_data)
        except NotFound:
            raise Http404 from None
        if changed:
            messages.success(request, f"{form.cleaned_data['port_name']} was saved.")
        else:
            messages.info(request, "Nothing changed.")
        return redirect("operations:ports")
    return render(request, "operations/port_form.html", {"form": form, "port": port})


@staff_permission_required("manage_ports_catalog")
@require_POST
def port_delete(request, port_id: int):
    port = _port_or_404(port_id)
    try:
        catalog_admin.delete_port(request.user.id, port_id)
    except NotFound:
        raise Http404 from None
    except Conflict as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, f"{port['PORT_NAME']} was deleted.")
    return redirect("operations:ports")


# --------------------------------------------------------------------------- catalogs

CATALOG_TABS = (
    ("rooms", "Rooms"),
    ("packages", "Packages"),
    ("dining", "Dining"),
    ("activities", "Activities"),
)


@staff_permission_required("manage_ports_catalog")
def catalogs(request):
    tab = request.GET.get("tab", "rooms")
    if tab not in dict(CATALOG_TABS):
        tab = "rooms"
    context = {"tab": tab, "tabs": CATALOG_TABS}
    if tab == "rooms":
        context["types"] = queries.list_stateroom_types()
        context["rooms"] = staff_queries.list_staterooms()
    elif tab == "packages":
        context["packages"] = queries.list_packages()
    elif tab == "dining":
        restaurants = queries.list_restaurants_with_meals()
        for r in restaurants:
            r["HOURS"] = _hours(r["OPEN_TIME"], r["CLOSE_TIME"])
        context["restaurants"] = restaurants
    else:
        context["activities"] = queries.list_activities()
    return render(request, "operations/catalogs.html", context)


@staff_permission_required("manage_ports_catalog")
def restaurant_edit(request, restaurant_id: int):
    restaurant = staff_queries.get_restaurant(restaurant_id)
    if restaurant is None:
        raise Http404
    form = RestaurantForm(
        request.POST or None,
        meal_types=staff_queries.list_meal_types(),
        initial={
            "name": restaurant["RESTAURANT_NAME"],
            "floor": restaurant["FLOOR_NO"],
            "open_time": catalog_admin.clock_text(restaurant["OPEN_TIME"]),
            "close_time": catalog_admin.clock_text(restaurant["CLOSE_TIME"]),
            "meal_ids": restaurant["MEAL_IDS"],
        },
    )
    if request.method == "POST" and form.is_valid():
        try:
            changed = catalog_admin.update_restaurant(request.user.id, restaurant_id, form.cleaned_data)
        except NotFound:
            raise Http404 from None
        except ValidationFailed as exc:
            form.add_error(None, exc.message)
        else:
            if changed:
                messages.success(request, f"{form.cleaned_data['name']} was saved.")
            else:
                messages.info(request, "Nothing changed.")
            return redirect(f"{reverse('operations:catalogs')}?tab=dining")
    return render(request, "operations/restaurant_form.html", {"form": form, "restaurant": restaurant})


@staff_permission_required("manage_ports_catalog")
def activity_edit(request, activity_id: int):
    activity = staff_queries.get_activity(activity_id)
    if activity is None:
        raise Http404
    form = ActivityForm(
        request.POST or None,
        initial={"name": activity["ACTIVITY_NAME"], "floors": activity["FLOORS"]},
    )
    if request.method == "POST" and form.is_valid():
        try:
            changed = catalog_admin.update_activity(request.user.id, activity_id, form.cleaned_data)
        except NotFound:
            raise Http404 from None
        except ValidationFailed as exc:
            form.add_error(None, exc.message)
        else:
            if changed:
                messages.success(request, f"{form.cleaned_data['name']} was saved.")
            else:
                messages.info(request, "Nothing changed.")
            return redirect(f"{reverse('operations:catalogs')}?tab=activities")
    return render(request, "operations/activity_form.html", {"form": form, "activity": activity})


# --------------------------------------------------------------------------- inventory, reservations, manifest (OPS-05)
#
# Read-only. Operations and Administrator only (Finance has its own reservation pages):
# reservation pages also need ``view_reservations``, the manifest ``view_manifest``.

REFERENCE = re.compile(r"(?:CARE-)?0*(\d{1,6})(?:-0*(\d{1,4}))?", re.IGNORECASE)
RESERVATION_TABS = (("", "All"), ("RESERVED", "Active"), ("CANCELLED", "Canceled"))
ROOM_TABS = (("", "All rooms"), ("AVAILABLE", "Available"), ("OCCUPIED", "Occupied"), ("NOT_OFFERED", "Not offered"))


def _int_or_none(value) -> int | None:
    return int(value) if value and str(value).isdigit() and len(str(value)) <= 9 else None


def _selected_sailing(request, sailings: list[dict]) -> dict | None:
    """The cruise chosen with ?trip=, else the next sailing; 404 for an unknown id."""
    wanted = request.GET.get("trip")
    if not wanted:
        return sailings[0] if sailings else None
    trip_id = _int_or_none(wanted)
    sailing = next((s for s in sailings if s["TRIP_ID"] == trip_id), None)
    if sailing is None:
        raise Http404
    return sailing


def _percent(part: int, whole: int) -> int | None:
    return round(100 * part / whole) if whole else None


@staff_required(*OPERATIONS_STAFF)
def inventory(request):
    sailings = staff_queries.sailing_choices()
    sailing = _selected_sailing(request, sailings)
    rooms = staff_queries.room_inventory(sailing["TRIP_ID"]) if sailing else []
    offered = [r for r in rooms if r["OFFERED"]]
    occupied = [r for r in rooms if r["STATE"] == "OCCUPIED"]
    beds = sum(r["NUM_BED"] for r in offered)
    used = sum(r["USED_BEDS"] for r in offered)
    state = request.GET.get("state", "")
    if state not in dict(ROOM_TABS):
        state = ""
    return render(
        request,
        "operations/inventory.html",
        {
            "sailings": sailings,
            "sailing": sailing,
            "rooms": [r for r in rooms if not state or r["STATE"] == state],
            "state": state,
            "tabs": ROOM_TABS,
            "summary": {
                "rooms": len(rooms),
                "offered": len(offered),
                "occupied": len(occupied),
                "available": len(offered) - len([r for r in occupied if r["OFFERED"]]),
                "occupancy": _percent(len(occupied), len(offered)),
                "beds": beds,
                "used": used,
                "utilization": _percent(used, beds),
            },
        },
    )


@staff_required(*OPERATIONS_STAFF)
@staff_permission_required("view_reservations")
def reservation_list(request):
    sailings = staff_queries.sailing_choices()
    trip_id = _int_or_none(request.GET.get("trip"))
    status = request.GET.get("status", "")
    if status not in dict(RESERVATION_TABS):
        status = ""
    ref = request.GET.get("ref", "").strip()[:20]
    group_no = None
    if ref:
        match = REFERENCE.fullmatch(ref)
        if match:
            trip_id, group_no = int(match.group(1)), _int_or_none(match.group(2))
        else:
            messages.warning(request, "Enter a reference like CARE-0101-0001 (or just the cruise number).")
    rows = staff_queries.list_reservations(trip_id, group_no, status or None)
    page = Paginator(rows, staff_queries.RESERVATION_PAGE_SIZE).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    return render(
        request,
        "operations/reservations.html",
        {
            "page": page,
            "total": len(rows),
            "sailings": sailings,
            "trip_id": trip_id,
            "status": status,
            "ref": ref,
            "tabs": RESERVATION_TABS,
            "query": query.urlencode(),
            "filtered": bool(trip_id or status or ref),
        },
    )


@staff_required(*OPERATIONS_STAFF)
@staff_permission_required("view_reservations")
def reservation_detail(request, trip_id: int, group_no: int):
    reservation = staff_queries.get_reservation(trip_id, group_no)
    if reservation is None:
        raise Http404
    members = staff_queries.manifest(trip_id, group_no)
    return render(
        request,
        "operations/reservation_detail.html",
        {"r": reservation, "members": members, "trip": staff_queries.get_trip(trip_id)},
    )


@staff_required(*OPERATIONS_STAFF)
@staff_permission_required("view_manifest")
def manifest(request):
    sailings = staff_queries.sailing_choices()
    sailing = _selected_sailing(request, sailings)
    rows = staff_queries.manifest(sailing["TRIP_ID"]) if sailing else []
    page = Paginator(rows, staff_queries.MANIFEST_PAGE_SIZE).get_page(request.GET.get("page"))
    groups = {r["GROUP_NO"]: r["CLEARANCE"] for r in rows}
    return render(
        request,
        "operations/manifest.html",
        {
            "sailings": sailings,
            "sailing": sailing,
            "page": page,
            "total": len(rows),
            "reservations": len(groups),
            "cleared": sum(1 for c in groups.values() if c == "CLEARED"),
            "under_five": sum(1 for r in rows if r["AGE"] is not None and r["AGE"] < 5),
        },
    )


# --------------------------------------------------------------------------- photos


def change_photo(request, save, done):
    """POST handler shared by the cruise and room type photo cards: upload or remove.

    ``save(actor_id, upload_or_None) -> bool`` does the change (trips.set_photo,
    catalog_admin.set_room_type_photo); ``done`` is where to go back to.
    """
    if request.POST.get("action") == "remove":
        upload = None
    else:
        form = PhotoForm(request.POST, request.FILES)
        if not form.is_valid():
            messages.error(request, "Choose a PNG or JPEG image to upload.")
            return redirect(done)
        upload = form.cleaned_data["photo"]
    try:
        changed = save(request.user.id, upload)
    except (Conflict, NotFound, ValidationFailed) as exc:
        messages.error(request, exc.message)
    else:
        if upload:
            messages.success(request, "Photo saved.")
        elif changed:
            messages.success(request, "Photo removed.")
    return redirect(done)


@staff_permission_required("manage_ports_catalog")
@require_POST
def room_type_photo(request, type_id: int):
    return change_photo(
        request,
        lambda actor, upload: catalog_admin.set_room_type_photo(actor, type_id, upload),
        reverse("operations:catalogs") + "?tab=rooms",
    )
