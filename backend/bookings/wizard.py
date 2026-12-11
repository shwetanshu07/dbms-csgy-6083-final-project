"""Booking wizard state and checks (CUS-03; docs/01 B5, docs/03 F4).

The draft booking lives only in the browser session::

    {"travellers": [3, 7], "rooms": {"3": 804, "7": 804}, "packages": {"3": [1, 5]}}

Nothing is written to the database and no transaction or lock is held between pages, so
an abandoned draft reserves nothing. Rooms shown are only *provisionally* free: the
confirmation (CUS-04) re-checks everything under the trip row lock.

Every page calls ``build_state``, which re-reads the database and drops choices that are
no longer valid (a traveller deleted or booked elsewhere on this trip, a room someone
else booked, a package the traveller is too young for) with a note explaining why.
"""

from typing import Any

from cruises.queries import list_available_rooms, list_packages

from . import billing, queries

SESSION_KEY = "booking_wizard"
ADULT_AGE = 18  # at least one traveller this age at sailing (docs/01 B5)

STEPS = [
    ("travellers", "Travellers"),
    ("rooms", "Staterooms"),
    ("packages", "Packages"),
    ("review", "Review"),
    ("confirm", "Confirm"),
]


# --------------------------------------------------------------------------- session


def load_draft(session, trip_id: int) -> dict[str, Any]:
    draft = session.get(SESSION_KEY, {}).get(str(trip_id), {})
    return {
        "travellers": list(draft.get("travellers", [])),
        "rooms": dict(draft.get("rooms", {})),
        "packages": dict(draft.get("packages", {})),
    }


def save_draft(session, trip_id: int, draft: dict[str, Any]) -> None:
    drafts = session.get(SESSION_KEY, {})
    drafts[str(trip_id)] = draft
    session[SESSION_KEY] = drafts  # reassign so Django saves the session


def clear_draft(session, trip_id: int) -> None:
    drafts = session.get(SESSION_KEY, {})
    if drafts.pop(str(trip_id), None) is not None:
        session[SESSION_KEY] = drafts


def parse_ids(values: list[str]) -> list[int] | None:
    """Posted ids as ints, or None if any value is not a whole number (a tampered form)."""
    try:
        return [int(v) for v in values]
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- state


def build_state(user_id: int, trip: dict[str, Any], draft: dict[str, Any]) -> dict[str, Any]:
    """Current facts from the database plus the draft, with stale choices removed."""
    trip_id = trip["TRIP_ID"]
    candidates = queries.travellers_for_trip(user_id, trip_id)
    by_id = {c["PASSENGER_ID"]: c for c in candidates}
    for c in candidates:
        c["SELECTABLE"] = not c["ON_TRIP"] and not c["BORN_AFTER_SAILING"]
    available = {r["ROOM_NO"]: r for r in list_available_rooms(trip_id)}
    catalog = {p["PACKAGE_ID"]: p for p in list_packages()}
    notes: list[str] = []

    travellers = []
    for pid in draft["travellers"]:
        c = by_id.get(pid)
        if c is None:
            notes.append("A traveller you chose is no longer in your profiles and was removed.")
        elif not c["SELECTABLE"]:
            notes.append(f"{c['FULL_NAME']} is already booked on this cruise and was removed.")
        else:
            travellers.append(c)

    rooms: dict[int, int] = {}
    for t in travellers:
        room = draft["rooms"].get(str(t["PASSENGER_ID"]))
        if room is None:
            continue
        if room in available:
            rooms[t["PASSENGER_ID"]] = room
        else:
            notes.append(f"Room {room} was just booked by someone else. Choose another room for {t['FIRST_NAME']}.")

    packages: dict[int, list[int]] = {}
    for t in travellers:
        chosen = [
            k
            for k in draft["packages"].get(str(t["PASSENGER_ID"]), [])
            if k in catalog and t["AGE"] >= catalog[k]["MIN_AGE"]
        ]
        if chosen:
            packages[t["PASSENGER_ID"]] = chosen

    return {
        "trip": trip,
        "candidates": candidates,
        "travellers": travellers,
        "rooms": rooms,
        "packages": packages,
        "available": available,
        "catalog": catalog,
        "notes": notes,
    }


def to_draft(state: dict[str, Any]) -> dict[str, Any]:
    """The cleaned state in session form (JSON keys must be strings)."""
    return {
        "travellers": [t["PASSENGER_ID"] for t in state["travellers"]],
        "rooms": {str(pid): room for pid, room in state["rooms"].items()},
        "packages": {str(pid): ids for pid, ids in state["packages"].items()},
    }


# --------------------------------------------------------------------------- checks


def traveller_errors(travellers: list[dict[str, Any]]) -> list[str]:
    if not travellers:
        return ["Choose at least one traveller."]
    if not any(t["AGE"] >= ADULT_AGE for t in travellers):
        return [f"Each reservation needs at least one traveller aged {ADULT_AGE} or over at sailing."]
    return []


def room_errors(state: dict[str, Any], rooms: dict[int, int]) -> list[str]:
    """Every traveller has an available room, and no room has more guests aged 5+ than beds."""
    errors = []
    for t in state["travellers"]:
        if t["PASSENGER_ID"] not in rooms:
            errors.append(f"Choose a stateroom for {t['FULL_NAME']}.")
    for room_no, used in sorted(paying_beds_used(state, rooms).items()):
        beds = state["available"][room_no]["BEDS"]
        if used > beds:
            errors.append(
                f"Room {room_no} sleeps {beds} guest{'s' if beds != 1 else ''} aged 5 or over; "
                f"you assigned {used}. Children under 5 don't need a bed."
            )
    return errors


def paying_beds_used(state: dict[str, Any], rooms: dict[int, int]) -> dict[int, int]:
    """Guests aged 5+ per chosen room (under-5s share a bed, docs/01 B2 #17)."""
    used: dict[int, int] = {room: 0 for room in rooms.values()}
    for t in state["travellers"]:
        room = rooms.get(t["PASSENGER_ID"])
        if room is not None and t["AGE"] >= billing.FREE_FARE_AGE:
            used[room] += 1
    return used


def travellers_ok(state: dict[str, Any]) -> bool:
    return not traveller_errors(state["travellers"])


def rooms_ok(state: dict[str, Any]) -> bool:
    return travellers_ok(state) and not room_errors(state, state["rooms"])


# --------------------------------------------------------------------------- quote


def quote(state: dict[str, Any]) -> dict[str, Any]:
    """Itemized bill for the draft, computed on the server from ids only."""
    members = []
    for t in state["travellers"]:
        room = state["available"][state["rooms"][t["PASSENGER_ID"]]]
        members.append(
            {
                "name": t["FULL_NAME"],
                "age": t["AGE"],
                "room_no": room["ROOM_NO"],
                "nightly_fare": room["NIGHTLY_PER_GUEST"],
                "packages": [
                    {
                        "name": state["catalog"][k]["PACKAGE_NAME"],
                        "price": state["catalog"][k]["PRICE"],
                        "basis": state["catalog"][k]["CHARGE_BASIS"],
                    }
                    for k in state["packages"].get(t["PASSENGER_ID"], [])
                ],
            }
        )
    result = billing.quote(state["trip"]["NIGHTS"], members)
    for line, member in zip(result["lines"], members):
        line["room_no"] = member["room_no"]
    return result
