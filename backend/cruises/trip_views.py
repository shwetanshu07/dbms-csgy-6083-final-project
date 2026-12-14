"""Trip management pages (OPS-02 to OPS-04; docs/03 F6).

Operations Manager and Administrator (``manage_trips``; lifecycle needs ``publish_trip``).
Every change goes through cruises/trips.py, which locks the trip row, re-checks the rules
and audits; these views only collect input and show the result. Business-rule errors
come back as messages, never raw database errors.
"""

import datetime

from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.guards import has_staff_permission, staff_permission_required
from core.errors import BusinessRuleViolation, Conflict, LockTimeout, NotFound, ValidationFailed

from . import staff_queries, trips
from .staff_views import change_photo
from .staff_forms import FareMatrixForm, LoadStandardForm, StopForm, TripNameForm

# Errors a user can fix: shown as a message or a form error, never a crash.
USER_ERRORS = (BusinessRuleViolation, Conflict, ValidationFailed)

STATUS_TABS = (("", "All"),) + tuple((s, s.title()) for s in staff_queries.TRIP_STATUSES)


def _trip_or_404(trip_id: int) -> dict:
    trip = staff_queries.get_trip(trip_id)
    if trip is None:
        raise Http404
    return trip


def _draft_or_redirect(request, trip: dict):
    """Draft-only pages send a published trip back to its read-only page."""
    if trip["TRIP_STATUS"] != "DRAFT":
        messages.warning(request, trips.NOT_DRAFT)
        return redirect("operations:trip-detail", trip["TRIP_ID"])
    return None


# --------------------------------------------------------------------------- list and create


@staff_permission_required("manage_trips")
def trip_list(request):
    status = request.GET.get("status", "")
    if status not in staff_queries.TRIP_STATUSES:
        status = ""
    rows = staff_queries.list_trips(status or None)
    page = Paginator(rows, staff_queries.TRIP_PAGE_SIZE).get_page(request.GET.get("page"))
    return render(
        request,
        "operations/trips.html",
        {"page": page, "total": len(rows), "status": status, "tabs": STATUS_TABS},
    )


@staff_permission_required("manage_trips")
def trip_add(request):
    form = TripNameForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            trip_id = trips.create_draft(request.user.id, form.cleaned_data["name"])
        except USER_ERRORS as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, "Draft created. Add its stops next, then its fares.")
            return redirect("operations:trip-detail", trip_id)
    return render(request, "operations/trip_name_form.html", {"form": form, "trip": None})


# --------------------------------------------------------------------------- detail


def _fare_form(trip: dict, data=None) -> FareMatrixForm:
    return FareMatrixForm(
        data,
        types=staff_queries.fare_room_types(),
        sides=staff_queries.ship_sides(),
        fares=staff_queries.trip_fares(trip["TRIP_ID"]),
    )


def _utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC).replace(tzinfo=None)


def _publish_checklist(trip: dict) -> list[tuple[str, bool]]:
    """A preview for the page only; GSC_SP_PUBLISH_TRIP re-checks everything (and the
    schedule overlap) under the lock when Publish is pressed."""
    return [
        ("At least two stops", trip["STOP_COUNT"] >= 2),
        ("At least one night", bool(trip["NIGHTS"]) and trip["NIGHTS"] >= 1),
        ("Boarding starts in the future", bool(trip["BOARDING_START"]) and trip["BOARDING_START"] > _utc_now()),
        ("At least one fare", trip["FARE_COUNT"] > 0),
    ]


def _detail_page(request, trip: dict, fare_form: FareMatrixForm | None = None):
    is_draft = trip["TRIP_STATUS"] == "DRAFT"
    context = {
        "trip": trip,
        "is_draft": is_draft,
        "can_change_status": has_staff_permission(request.user, "publish_trip"),
        "finished": trip["DISEMBARK_END"] is not None and trip["DISEMBARK_END"] <= _utc_now(),
        "photo_locked": trip["TRIP_STATUS"] in trips.PHOTO_LOCKED,
    }
    if is_draft:
        context["checklist"] = _publish_checklist(trip)
    if is_draft:
        context["fare_form"] = fare_form or _fare_form(trip)
        context["sides"] = staff_queries.ship_sides()
    else:
        context["sides"], context["fare_rows"] = staff_queries.fare_rows(staff_queries.trip_fares(trip["TRIP_ID"]))
    return render(request, "operations/trip_detail.html", context)


