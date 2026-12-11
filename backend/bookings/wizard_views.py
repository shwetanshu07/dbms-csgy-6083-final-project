"""Booking wizard pages (CUS-03; docs/03 F4).

Steps: travelers -> staterooms -> packages -> review (-> confirm, CUS-04). Each page:

1. loads the cruise (404 unless it is open for booking),
2. rebuilds the draft from the session against the live database (``wizard.build_state``),
3. on POST validates only that step's input, saves it to the session and moves on.

Only verified customers may book (docs/01 B3), and only with their own travelers: the
traveler list comes from the owner-filtered query, so another customer's id is rejected.
"""

from urllib.parse import urlencode

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.views.decorators.http import require_POST

from accounts.guards import customer_required, verified_customer_required
from core.errors import BusinessRuleViolation, Busy, LockTimeout

from . import booking, queries, wizard

TAMPERED = "That selection isn't available. Please choose again."

# Where to send the customer when the procedure rejects the booking (by its SIGNAL code).
STEP_FOR_ERROR = {
    "no_members": "bookings:wizard-travelers",
    "duplicate_member": "bookings:wizard-travelers",
    "not_your_traveler": "bookings:wizard-travelers",
    "born_after_sailing": "bookings:wizard-travelers",
    "no_adult": "bookings:wizard-travelers",
    "already_on_trip": "bookings:wizard-travelers",
    "room_not_offered": "bookings:wizard-rooms",
    "room_taken": "bookings:wizard-rooms",
    "room_capacity": "bookings:wizard-rooms",
    "duplicate_package": "bookings:wizard-packages",
    "package_not_member": "bookings:wizard-packages",
    "package_not_found": "bookings:wizard-packages",
    "package_age": "bookings:wizard-packages",
}
LAST_BOOKING_KEY = "booking_wizard_last"  # trip id -> group number confirmed in this session


def _trip_or_404(trip_id: int) -> dict:
    trip = queries.get_bookable_trip(trip_id)
    if trip is None:  # draft, closed, canceled, boarding started, or missing
        raise Http404
    return trip


def _load(request, trip_id: int) -> dict:
    """Trip + current state; stale choices are dropped, saved, and explained once."""
    trip = _trip_or_404(trip_id)
    state = wizard.build_state(request.user.id, trip, wizard.load_draft(request.session, trip_id))
    wizard.save_draft(request.session, trip_id, wizard.to_draft(state))
    for note in state["notes"]:
        messages.warning(request, note)
    return state


def _confirm_url(trip_id: int) -> str | None:
    try:
        return reverse("bookings:wizard-confirm", args=[trip_id])
    except NoReverseMatch:  # added by CUS-04
        return None


def _render(request, template: str, state: dict, current: str, **extra):
    order = [key for key, _ in wizard.STEPS]
    steps = [
        {"label": label, "number": i + 1, "current": key == current, "done": i < order.index(current)}
        for i, (key, label) in enumerate(wizard.STEPS)
    ]
    summary = wizard.quote(state) if wizard.rooms_ok(state) else None
    context = {"state": state, "trip": state["trip"], "steps": steps, "summary": summary, **extra}
    return render(request, template, context)


@verified_customer_required
def start(request, trip_id: int):
    """The cruise page's Book button: resume this cruise's draft at the first step."""
    _trip_or_404(trip_id)
    return redirect("bookings:wizard-travelers", trip_id)


@verified_customer_required
def travelers_step(request, trip_id: int):
    state = _load(request, trip_id)
    selectable = {c["PASSENGER_ID"]: c for c in state["candidates"] if c["SELECTABLE"]}
    selected = [t["PASSENGER_ID"] for t in state["travelers"]]
    errors: list[str] = []

    if request.method == "POST":
        ids = wizard.parse_ids(request.POST.getlist("traveler"))
        if ids is None or any(pid not in selectable for pid in ids):
            errors = [TAMPERED]
            ids = [pid for pid in (ids or []) if pid in selectable]
        chosen = [c for c in state["candidates"] if c["PASSENGER_ID"] in set(ids)]
        errors = errors or wizard.traveler_errors(chosen)
        selected = [c["PASSENGER_ID"] for c in chosen]
        if not errors:
            state["travelers"] = chosen
            # Keep room and package choices only for travelers still in the group.
            state["rooms"] = {p: r for p, r in state["rooms"].items() if p in selected}
            state["packages"] = {p: k for p, k in state["packages"].items() if p in selected}
            wizard.save_draft(request.session, trip_id, wizard.to_draft(state))
            return redirect("bookings:wizard-rooms", trip_id)

    here = reverse("bookings:wizard-travelers", args=[trip_id])
    add_url = reverse("bookings:traveler-add") + "?" + urlencode({"next": here})
    return _render(
        request,
        "bookings/wizard_travelers.html",
        state,
        "travelers",
        selected=selected,
        errors=errors,
        add_url=add_url,
        adult_age=wizard.ADULT_AGE,
    )


