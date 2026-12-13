"""Readable audit entries for people (ADM-03): plain action names and a field-by-field
before/after table. The stored JSON is unchanged and still shown on request."""

import re
from typing import Any

from cruises import staff_queries
from payments.methods import PAYMENT_METHODS

# Every ACTION_TYPE the application writes. Unknown codes fall back to the code in words.
ACTION_LABELS = {
    "ACCOUNT_REGISTERED": "Customer registered",
    "ACTIVITY_UPDATE": "Activity changed",
    "BOOKING_CANCEL": "Reservation canceled",
    "BOOKING_CREATE": "Reservation booked",
    "BOOKING_EDIT": "Reservation changed",
    "DATA_LOAD": "Initial data loaded",
    "EMAIL_VERIFIED": "Email confirmed",
    "ITINERARY_UPDATE": "Itinerary changed",
    "PACKAGE_ADD": "Packages added",
    "PASSWORD_CHANGED": "Password changed",
    "PASSWORD_RESET": "Password set or reset",
    "PAYMENT_RECORD": "Payment recorded",
    "PAYMENT_RECORDED": "Payment recorded",
    "PORT_CREATE": "Port added",
    "PORT_DELETE": "Port deleted",
    "PORT_UPDATE": "Port changed",
    "PROFILE_UPDATED": "Profile changed",
    "RESTAURANT_UPDATE": "Restaurant changed",
    "ROLE_CHANGE": "Staff role changed",
    "STAFF_CREATE": "Staff account created",
    "STANDARD_PRICES_UPDATE": "Standard rates changed",
    "STATEROOM_TYPE_IMAGE_UPDATE": "Room type photo changed",
    "TRAVELER_CREATE": "Traveler added",
    "TRAVELER_DELETE": "Traveler deleted",
    "TRAVELER_UPDATE": "Traveler changed",
    "TRIP_CANCEL": "Cruise canceled",
    "TRIP_CLOSE": "Cruise sales closed",
    "TRIP_COMPLETE": "Cruise completed",
    "TRIP_CREATE": "Draft cruise created",
    "TRIP_DELETE": "Draft cruise deleted",
    "TRIP_FARES_LOAD": "Fares loaded from standard rates",
    "TRIP_FARES_UPDATE": "Fares changed",
    "TRIP_IMAGE_UPDATE": "Cruise photo changed",
    "TRIP_PUBLISH": "Cruise published",
    "TRIP_UPDATE": "Cruise renamed",
    "USER_ACTIVATE": "Account activated",
    "USER_DEACTIVATE": "Account deactivated",
}

# The kind of record an entry is about (ENTITY_TYPE).
ENTITY_LABELS = {
    "ACTIVITY_TYPE": "Activity",
    "DATASET": "Data",
    "PASSENGER": "Traveler",
    "PORT": "Port",
    "RESTAURANT": "Restaurant",
    "STANDARD_PRICES": "Standard rates",
    "STATEROOM_TYPE": "Room type",
    "TRIP": "Cruise",
    "TRIP_GROUP": "Reservation",
    "USER": "Account",
}

# Stored codes shown as words; other values are shown as stored.
VALUE_LABELS = {
    "CUSTOMER": "Customer",
    "EMPLOYEE": "Employee",
    "DRAFT": "Draft",
    "OPEN": "Open",
    "CLOSED": "Closed",
    "COMPLETED": "Completed",
    "CANCELLED": "Canceled",
    "RESERVED": "Reserved",
    "ONLINE": "Online",
    "OFFLINE": "Offline",
    **PAYMENT_METHODS,
}

_FARE_CELL = re.compile(r"^(\d+):([A-Z]+)$")  # "1:FWD" = room type 1, Forward side
_MONEY_WORDS = re.compile(r"price|amount|total|balance|paid|charge|fare|rate|cost", re.I)
_DECIMAL = re.compile(r"^-?\d+(\.\d+)?$")
SUMMARY_LIMIT = 3  # changes spelled out in the summary card; the table has the rest


def action_label(code: str) -> str:
    return ACTION_LABELS.get(code) or code.replace("_", " ").capitalize()


def entity_label(code: str) -> str:
    return ENTITY_LABELS.get(code) or code.replace("_", " ").capitalize()


def _cell_names() -> dict[str, str]:
    types = {str(t["STATEROOM_TYPE_ID"]): t["TYPE_NAME"] for t in staff_queries.fare_room_types()}
    sides = {s["SIDE_CODE"]: s["SIDE_NAME"] for s in staff_queries.ship_sides()}
    return {f"{t}:{s}": f"{tn}, {sn}" for t, tn in types.items() for s, sn in sides.items()}


def _label(key: str, cells: dict[str, str]) -> str:
    if _FARE_CELL.match(key):
        return cells.get(key, key)
    return key.replace("_", " ").capitalize()


def _value(value: Any) -> str:
    if value is None or value == "" or value == [] or value == {}:
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, str) and value in VALUE_LABELS:
        return VALUE_LABELS[value]
    if isinstance(value, list):
        if all(isinstance(v, dict) for v in value):
            return "; ".join(", ".join(f"{_label(k, {})}: {_value(v)}" for k, v in sorted(item.items())) for item in value)
        return ", ".join(_value(v) for v in value)
    if isinstance(value, dict):
        return ", ".join(f"{_label(k, {})}: {_value(v)}" for k, v in sorted(value.items()))
    return str(value)


def _flatten(data: Any, cells: dict[str, str], prefix: str = "") -> dict[str, str]:
    """{"prices": {"1:FWD": "330.00"}} -> {"Prices › Haven Suite, Forward": "330.00"}."""
    if not isinstance(data, dict):
        return {prefix or "Value": _value(data)} if data is not None else {}
    rows: dict[str, str] = {}
    for key, value in data.items():
        label = f"{prefix} › {_label(key, cells)}" if prefix else _label(key, cells)
        if isinstance(value, dict) and value:
            rows.update(_flatten(value, cells, label))
        else:
            rows[label] = _money(label, _value(value))
    return rows


def _money(label: str, text: str) -> str:
    """"330.00" under a price-like field reads as "$330.00"."""
    if _MONEY_WORDS.search(label) and _DECIMAL.match(text):
        return f"${float(text):,.2f}"
    return text


def change_rows(old: Any, new: Any) -> list[dict[str, Any]]:
    """One row per field: label, before, after, changed. Unchanged fields come last."""
    cells = _cell_names()
    before, after = _flatten(old, cells), _flatten(new, cells)
    rows = [
        {
            "field": field,
            "before": before.get(field, "—"),
            "after": after.get(field, "—"),
            "changed": before.get(field) != after.get(field),
        }
        for field in sorted(set(before) | set(after))
    ]
    return sorted(rows, key=lambda r: not r["changed"])


def change_summary(rows: list[dict[str, Any]], limit: int = SUMMARY_LIMIT) -> dict[str, Any]:
    """Plain sentences for the changed fields, e.g. "Haven Suite, Forward: $330.00 → $350.00".

    Only the last part of a nested label is used ("Prices › Haven Suite, Forward" reads as
    "Haven Suite, Forward"); the full label stays in the table below.
    """
    changed = [r for r in rows if r["changed"]]
    lines = [f"{r['field'].split(' › ')[-1]}: {r['before']} → {r['after']}" for r in changed[:limit]]
    return {"lines": lines, "more": max(len(changed) - limit, 0)}
