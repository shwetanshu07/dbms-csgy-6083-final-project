"""Trip changes made by operations staff (OPS-02 to OPS-04; docs/01 B4, docs/03 F6).

The only code that writes GSC_TRIP, GSC_TRIP_PORT_STOP and GSC_TRIP_STATEROOM_PRICE.

Draft edits (create, rename, stops, delete) are one transaction each:
1. lock the trip row (``lock_trips``, SELECT ... FOR UPDATE), the same lock bookings take,
2. check it is still a DRAFT (published itineraries and fares never change),
3. write, then let the database re-check the rules (GSC_SP_CHECK_ITINERARY): a SIGNAL
   rolls the whole change back,
4. audit in the same transaction.
Drafts may overlap other trips, so draft edits take no schedule lock (docs/04 O4).
Publication and every later status change do: see the lifecycle section at the end.

The actor id is the signed-in user's id from the session, never request data.
"""

import datetime
from decimal import Decimal
from typing import Any

from core import images
from core.audit import entity_key, write_audit
from core.db import call_procedure, execute, fetch_all, fetch_value, insert
from core.errors import Conflict, ValidationFailed
from core.transactions import SCHEDULE_LOCK, lock_trips, named_lock, run_transaction

# Original NUMBER(6) TRIP_ID and NUMBER(2) STOP_SEQ domains: service rules, because MySQL
# allows no CHECK on an AUTO_INCREMENT column (docs/02 D3).
MAX_TRIP_ID = 999_999
MAX_STOPS = 99

# GSC_TRIP_STATEROOM_PRICE.PRICE is DECIMAL(8,2) with CHECK (PRICE > 0).
CENT = Decimal("0.01")
MIN_FARE = CENT
MAX_FARE = Decimal("999999.99")

NOT_DRAFT = "Only a draft cruise can be changed. A published itinerary and its fares are fixed."


def _utc_naive(value: datetime.datetime) -> datetime.datetime:
    """Stored DATETIMEs are UTC without a zone (docs/05 T2)."""
    if value.tzinfo is not None:
        value = value.astimezone(datetime.UTC).replace(tzinfo=None)
    return value.replace(second=0, microsecond=0)


def _lock_draft(trip_id: int) -> dict[str, Any]:
    trip = lock_trips([trip_id])[trip_id]
    if trip["TRIP_STATUS"] != "DRAFT":
        raise Conflict(NOT_DRAFT, code="not_draft")
    return trip


def _stops(trip_id: int) -> list[dict[str, Any]]:
    """The trip's stops in sequence order, as plain values (also the audit format)."""
    return [
        {"port_id": r["PORT_ID"], "arrival": r["ARRIVAL_DT"], "departure": r["DEPARTURE_DT"]}
        for r in fetch_all(
            "SELECT PORT_ID, ARRIVAL_DT, DEPARTURE_DT FROM GSC_TRIP_PORT_STOP "
            "WHERE TRIP_ID = %s ORDER BY STOP_SEQ",
            [trip_id],
        )
    ]


# --------------------------------------------------------------------------- drafts


def create_draft(actor_id: int, name: str) -> int:
    """Insert a DRAFT trip; return its database-generated TRIP_ID."""

    def work() -> int:
        trip_id = insert("INSERT INTO GSC_TRIP (TRIP_NAME, TRIP_STATUS) VALUES (%s, 'DRAFT')", [name])
        if trip_id > MAX_TRIP_ID:  # raising rolls the insert back
            raise ValidationFailed("Trip numbers are used up (they stop at 999999).", code="id_exhausted")
        write_audit(
            actor_id=actor_id,
            action_type="TRIP_CREATE",
            entity_type="TRIP",
            entity_key=entity_key(trip=trip_id),
            new={"name": name, "status": "DRAFT"},
        )
        return trip_id

    return run_transaction(work)


def rename_draft(actor_id: int, trip_id: int, name: str) -> bool:
    """Rename a draft; return False when the name did not change."""

    def work() -> bool:
        trip = _lock_draft(trip_id)
        if trip["TRIP_NAME"] == name:
            return False
        execute("UPDATE GSC_TRIP SET TRIP_NAME = %s WHERE TRIP_ID = %s", [name, trip_id])
        write_audit(
            actor_id=actor_id,
            action_type="TRIP_UPDATE",
            entity_type="TRIP",
            entity_key=entity_key(trip=trip_id),
            old={"name": trip["TRIP_NAME"]},
            new={"name": name},
        )
        return True

    return run_transaction(work)


