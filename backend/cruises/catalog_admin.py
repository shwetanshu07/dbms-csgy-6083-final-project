"""Port and catalog changes made by operations staff (OPS-01; docs/01 B6, B8, docs/03 F6).

The only code that writes GSC_PORT, GSC_RESTAURANT(_MEAL), GSC_ACTIVITY_TYPE/_UNIT and
GSC_STATEROOM_TYPE.IMAGE_PATH.
Each change is one transaction: lock the row (SELECT ... FOR UPDATE), re-check it, write,
and audit in the same transaction.

What can change (docs/03 F6, "safe descriptive edits"):
- Ports: create, edit every field, delete only while no itinerary stop uses it (the FK is
  RESTRICT too; this gives a clear message first).
- Restaurants: name, deck, hours and which meals they serve.
- Activities: name and the decks they are on.
Fixed, because they decide bills or are fixed business rules (docs/01 B2, B6): physical
rooms and room types (only a room type's photo can change), packages (price, basis, age)
and their restaurant links, and activity minimum ages (Part 1 assumption 24). Nothing
here creates or deletes those.

Lock order: these rows are never locked together with a trip, group or passenger, so no
lock-order conflict with bookings or schedule changes is possible (docs/04 O5).
"""

import datetime
from typing import Any

from core import images
from core.audit import entity_key, write_audit
from core.db import execute, fetch_all, fetch_one, fetch_value, insert
from core.errors import Conflict, NotFound, ValidationFailed
from core.transactions import run_transaction

# Original NUMBER(3) domain: a service rule, as MySQL allows no CHECK on AUTO_INCREMENT
# columns (docs/02 D3).
MAX_PORT_ID = 999

# Form field -> GSC_PORT column. Fixed identifiers only; values are bound parameters.
PORT_COLUMNS = {
    "port_name": "PORT_NAME",
    "street_address": "STREET_ADDRESS",
    "city": "CITY",
    "state": "STATE",
    "postal_code": "POSTAL_CODE",
    "country": "COUNTRY",
    "nearest_airport": "NEAREST_AIRPORT",
    "parking_spots": "PARKING_SPOTS",
}

PORT_IN_USE = "This port is on a cruise itinerary, so it can't be deleted."


def _changes(old: dict[str, Any], new: dict[str, Any]) -> tuple[dict, dict]:
    """Only the keys whose value changed, as (before, after)."""
    keys = [k for k in new if old.get(k) != new[k]]
    return {k: old.get(k) for k in keys}, {k: new[k] for k in keys}


# --------------------------------------------------------------------------- ports


def _lock_port(port_id: int) -> dict[str, Any]:
    columns = ", ".join(PORT_COLUMNS.values())
    row = fetch_one(f"SELECT {columns} FROM GSC_PORT WHERE PORT_ID = %s FOR UPDATE", [port_id])
    if row is None:
        raise NotFound("Port not found.")
    return {field: row[column] for field, column in PORT_COLUMNS.items()}


def create_port(actor_id: int, data: dict[str, Any]) -> int:
    """Insert a port; return its new database-generated PORT_ID."""
    values = {field: data[field] for field in PORT_COLUMNS}

    def work() -> int:
        port_id = insert(
            f"INSERT INTO GSC_PORT ({', '.join(PORT_COLUMNS.values())}) "
            f"VALUES ({', '.join(['%s'] * len(PORT_COLUMNS))})",
            list(values.values()),
        )
        if port_id > MAX_PORT_ID:  # raising rolls the insert back
            raise ValidationFailed("The port list is full (port numbers stop at 999).", code="id_exhausted")
        write_audit(
            actor_id=actor_id,
            action_type="PORT_CREATE",
            entity_type="PORT",
            entity_key=entity_key(port=port_id),
            new=values,
        )
        return port_id

    return run_transaction(work)


