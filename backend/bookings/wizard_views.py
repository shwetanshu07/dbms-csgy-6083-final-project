"""Booking wizard pages (CUS-03; docs/03 F4).

Steps: travellers -> staterooms -> packages -> review (-> confirm, CUS-04). Each page:

1. loads the cruise (404 unless it is open for booking),
2. rebuilds the draft from the session against the live database (``wizard.build_state``),
3. on POST validates only that step's input, saves it to the session and moves on.

Only verified customers may book (docs/01 B3), and only with their own travellers: the
traveller list comes from the owner-filtered query, so another customer's id is rejected.
"""

from urllib.parse import urlencode

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse

from accounts.guards import verified_customer_required

from . import queries, wizard

TAMPERED = "That selection isn't available. Please choose again."


def _trip_or_404(trip_id: int) -> dict:
    trip = queries.get_bookable_trip(trip_id)
    if trip is None:  # draft, closed, cancelled, boarding started, or missing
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
    return redirect("bookings:wizard-travellers", trip_id)


@verified_customer_required
def travellers_step(request, trip_id: int):
    state = _load(request, trip_id)
    selectable = {c["PASSENGER_ID"]: c for c in state["candidates"] if c["SELECTABLE"]}
    selected = [t["PASSENGER_ID"] for t in state["travellers"]]
    errors: list[str] = []

    if request.method == "POST":
        ids = wizard.parse_ids(request.POST.getlist("traveller"))
        if ids is None or any(pid not in selectable for pid in ids):
            errors = [TAMPERED]
            ids = [pid for pid in (ids or []) if pid in selectable]
        chosen = [c for c in state["candidates"] if c["PASSENGER_ID"] in set(ids)]
        errors = errors or wizard.traveller_errors(chosen)
        selected = [c["PASSENGER_ID"] for c in chosen]
        if not errors:
            state["travellers"] = chosen
            # Keep room and package choices only for travellers still in the group.
            state["rooms"] = {p: r for p, r in state["rooms"].items() if p in selected}
            state["packages"] = {p: k for p, k in state["packages"].items() if p in selected}
            wizard.save_draft(request.session, trip_id, wizard.to_draft(state))
            return redirect("bookings:wizard-rooms", trip_id)

    here = reverse("bookings:wizard-travellers", args=[trip_id])
    add_url = reverse("bookings:traveller-add") + "?" + urlencode({"next": here})
    return _render(
        request,
        "bookings/wizard_travellers.html",
        state,
        "travellers",
        selected=selected,
        errors=errors,
        add_url=add_url,
        adult_age=wizard.ADULT_AGE,
    )


@verified_customer_required
def rooms_step(request, trip_id: int):
    state = _load(request, trip_id)
    if not wizard.travellers_ok(state):
        return redirect("bookings:wizard-travellers", trip_id)
    rooms = dict(state["rooms"])
    errors: list[str] = []

    if request.method == "POST":
        rooms = {}
        for t in state["travellers"]:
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
    assignments = [{"traveller": t, "room": rooms.get(t["PASSENGER_ID"])} for t in state["travellers"]]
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
        for t in state["travellers"]:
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
    for t in state["travellers"]:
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
        people.append({"traveller": t, "options": options})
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