def delete_draft(actor_id: int, trip_id: int) -> None:
    """Delete a draft with its stops, fares and photo (docs/01 B4: drafts only, unreferenced)."""

    def work() -> str | None:
        trip = _lock_draft(trip_id)
        image = fetch_value("SELECT IMAGE_PATH FROM GSC_TRIP WHERE TRIP_ID = %s", [trip_id])
        if fetch_value("SELECT COUNT(*) FROM GSC_TRIP_GROUP WHERE TRIP_ID = %s", [trip_id]):
            raise Conflict("This cruise has reservations, so it can't be deleted.", code="trip_in_use")
        old = {
            "name": trip["TRIP_NAME"],
            "stops": _stops(trip_id),
            "fares": fetch_value("SELECT COUNT(*) FROM GSC_TRIP_STATEROOM_PRICE WHERE TRIP_ID = %s", [trip_id]),
        }
        # Children first (FK order), then the trip.
        execute("DELETE FROM GSC_TRIP_STATEROOM_PRICE WHERE TRIP_ID = %s", [trip_id])
        execute("DELETE FROM GSC_TRIP_PORT_STOP WHERE TRIP_ID = %s", [trip_id])
        execute("DELETE FROM GSC_TRIP WHERE TRIP_ID = %s", [trip_id])
        write_audit(
            actor_id=actor_id,
            action_type="TRIP_DELETE",
            entity_type="TRIP",
            entity_key=entity_key(trip=trip_id),
            old=old,
        )
        return image

    images.replace(None, work)  # the photo file goes once the row is gone


# --------------------------------------------------------------------------- photo

# A finished or canceled cruise is history; its photo stays as it was.
PHOTO_LOCKED = ("COMPLETED", "CANCELLED")


def set_photo(actor_id: int, trip_id: int, upload) -> bool:
    """Set, replace (``upload``) or remove (``upload=None``) the cruise photo.

    Allowed on drafts and on published cruises: a photo is not part of the frozen
    itinerary or fares. Returns False when there was nothing to remove.
    """
    new_path = images.save_image(upload, "trips", trip_id) if upload else None

    def work() -> str | None:
        trip = lock_trips([trip_id])[trip_id]
        if trip["TRIP_STATUS"] in PHOTO_LOCKED:
            raise Conflict(
                f"This cruise is {STATUS_WORDS[trip['TRIP_STATUS']]}, so its photo can't change.", code="bad_status"
            )
        old = fetch_value("SELECT IMAGE_PATH FROM GSC_TRIP WHERE TRIP_ID = %s", [trip_id])
        if old is None and new_path is None:
            return None
        execute("UPDATE GSC_TRIP SET IMAGE_PATH = %s WHERE TRIP_ID = %s", [new_path, trip_id])
        write_audit(
            actor_id=actor_id,
            action_type="TRIP_IMAGE_UPDATE",
            entity_type="TRIP",
            entity_key=entity_key(trip=trip_id),
            old={"image": old},
            new={"image": new_path},
        )
        return old

    return images.replace(new_path, work) is not None or new_path is not None


# --------------------------------------------------------------------------- itinerary


def _save_stops(actor_id: int, trip_id: int, change) -> None:
    """Apply ``change(stops) -> new stops`` to a locked draft and save the result.

    Stops are kept in time order: the new list is sorted by arrival and renumbered 1..n,
    then GSC_SP_CHECK_ITINERARY checks chronology on the written rows.
    """

    def work() -> None:
        _lock_draft(trip_id)
        old = _stops(trip_id)
        new = sorted(change([dict(s) for s in old]), key=lambda s: (s["arrival"], s["departure"]))
        if len(new) > MAX_STOPS:
            raise ValidationFailed(f"A cruise can have at most {MAX_STOPS} stops.", code="too_many_stops")
        execute("DELETE FROM GSC_TRIP_PORT_STOP WHERE TRIP_ID = %s", [trip_id])
        for seq, stop in enumerate(new, start=1):
            execute(
                "INSERT INTO GSC_TRIP_PORT_STOP (TRIP_ID, STOP_SEQ, PORT_ID, ARRIVAL_DT, DEPARTURE_DT) "
                "VALUES (%s, %s, %s, %s, %s)",
                [trip_id, seq, stop["port_id"], stop["arrival"], stop["departure"]],
            )
        call_procedure("GSC_SP_CHECK_ITINERARY", [trip_id])
        write_audit(
            actor_id=actor_id,
            action_type="ITINERARY_UPDATE",
            entity_type="TRIP",
            entity_key=entity_key(trip=trip_id),
            old={"stops": old},
            new={"stops": new},
        )

    run_transaction(work)