def update_port(actor_id: int, port_id: int, data: dict[str, Any]) -> bool:
    """Save a port's details; return False when nothing changed (no write, no audit)."""
    values = {field: data[field] for field in PORT_COLUMNS}

    def work() -> bool:
        old, new = _changes(_lock_port(port_id), values)
        if not new:
            return False
        assignments = ", ".join(f"{PORT_COLUMNS[field]} = %s" for field in new)
        execute(f"UPDATE GSC_PORT SET {assignments} WHERE PORT_ID = %s", [*new.values(), port_id])
        write_audit(
            actor_id=actor_id,
            action_type="PORT_UPDATE",
            entity_type="PORT",
            entity_key=entity_key(port=port_id),
            old=old,
            new=new,
        )
        return True

    return run_transaction(work)


def delete_port(actor_id: int, port_id: int) -> None:
    """Delete a port that no itinerary uses (docs/02 D5 item 5)."""

    def work() -> None:
        old = _lock_port(port_id)
        # Current read under the port lock: a draft saving a stop for this port has to
        # wait for us (its FK check needs this row), or has already committed.
        if fetch_value("SELECT COUNT(*) FROM GSC_TRIP_PORT_STOP WHERE PORT_ID = %s", [port_id]):
            raise Conflict(PORT_IN_USE, code="port_in_use")
        execute("DELETE FROM GSC_PORT WHERE PORT_ID = %s", [port_id])
        write_audit(
            actor_id=actor_id,
            action_type="PORT_DELETE",
            entity_type="PORT",
            entity_key=entity_key(port=port_id),
            old=old,
        )

    run_transaction(work)


# --------------------------------------------------------------------------- restaurants


def clock_text(value: Any) -> str:
    """A TIME value as HH:MM:SS text (datetime.time from Django, timedelta from raw MySQLdb)."""
    if isinstance(value, datetime.timedelta):
        seconds = int(value.total_seconds())
        return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
    return value.strftime("%H:%M:%S")


def update_restaurant(actor_id: int, restaurant_id: int, data: dict[str, Any]) -> bool:
    """Save a restaurant's name, deck, hours and meals; return False when nothing changed."""
    new_values = {
        "name": data["name"],
        "floor": int(data["floor"]),
        "open_time": clock_text(data["open_time"]),
        "close_time": clock_text(data["close_time"]),
        "meal_ids": sorted(int(m) for m in data["meal_ids"]),
    }
    if new_values["close_time"] <= new_values["open_time"]:
        raise ValidationFailed("Closing time must be after opening time.", code="hours")

    def work() -> bool:
        row = fetch_one(
            "SELECT RESTAURANT_NAME, FLOOR_NO, OPEN_TIME, CLOSE_TIME FROM GSC_RESTAURANT "
            "WHERE RESTAURANT_ID = %s FOR UPDATE",
            [restaurant_id],
        )
        if row is None:
            raise NotFound("Restaurant not found.")
        meals = fetch_all(
            "SELECT MEAL_TYPE_ID FROM GSC_RESTAURANT_MEAL WHERE RESTAURANT_ID = %s ORDER BY MEAL_TYPE_ID",
            [restaurant_id],
        )
        old_values = {
            "name": row["RESTAURANT_NAME"],
            "floor": row["FLOOR_NO"],
            "open_time": clock_text(row["OPEN_TIME"]),
            "close_time": clock_text(row["CLOSE_TIME"]),
            "meal_ids": [m["MEAL_TYPE_ID"] for m in meals],
        }
        old, new = _changes(old_values, new_values)
        if not new:
            return False
        execute(
            "UPDATE GSC_RESTAURANT SET RESTAURANT_NAME = %s, FLOOR_NO = %s, OPEN_TIME = %s, "
            "CLOSE_TIME = %s WHERE RESTAURANT_ID = %s",
            [new_values["name"], new_values["floor"], new_values["open_time"],
             new_values["close_time"], restaurant_id],
        )
        if "meal_ids" in new:
            execute("DELETE FROM GSC_RESTAURANT_MEAL WHERE RESTAURANT_ID = %s", [restaurant_id])
            for meal_id in new_values["meal_ids"]:
                execute(
                    "INSERT INTO GSC_RESTAURANT_MEAL (RESTAURANT_ID, MEAL_TYPE_ID) VALUES (%s, %s)",
                    [restaurant_id, meal_id],
                )
        write_audit(
            actor_id=actor_id,
            action_type="RESTAURANT_UPDATE",
            entity_type="RESTAURANT",
            entity_key=entity_key(restaurant=restaurant_id),
            old=old,
            new=new,
        )
        return True

    return run_transaction(work)