@verified_customer_required
def rooms_step(request, trip_id: int):
    state = _load(request, trip_id)
    if not wizard.travelers_ok(state):
        return redirect("bookings:wizard-travelers", trip_id)
    rooms = dict(state["rooms"])
    errors: list[str] = []

    if request.method == "POST":
        rooms = {}
        for t in state["travelers"]:
            value = request.POST.get(f"room_{t['PASSENGER_ID']}", "")
            if not value:
                continue  # reported below as "choose a stateroom"
            parsed = wizard.parse_ids([value])
            if parsed is None or parsed[0] not in state["available"]:
                errors = [TAMPERED]
                continue
            rooms[t["PASSENGER_ID"]] = parsed[0]
        errors = errors or wizard.room_errors(state, rooms)
        if not errors:
            state["rooms"] = rooms
            wizard.save_draft(request.session, trip_id, wizard.to_draft(state))
            return redirect("bookings:wizard-packages", trip_id)

    used = wizard.paying_beds_used(state, rooms)
    occupancy = [
        {"room": state["available"][room], "used": count, "guests": sum(1 for r in rooms.values() if r == room)}
        for room, count in sorted(used.items())
    ]
    assignments = [{"traveler": t, "room": rooms.get(t["PASSENGER_ID"])} for t in state["travelers"]]
    return _render(
        request,
        "bookings/wizard_rooms.html",
        state,
        "rooms",
        assignments=assignments,
        rooms=sorted(state["available"].values(), key=lambda r: (r["NIGHTLY_PER_GUEST"], r["ROOM_NO"])),
        occupancy=occupancy,
        errors=errors,
    )


@verified_customer_required
def packages_step(request, trip_id: int):
    state = _load(request, trip_id)
    if not wizard.rooms_ok(state):
        return redirect("bookings:wizard-rooms", trip_id)
    chosen = {pid: list(ids) for pid, ids in state["packages"].items()}
    errors: list[str] = []

    if request.method == "POST":
        chosen = {}
        for t in state["travelers"]:
            ids = wizard.parse_ids(request.POST.getlist(f"pkg_{t['PASSENGER_ID']}"))
            allowed = {
                k for k, p in state["catalog"].items() if t["AGE"] >= p["MIN_AGE"]
            }
            if ids is None or any(k not in allowed for k in ids):
                errors = [TAMPERED]
                ids = [k for k in (ids or []) if k in allowed]
            if ids:
                chosen[t["PASSENGER_ID"]] = sorted(set(ids))
        if not errors:
            state["packages"] = chosen
            wizard.save_draft(request.session, trip_id, wizard.to_draft(state))
            return redirect("bookings:wizard-review", trip_id)

    nights = state["trip"]["NIGHTS"]
    people = []
    for t in state["travelers"]:
        options = []
        for k, p in state["catalog"].items():
            per_trip = p["PRICE"] * nights if p["CHARGE_BASIS"] == "PER_NIGHT" else p["PRICE"]
            options.append(
                {
                    "package": p,
                    "eligible": t["AGE"] >= p["MIN_AGE"],
                    "checked": k in chosen.get(t["PASSENGER_ID"], []),
                    "trip_price": per_trip,
                }
            )
        people.append({"traveler": t, "options": options})
    return _render(request, "bookings/wizard_packages.html", state, "packages", people=people, errors=errors)


@verified_customer_required
def review_step(request, trip_id: int):
    state = _load(request, trip_id)
    if not wizard.rooms_ok(state):
        return redirect("bookings:wizard-rooms", trip_id)
    return _render(
        request,
        "bookings/wizard_review.html",
        state,
        "review",
        confirm_url=_confirm_url(trip_id),
    )


@verified_customer_required
@require_POST
def confirm_step(request, trip_id: int):
    """Create the reservation from the reviewed draft (CUS-04), then show it."""
    state = _load(request, trip_id)
    if not wizard.rooms_ok(state):
        # A repeated click after success finds the draft already cleared: show the
        # reservation it created instead of starting over (no duplicate is possible anyway).
        group_no = request.session.get(LAST_BOOKING_KEY, {}).get(str(trip_id))
        if group_no:
            return redirect("bookings:wizard-done", trip_id, group_no)
        return redirect("bookings:wizard-rooms", trip_id)

    members, packages = booking.members_and_packages(wizard.to_draft(state))
    try:
        result = booking.create_booking(request.user.id, trip_id, members, packages)
    except BusinessRuleViolation as exc:
        messages.error(request, exc.message)
        return redirect(STEP_FOR_ERROR.get(exc.code, "bookings:wizard-review"), trip_id)
    except (LockTimeout, Busy) as exc:
        messages.error(request, exc.message)
        return redirect("bookings:wizard-review", trip_id)

    wizard.clear_draft(request.session, trip_id)
    last = request.session.get(LAST_BOOKING_KEY, {})
    last[str(trip_id)] = result["GROUP_NO"]
    request.session[LAST_BOOKING_KEY] = last
    return redirect("bookings:wizard-done", trip_id, result["GROUP_NO"])


@customer_required
def done(request, trip_id: int, group_no: int):
    """Step 5: the confirmed reservation's reference, total and balance."""
    reservation = queries.get_reservation(request.user.id, trip_id, group_no)
    if reservation is None:  # missing or someone else's
        raise Http404
    try:
        detail_url = reverse("bookings:reservation-detail", args=[trip_id, group_no])
    except NoReverseMatch:  # added by CUS-05
        detail_url = None
    return render(
        request,
        "bookings/wizard_done.html",
        {"reservation": reservation, "detail_url": detail_url},
    )