def _stop(port_id: int, arrival: datetime.datetime, departure: datetime.datetime) -> dict[str, Any]:
    stop = {"port_id": int(port_id), "arrival": _utc_naive(arrival), "departure": _utc_naive(departure)}
    if stop["departure"] <= stop["arrival"]:  # also GSC_CK_STOP_DEP_AFTER_ARR
        raise ValidationFailed("Departure must be after arrival.", code="stop_times")
    return stop


def _index(stops: list[dict[str, Any]], seq: int) -> int:
    if not 1 <= seq <= len(stops):
        raise ValidationFailed("That stop no longer exists. Reload the page.", code="no_stop")
    return seq - 1


def add_stop(actor_id: int, trip_id: int, port_id: int, arrival, departure) -> None:
    stop = _stop(port_id, arrival, departure)
    _save_stops(actor_id, trip_id, lambda stops: stops + [stop])


def update_stop(actor_id: int, trip_id: int, seq: int, port_id: int, arrival, departure) -> None:
    stop = _stop(port_id, arrival, departure)

    def change(stops):
        stops[_index(stops, seq)] = stop
        return stops

    _save_stops(actor_id, trip_id, change)


def remove_stop(actor_id: int, trip_id: int, seq: int) -> None:
    def change(stops):
        del stops[_index(stops, seq)]
        return stops

    _save_stops(actor_id, trip_id, change)


def move_stop(actor_id: int, trip_id: int, seq: int, direction: int) -> None:
    """Reorder: swap this stop's port with the next or previous stop's.

    The schedule slots (times) stay where they are, so the itinerary remains in time
    order; only which port is visited in each slot changes.
    """

    def change(stops):
        i = _index(stops, seq)
        j = i + direction
        if not 0 <= j < len(stops):
            raise ValidationFailed("That stop can't move further.", code="no_stop")
        stops[i]["port_id"], stops[j]["port_id"] = stops[j]["port_id"], stops[i]["port_id"]
        return stops

    _save_stops(actor_id, trip_id, change)


# --------------------------------------------------------------------------- fares

# A fare matrix maps (TYPE_ID, SIDE_CODE) to a nightly USD price per paying guest; a
# missing cell means "not offered" (docs/01 A#20). Audit rows store it as {"1:FWD": "330.00"}.
Fares = dict[tuple[int, str], Decimal]


def _fares(trip_id: int) -> Fares:
    return {
        (r["TYPE_ID"], r["SIDE_CODE"]): r["PRICE"]
        for r in fetch_all(
            "SELECT TYPE_ID, SIDE_CODE, PRICE FROM GSC_TRIP_STATEROOM_PRICE WHERE TRIP_ID = %s",
            [trip_id],
        )
    }


def _fares_json(fares: Fares) -> dict[str, str]:
    return {f"{t}:{s}": f"{p:.2f}" for (t, s), p in sorted(fares.items())}


def save_fares(actor_id: int, trip_id: int, fares: Fares) -> bool:
    """Replace a draft's fare matrix with ``fares``; return False when nothing changed.

    Side order is checked by GSC_SP_CHECK_TRIP_FARES on the written rows, the same check
    the standard loader and publication use; a SIGNAL rolls the whole save back.
    """
    fares = {(int(t), s): Decimal(p).quantize(CENT) for (t, s), p in fares.items()}
    for price in fares.values():
        if not MIN_FARE <= price <= MAX_FARE:
            raise ValidationFailed("Fares must be between $0.01 and $999,999.99.", code="fare_range")

    def work() -> bool:
        _lock_draft(trip_id)
        old = _fares(trip_id)
        if old == fares:
            return False
        execute("DELETE FROM GSC_TRIP_STATEROOM_PRICE WHERE TRIP_ID = %s", [trip_id])
        for (type_id, side), price in sorted(fares.items()):
            execute(
                "INSERT INTO GSC_TRIP_STATEROOM_PRICE (TRIP_ID, TYPE_ID, SIDE_CODE, PRICE) "
                "VALUES (%s, %s, %s, %s)",
                [trip_id, type_id, side, price],
            )
        call_procedure("GSC_SP_CHECK_TRIP_FARES", [trip_id])
        write_audit(
            actor_id=actor_id,
            action_type="TRIP_FARES_UPDATE",
            entity_type="TRIP",
            entity_key=entity_key(trip=trip_id),
            old={"fares": _fares_json(old)},
            new={"fares": _fares_json(fares)},
        )
        return True

    return run_transaction(work)


