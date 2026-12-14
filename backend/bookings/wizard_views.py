"""Booking wizard pages: new bookings (CUS-03, CUS-04) and edits (CUS-05); docs/03 F4.

Steps: travelers -> staterooms -> packages -> review -> confirm (or save). Each page:

1. loads the cruise (new booking: 404 unless open for booking) or the reservation being
   edited (404 unless it is this customer's; back to it unless still editable),
2. rebuilds the draft from the session against the live database (``wizard.build_state``),
3. on POST validates only that step's input, saves it to the session and moves on.

The same step code serves both modes; a ``Flow`` says which one, and gives the step
links, the session key for the draft and the cruise. In edit mode the reservation's own
travelers and rooms stay selectable (they don't block themselves).

Only verified customers may book (docs/01 B3), and only with their own travelers: the
traveler list comes from the owner-filtered query, so another customer's id is rejected.
"""

from functools import wraps
from urllib.parse import urlencode

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.guards import customer_required, verified_customer_required
from core.errors import BusinessRuleViolation, Busy, LockTimeout

from . import booking, queries, wizard

TAMPERED = "That selection isn't available. Please choose again."
NOT_EDITABLE = "This reservation can no longer be edited."

# Which step to send the customer back to when a procedure rejects the booking.
STEP_FOR_ERROR = {
    "no_members": "travelers",
    "duplicate_member": "travelers",
    "not_your_traveler": "travelers",
    "born_after_sailing": "travelers",
    "no_adult": "travelers",
    "already_on_trip": "travelers",
    "room_not_offered": "rooms",
    "room_taken": "rooms",
    "room_capacity": "rooms",
    "duplicate_package": "packages",
    "package_not_member": "packages",
    "package_not_found": "packages",
    "package_age": "packages",
}
LAST_BOOKING_KEY = "booking_wizard_last"  # trip id -> group number confirmed in this session


class Flow:
    """A new booking on ``trip_id``, or (with ``group_no``) an edit of that reservation."""

    def __init__(self, trip_id: int, group_no: int | None, trip: dict, reservation: dict | None = None):
        self.trip_id = trip_id
        self.group_no = group_no
        self.trip = trip
        self.reservation = reservation

    @property
    def editing(self) -> bool:
        return self.group_no is not None

    @property
    def draft_key(self) -> str:
        return str(self.trip_id) if not self.editing else f"{self.trip_id}-{self.group_no}"

    def url(self, step: str) -> str:
        if self.editing:
            return reverse(f"bookings:edit-{step}", args=[self.trip_id, self.group_no])
        return reverse(f"bookings:wizard-{step}", args=[self.trip_id])

    def detail_url(self) -> str:
        return reverse("bookings:reservation-detail", args=[self.trip_id, self.group_no])


def wizard_page(view):
    """Guard + load the Flow; the view receives (request, flow)."""

    @verified_customer_required
    @wraps(view)
    def wrapper(request, trip_id: int, group_no: int | None = None):
        if group_no is None:
            trip = queries.get_bookable_trip(trip_id)
            if trip is None:  # draft, closed, canceled, boarding started, or missing
                raise Http404
            return view(request, Flow(trip_id, None, trip))
        reservation = queries.get_reservation(request.user.id, trip_id, group_no)
        if reservation is None:  # missing or someone else's
            raise Http404
        flow = Flow(trip_id, group_no, reservation, reservation)
        if not reservation["CAN_CHANGE"] or reservation["HAS_PAYMENT"]:
            messages.error(request, NOT_EDITABLE)
            return redirect(flow.detail_url())
        return view(request, flow)

    return wrapper


def _load(request, flow: Flow) -> dict:
    """Current state; stale choices are dropped, saved, and explained once."""
    draft = wizard.load_draft(request.session, flow.draft_key)
    state = wizard.build_state(request.user.id, flow.trip, draft, flow.group_no)
    wizard.save_draft(request.session, flow.draft_key, wizard.to_draft(state))
    for note in state["notes"]:
        messages.warning(request, note)
    return state


def _render(request, flow: Flow, template: str, state: dict, current: str, **extra):
    order = [key for key, _ in wizard.STEPS]
    steps = [
        {
            "label": "Save" if key == "confirm" and flow.editing else label,
            "number": i + 1,
            "current": key == current,
            "done": i < order.index(current),
        }
        for i, (key, label) in enumerate(wizard.STEPS)
    ]
    summary = wizard.quote(state) if wizard.rooms_ok(state) else None
    urls = {step: flow.url(step) for step in ("travelers", "rooms", "packages", "review")}
    urls["submit"] = flow.url("save" if flow.editing else "confirm")
    context = {
        "state": state,
        "trip": state["trip"],
        "flow": flow,
        "urls": urls,
        "steps": steps,
        "summary": summary,
        **extra,
    }
    return render(request, template, context)


# --------------------------------------------------------------------------- start


@wizard_page
def start(request, flow: Flow):
    """The cruise page's Book button: resume this cruise's draft at the first step."""
    return redirect(flow.url("travelers"))


@wizard_page
def edit_start(request, flow: Flow):
    """Edit reservation: start from what is saved now, not from an older edit draft."""
    members = queries.reservation_members(flow.trip_id, flow.group_no)
    packages: dict[str, list[int]] = {}
    for p in queries.reservation_packages(flow.trip_id, flow.group_no):
        packages.setdefault(str(p["PASSENGER_ID"]), []).append(p["PACKAGE_ID"])
    draft = {
        "travelers": [m["PASSENGER_ID"] for m in members],
        "rooms": {str(m["PASSENGER_ID"]): m["ROOM_NO"] for m in members},
        "packages": packages,
    }
    wizard.save_draft(request.session, flow.draft_key, draft)
    return redirect(flow.url("travelers"))