@staff_permission_required("manage_trips")
def trip_detail(request, trip_id: int):
    return _detail_page(request, _trip_or_404(trip_id))


@staff_permission_required("manage_trips")
def trip_rename(request, trip_id: int):
    trip = _trip_or_404(trip_id)
    if (response := _draft_or_redirect(request, trip)) is not None:
        return response
    form = TripNameForm(request.POST or None, initial={"name": trip["TRIP_NAME"]})
    if request.method == "POST" and form.is_valid():
        try:
            changed = trips.rename_draft(request.user.id, trip_id, form.cleaned_data["name"])
        except USER_ERRORS as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, "Name saved.") if changed else messages.info(request, "Nothing changed.")
            return redirect("operations:trip-detail", trip_id)
    return render(request, "operations/trip_name_form.html", {"form": form, "trip": trip})


@staff_permission_required("manage_trips")
@require_POST
def trip_delete(request, trip_id: int):
    trip = _trip_or_404(trip_id)
    try:
        trips.delete_draft(request.user.id, trip_id)
    except USER_ERRORS as exc:
        messages.error(request, exc.message)
        return redirect("operations:trip-detail", trip_id)
    messages.success(request, f"Draft “{trip['TRIP_NAME']}” was deleted.")
    return redirect("operations:trips")


# --------------------------------------------------------------------------- stops


def _suggested_times(trip: dict) -> dict:
    """Prefill a new stop: the day after the last stop, or 30 days ahead for the first."""
    if trip["STOPS"]:
        day = trip["STOPS"][-1]["DEPARTURE_DT"].date() + datetime.timedelta(days=1)
        return {
            "arrival": datetime.datetime.combine(day, datetime.time(8)),
            "departure": datetime.datetime.combine(day, datetime.time(17)),
        }
    day = datetime.date.today() + datetime.timedelta(days=30)
    return {
        "arrival": datetime.datetime.combine(day, datetime.time(10)),
        "departure": datetime.datetime.combine(day, datetime.time(16)),
    }


def _stop_page(request, trip: dict, seq: int | None):
    if seq is None:
        initial = _suggested_times(trip)
    else:
        stop = next((s for s in trip["STOPS"] if s["STOP_SEQ"] == seq), None)
        if stop is None:
            raise Http404
        initial = {"port": stop["PORT_ID"], "arrival": stop["ARRIVAL_DT"], "departure": stop["DEPARTURE_DT"]}
    form = StopForm(request.POST or None, initial=initial, ports=staff_queries.port_choices())
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            if seq is None:
                trips.add_stop(request.user.id, trip["TRIP_ID"], data["port"], data["arrival"], data["departure"])
            else:
                trips.update_stop(
                    request.user.id, trip["TRIP_ID"], seq, data["port"], data["arrival"], data["departure"]
                )
        except NotFound:
            raise Http404 from None
        except USER_ERRORS as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, "Itinerary saved.")
            return redirect("operations:trip-detail", trip["TRIP_ID"])
    return render(request, "operations/stop_form.html", {"form": form, "trip": trip, "seq": seq})


@staff_permission_required("manage_trips")
def stop_add(request, trip_id: int):
    trip = _trip_or_404(trip_id)
    if (response := _draft_or_redirect(request, trip)) is not None:
        return response
    return _stop_page(request, trip, None)


@staff_permission_required("manage_trips")
def stop_edit(request, trip_id: int, seq: int):
    trip = _trip_or_404(trip_id)
    if (response := _draft_or_redirect(request, trip)) is not None:
        return response
    return _stop_page(request, trip, seq)