def load_standard(actor_id: int, trip_id: int, pct: Decimal, fixed: Decimal, replace: bool) -> int:
    """Copy the standard matrix into a draft, adjusted; return the number of fares.

    All rules, the trip lock and the audit row live in GSC_SP_LOAD_STANDARD_PRICES.
    """

    def work() -> int:
        result = call_procedure("GSC_SP_LOAD_STANDARD_PRICES", [actor_id, trip_id, pct, fixed, int(replace)])
        return result[-1][0]["FARE_COUNT"]

    return run_transaction(work)


# --------------------------------------------------------------------------- lifecycle (OPS-04)
#
# DRAFT -> OPEN -> CLOSED -> COMPLETED; DRAFT/OPEN/CLOSED -> CANCELLED (docs/01 B4).
# Every transition holds the CARE_SHIP_SCHEDULE named lock around its transaction (taken
# before it starts, released after it ends; docs/04 O4), then locks the trip row.


def _schedule_change(work):
    with named_lock(SCHEDULE_LOCK):
        return run_transaction(work)


def publish(actor_id: int, trip_id: int) -> None:
    """Open a draft for sale. Every rule, the trip lock and the audit row live in
    GSC_SP_PUBLISH_TRIP; a failed rule SIGNALs and nothing changes."""
    _schedule_change(lambda: call_procedure("GSC_SP_PUBLISH_TRIP", [actor_id, trip_id]))


def _transition(actor_id: int, trip_id: int, action: str, allowed: tuple[str, ...], new: str, check=None) -> None:
    def work() -> None:
        trip = lock_trips([trip_id])[trip_id]
        old = trip["TRIP_STATUS"]
        if old not in allowed:
            raise Conflict(
                f"This cruise is {STATUS_WORDS[old]}, so it can't be {LIFECYCLE_VERBS[new]}.", code="bad_status"
            )
        if check:
            check(trip)
        execute("UPDATE GSC_TRIP SET TRIP_STATUS = %s WHERE TRIP_ID = %s", [new, trip_id])
        write_audit(
            actor_id=actor_id,
            action_type=action,
            entity_type="TRIP",
            entity_key=entity_key(trip=trip_id),
            old={"status": old},
            new={"status": new},
        )

    _schedule_change(work)


LIFECYCLE_VERBS = {"CLOSED": "closed for sales", "COMPLETED": "marked completed", "CANCELLED": "canceled"}
STATUS_WORDS = {
    "DRAFT": "a draft",
    "OPEN": "open for sales",
    "CLOSED": "closed for sales",
    "COMPLETED": "completed",
    "CANCELLED": "canceled",
}


def close_sales(actor_id: int, trip_id: int) -> None:
    """OPEN -> CLOSED: no new bookings; existing ones can still be managed and paid."""
    _transition(actor_id, trip_id, "TRIP_CLOSE", ("OPEN",), "CLOSED")


def complete(actor_id: int, trip_id: int) -> None:
    """CLOSED -> COMPLETED, only once the last guest has disembarked."""

    def finished(trip):
        end = fetch_value("SELECT DISEMBARK_END FROM GSC_V_TRIP_SUMMARY WHERE TRIP_ID = %s", [trip_id])
        if end is None or end > fetch_value("SELECT UTC_TIMESTAMP()"):
            raise Conflict("A cruise can be completed only after its last disembarkation.", code="not_finished")

    _transition(actor_id, trip_id, "TRIP_COMPLETE", ("CLOSED",), "COMPLETED", finished)


def cancel(actor_id: int, trip_id: int) -> None:
    """DRAFT/OPEN/CLOSED -> CANCELLED, only with no active reservation (there are no
    refunds). The trip, its itinerary and fares stay as history."""

    def no_reservations(trip):
        active = fetch_value(
            "SELECT COUNT(*) FROM GSC_TRIP_GROUP WHERE TRIP_ID = %s AND BOOKING_STATUS = 'RESERVED'", [trip_id]
        )
        if active:
            raise Conflict(
                f"This cruise has {active} active reservation{'s' if active != 1 else ''}, so it can't be canceled.",
                code="has_reservations",
            )

    _transition(actor_id, trip_id, "TRIP_CANCEL", ("DRAFT", "OPEN", "CLOSED"), "CANCELLED", no_reservations)