# --------------------------------------------------------------------------- steps


@wizard_page
def travelers_step(request, flow: Flow):
    state = _load(request, flow)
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
            wizard.save_draft(request.session, flow.draft_key, wizard.to_draft(state))
            return redirect(flow.url("rooms"))

    add_url = reverse("bookings:traveler-add") + "?" + urlencode({"next": flow.url("travelers")})
    return _render(
        request,
        flow,
        "bookings/wizard_travelers.html",
        state,
        "travelers",
        selected=selected,
        errors=errors,
        add_url=add_url,
        adult_age=wizard.ADULT_AGE,
    )


@wizard_page
def rooms_step(request, flow: Flow):
    state = _load(request, flow)
    if not wizard.travelers_ok(state):
        return redirect(flow.url("travelers"))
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
            wizard.save_draft(request.session, flow.draft_key, wizard.to_draft(state))
            return redirect(flow.url("packages"))

    used = wizard.paying_beds_used(state, rooms)
    occupancy = [
        {"room": state["available"][room], "used": count, "guests": sum(1 for r in rooms.values() if r == room)}
        for room, count in sorted(used.items())
    ]
    assignments = [{"traveler": t, "room": rooms.get(t["PASSENGER_ID"])} for t in state["travelers"]]
    return _render(
        request,
        flow,
        "bookings/wizard_rooms.html",
        state,
        "rooms",
        assignments=assignments,
        rooms=sorted(state["available"].values(), key=lambda r: (r["NIGHTLY_PER_GUEST"], r["ROOM_NO"])),
        occupancy=occupancy,
        errors=errors,
    )


@wizard_page
def packages_step(request, flow: Flow):
    state = _load(request, flow)
    if not wizard.rooms_ok(state):
        return redirect(flow.url("rooms"))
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
            wizard.save_draft(request.session, flow.draft_key, wizard.to_draft(state))
            return redirect(flow.url("review"))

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
    return _render(
        request, flow, "bookings/wizard_packages.html", state, "packages", people=people, errors=errors
    )


@wizard_page
def review_step(request, flow: Flow):
    state = _load(request, flow)
    if not wizard.rooms_ok(state):
        return redirect(flow.url("rooms"))
    return _render(request, flow, "bookings/wizard_review.html", state, "review")


# --------------------------------------------------------------------------- submit


def _rejected(request, flow: Flow, exc) -> object:
    """Show the procedure's message and go back to the step that can fix it."""
    messages.error(request, exc.message)
    step = STEP_FOR_ERROR.get(getattr(exc, "code", None))
    if step:
        return redirect(flow.url(step))
    if flow.editing and getattr(exc, "code", None) in {
        "paid_no_edit", "changes_closed", "reservation_canceled", "reservation_not_found"
    }:
        return redirect(flow.detail_url())
    return redirect(flow.url("review"))


@wizard_page
@require_POST
def confirm_step(request, flow: Flow):
    """Create the reservation from the reviewed draft (CUS-04), then show it."""
    state = _load(request, flow)
    if not wizard.rooms_ok(state):
        # A repeated click after success finds the draft already cleared: show the
        # reservation it created instead of starting over (no duplicate is possible anyway).
        group_no = request.session.get(LAST_BOOKING_KEY, {}).get(str(flow.trip_id))
        if group_no:
            return redirect("bookings:wizard-done", flow.trip_id, group_no)
        return redirect(flow.url("rooms"))

    members, packages = booking.members_and_packages(wizard.to_draft(state))
    try:
        result = booking.create_booking(request.user.id, flow.trip_id, members, packages)
    except (BusinessRuleViolation, LockTimeout, Busy) as exc:
        return _rejected(request, flow, exc)

    wizard.clear_draft(request.session, flow.draft_key)
    last = request.session.get(LAST_BOOKING_KEY, {})
    last[str(flow.trip_id)] = result["GROUP_NO"]
    request.session[LAST_BOOKING_KEY] = last
    return redirect("bookings:wizard-done", flow.trip_id, result["GROUP_NO"])


@wizard_page
@require_POST
def save_step(request, flow: Flow):
    """Replace the reservation's travelers, rooms and packages (CUS-05, GSC_SP_EDIT_BOOKING).
    The group number, and so the reference, stays the same."""
    state = _load(request, flow)
    if not wizard.rooms_ok(state):
        return redirect(flow.url("rooms"))

    members, packages = booking.members_and_packages(wizard.to_draft(state))
    try:
        result = booking.edit_booking(request.user.id, flow.trip_id, flow.group_no, members, packages)
    except (BusinessRuleViolation, LockTimeout, Busy) as exc:
        return _rejected(request, flow, exc)

    wizard.clear_draft(request.session, flow.draft_key)
    messages.success(
        request,
        f"Reservation {flow.reservation['REFERENCE']} is updated. New total ${result['TOTAL_DUE']:,.2f}.",
    )
    return redirect(flow.detail_url())


@customer_required
def done(request, trip_id: int, group_no: int):
    """Step 5: the confirmed reservation's reference, total and balance."""
    reservation = queries.get_reservation(request.user.id, trip_id, group_no)
    if reservation is None:  # missing or someone else's
        raise Http404
    return render(
        request,
        "bookings/wizard_done.html",
        {
            "reservation": reservation,
            "detail_url": reverse("bookings:reservation-detail", args=[trip_id, group_no]),
            "pay_url": (
                reverse("payments:pay", args=[trip_id, group_no])
                if reservation["BALANCE"] is not None and reservation["BALANCE"] > 0
                else None
            ),
        },
    )
