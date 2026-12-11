"""Traveller profile changes (CUS-02; docs/01 B3, docs/03 F3, docs/04 O5).

The only code that writes GSC_PASSENGER for customers. Each change is one transaction:

1. lock the passenger row (``lock_passengers``, SELECT ... FOR UPDATE),
2. check the signed-in customer manages it (otherwise "not found", so ids can't be probed),
3. check reservation membership with a current read under that lock,
4. write the change and its audit row together.

Rules: the date of birth cannot change, and the profile cannot be deleted, while the
traveller is a member of any reservation (age drives fares and package eligibility).
Cancelled reservations have their members removed, so they no longer count.

Lock order (docs/04 O5): only the passenger row is locked here, and nothing waits for a
trip while holding it. Booking locks the trip first and then the passengers, so the two
can wait for each other briefly but never deadlock.

The audit row names the fields that changed, not their values, to avoid copying personal
data into the log (docs/01 B8).
"""

from typing import Any

from core.audit import entity_key, write_audit
from core.db import execute, fetch_one, fetch_value, insert
from core.errors import Conflict, NotFound, ValidationFailed
from core.transactions import lock_passengers, run_transaction

# Original NUMBER(8) domain: kept as a service rule because MySQL allows no CHECK on an
# AUTO_INCREMENT column (docs/02 D3).
MAX_PASSENGER_ID = 99_999_999

# Form field -> column. Fixed identifiers only; values are always bound parameters.
COLUMNS = {
    "first_name": "FIRST_NAME",
    "middle_name": "MIDDLE_NAME",
    "last_name": "LAST_NAME",
    "dob": "DOB",
    "gender": "GENDER",
    "nationality": "NATIONALITY",
    "street_address": "STREET_ADDRESS",
    "city": "CITY",
    "state": "STATE",
    "postal_code": "POSTAL_CODE",
    "country_code": "COUNTRY_CODE",
    "email": "EMAIL",
    "phone": "PHONE",
}

DOB_LOCKED = "Date of birth can't change while this traveller is on a reservation."
IN_USE = "This traveller is on a reservation, so the profile can't be deleted."


def _values(data: dict[str, Any]) -> list[Any]:
    return [data.get(field) for field in COLUMNS]


def _lock_owned(actor_id: int, passenger_id: int) -> None:
    """Lock the profile and confirm this customer manages it; anything else is 'not found'."""
    try:
        row = lock_passengers([passenger_id])[passenger_id]
    except NotFound:
        raise NotFound("Traveller not found.") from None
    if row["MANAGED_BY_USER_ID"] != actor_id:
        raise NotFound("Traveller not found.")


def _reservation_count(passenger_id: int) -> int:
    return fetch_value(
        "SELECT COUNT(*) FROM GSC_GROUP_MEMBER WHERE PASSENGER_ID = %s", [passenger_id]
    )


def create_traveller(actor_id: int, data: dict[str, Any]) -> int:
    """Insert a profile managed by ``actor_id``; return its new PASSENGER_ID."""
    columns = ", ".join(COLUMNS.values())
    placeholders = ", ".join(["%s"] * (len(COLUMNS) + 1))

    def work() -> int:
        passenger_id = insert(
            f"INSERT INTO GSC_PASSENGER ({columns}, MANAGED_BY_USER_ID) VALUES ({placeholders})",
            [*_values(data), actor_id],
        )
        if passenger_id > MAX_PASSENGER_ID:  # raising rolls the insert back
            raise ValidationFailed("No more traveller profiles can be created.", code="id_exhausted")
        write_audit(
            actor_id=actor_id,
            action_type="TRAVELLER_CREATE",
            entity_type="PASSENGER",
            entity_key=entity_key(passenger=passenger_id),
            new={"fields": sorted(f for f in COLUMNS if data.get(f) is not None)},
        )
        return passenger_id

    return run_transaction(work)


def update_traveller(actor_id: int, passenger_id: int, data: dict[str, Any]) -> list[str]:
    """Save changed fields; return their names (empty if nothing changed)."""

    def work() -> list[str]:
        _lock_owned(actor_id, passenger_id)
        current = fetch_one(
            f"SELECT {', '.join(COLUMNS.values())} FROM GSC_PASSENGER WHERE PASSENGER_ID = %s",
            [passenger_id],
        )
        changed = [f for f, col in COLUMNS.items() if current[col] != data.get(f)]
        if not changed:
            return []
        if "dob" in changed and _reservation_count(passenger_id):
            raise ValidationFailed(DOB_LOCKED, code="dob_locked")
        assignments = ", ".join(f"{COLUMNS[f]} = %s" for f in changed)
        execute(
            f"UPDATE GSC_PASSENGER SET {assignments} WHERE PASSENGER_ID = %s",
            [*(data.get(f) for f in changed), passenger_id],
        )
        write_audit(
            actor_id=actor_id,
            action_type="TRAVELLER_UPDATE",
            entity_type="PASSENGER",
            entity_key=entity_key(passenger=passenger_id),
            new={"changed_fields": changed},
        )
        return changed

    return run_transaction(work)


def delete_traveller(actor_id: int, passenger_id: int) -> None:
    """Delete a profile that is on no reservation."""

    def work() -> None:
        _lock_owned(actor_id, passenger_id)
        if _reservation_count(passenger_id):
            raise Conflict(IN_USE, code="traveller_in_use")
        execute("DELETE FROM GSC_PASSENGER WHERE PASSENGER_ID = %s", [passenger_id])
        write_audit(
            actor_id=actor_id,
            action_type="TRAVELLER_DELETE",
            entity_type="PASSENGER",
            entity_key=entity_key(passenger=passenger_id),
            old={"deleted": True},
        )

    run_transaction(work)