# --------------------------------------------------------------------------- activities


def update_activity(actor_id: int, activity_id: int, data: dict[str, Any]) -> bool:
    """Save an activity's name and decks; return False when nothing changed.

    The minimum age is not editable (Part 1 assumption 24: casino and night club 21+).
    """
    new_values = {"name": data["name"], "floors": sorted({int(f) for f in data["floors"]})}
    if not new_values["floors"]:
        raise ValidationFailed("Choose at least one deck.", code="no_deck")

    def work() -> bool:
        row = fetch_one(
            "SELECT ACTIVITY_NAME FROM GSC_ACTIVITY_TYPE WHERE ACTIVITY_TYPE_ID = %s FOR UPDATE",
            [activity_id],
        )
        if row is None:
            raise NotFound("Activity not found.")
        floors = fetch_all(
            "SELECT FLOOR_NO FROM GSC_ACTIVITY_UNIT WHERE ACTIVITY_TYPE_ID = %s ORDER BY FLOOR_NO",
            [activity_id],
        )
        old, new = _changes(
            {"name": row["ACTIVITY_NAME"], "floors": [f["FLOOR_NO"] for f in floors]}, new_values
        )
        if not new:
            return False
        if "name" in new:
            execute(
                "UPDATE GSC_ACTIVITY_TYPE SET ACTIVITY_NAME = %s WHERE ACTIVITY_TYPE_ID = %s",
                [new_values["name"], activity_id],
            )
        if "floors" in new:
            execute("DELETE FROM GSC_ACTIVITY_UNIT WHERE ACTIVITY_TYPE_ID = %s", [activity_id])
            for floor in new_values["floors"]:
                execute(
                    "INSERT INTO GSC_ACTIVITY_UNIT (ACTIVITY_TYPE_ID, FLOOR_NO) VALUES (%s, %s)",
                    [activity_id, floor],
                )
        write_audit(
            actor_id=actor_id,
            action_type="ACTIVITY_UPDATE",
            entity_type="ACTIVITY_TYPE",
            entity_key=entity_key(activity=activity_id),
            old=old,
            new=new,
        )
        return True

    return run_transaction(work)


# --------------------------------------------------------------------------- room type photos


def set_room_type_photo(actor_id: int, type_id: int, upload) -> bool:
    """Set, replace (``upload``) or remove (``upload=None``) a room type's photo.

    The photo is the only thing about a room type that can change (the type itself
    decides beds and bills). Returns False when there was nothing to remove.
    """
    new_path = images.save_image(upload, "rooms", type_id) if upload else None

    def work() -> str | None:
        row = fetch_one(
            "SELECT IMAGE_PATH FROM GSC_STATEROOM_TYPE WHERE STATEROOM_TYPE_ID = %s FOR UPDATE",
            [type_id],
        )
        if row is None:
            raise NotFound("Room type not found.")
        old = row["IMAGE_PATH"]
        if old is None and new_path is None:
            return None
        execute(
            "UPDATE GSC_STATEROOM_TYPE SET IMAGE_PATH = %s WHERE STATEROOM_TYPE_ID = %s",
            [new_path, type_id],
        )
        write_audit(
            actor_id=actor_id,
            action_type="STATEROOM_TYPE_IMAGE_UPDATE",
            entity_type="STATEROOM_TYPE",
            entity_key=entity_key(type=type_id),
            old={"image": old},
            new={"image": new_path},
        )
        return old

    return images.replace(new_path, work) is not None or new_path is not None