@staff_permission_required("manage_trips")
@require_POST
def stop_remove(request, trip_id: int, seq: int):
    _trip_or_404(trip_id)
    try:
        trips.remove_stop(request.user.id, trip_id, seq)
    except USER_ERRORS as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, f"Stop {seq} was removed.")
    return redirect("operations:trip-detail", trip_id)


@staff_permission_required("manage_trips")
@require_POST
def stop_move(request, trip_id: int, seq: int):
    _trip_or_404(trip_id)
    direction = {"up": -1, "down": 1}.get(request.POST.get("direction"))
    if direction is None:
        messages.error(request, "Choose up or down.")
        return redirect("operations:trip-detail", trip_id)
    try:
        trips.move_stop(request.user.id, trip_id, seq, direction)
    except USER_ERRORS as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, "Stops reordered.")
    return redirect("operations:trip-detail", trip_id)


# --------------------------------------------------------------------------- fares (OPS-03)


@staff_permission_required("manage_trips")
@require_POST
def trip_fares(request, trip_id: int):
    """Save the draft fare matrix edited on the trip page."""
    trip = _trip_or_404(trip_id)
    if (response := _draft_or_redirect(request, trip)) is not None:
        return response
    form = _fare_form(trip, request.POST)
    if form.is_valid():
        try:
            changed = trips.save_fares(request.user.id, trip_id, form.matrix())
        except USER_ERRORS as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, "Fares saved.") if changed else messages.info(request, "Nothing changed.")
            return redirect(f"{reverse('operations:trip-detail', args=[trip_id])}#fares")
    return _detail_page(request, trip, form)


@staff_permission_required("manage_trips")
def load_standard(request, trip_id: int):
    """Copy the standard rate matrix into a draft, optionally adjusted (also "reset")."""
    trip = _trip_or_404(trip_id)
    if (response := _draft_or_redirect(request, trip)) is not None:
        return response
    form = LoadStandardForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            count = trips.load_standard(request.user.id, trip_id, data["pct"], data["fixed"], data["replace"])
        except USER_ERRORS as exc:
            form.add_error("replace" if exc.code == "confirm_replace" else None, exc.message)
        else:
            messages.success(request, f"{count} standard rates loaded.")
            return redirect(f"{reverse('operations:trip-detail', args=[trip_id])}#fares")
    standard, updated = staff_queries.standard_fares()
    sides, rows = staff_queries.fare_rows(standard)
    return render(
        request,
        "operations/load_standard.html",
        {"trip": trip, "form": form, "sides": sides, "rows": rows, "updated": updated},
    )


# --------------------------------------------------------------------------- lifecycle (OPS-04)

LIFECYCLE = {
    "publish": (trips.publish, "Cruise published. It is now open for booking; its itinerary and fares are fixed."),
    "close": (trips.close_sales, "Sales closed. Existing reservations can still be managed and paid."),
    "complete": (trips.complete, "Cruise marked completed."),
    "cancel": (trips.cancel, "Cruise canceled. It stays in the records but is hidden from sale."),
}


@staff_permission_required("publish_trip")
@require_POST
def trip_lifecycle(request, trip_id: int, action: str):
    """Publish, close sales, complete or cancel; each holds the schedule lock (docs/04 O4)."""
    _trip_or_404(trip_id)
    change, done = LIFECYCLE[action]
    try:
        change(request.user.id, trip_id)
    except (*USER_ERRORS, LockTimeout) as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, done)
    return redirect("operations:trip-detail", trip_id)


# --------------------------------------------------------------------------- photo


@staff_permission_required("manage_trips")
@require_POST
def trip_photo(request, trip_id: int):
    """Upload, replace or remove the cruise photo (drafts and published cruises)."""
    _trip_or_404(trip_id)
    return change_photo(
        request,
        lambda actor, upload: trips.set_photo(actor, trip_id, upload),
        reverse("operations:trip-detail", args=[trip_id]) + "#photo",
    )
