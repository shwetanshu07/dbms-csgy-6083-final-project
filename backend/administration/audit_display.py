"""Readable audit entries for people (ADM-03): plain action names and a field-by-field
before/after table. The stored JSON is unchanged and still shown on request."""

import re
from datetime import date, datetime, time
from typing import Any

from cruises import staff_queries
from payments.methods import PAYMENT_METHODS

from . import queries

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

# Stored field names shown as words. Others are turned into words automatically
# ("street_address" -> "Street address").
FIELD_LABELS = {
    "added": "Packages added",
    "boarding_start": "Boarding starts",
    "changed_fields": "Fields changed",
    "country_code": "Country",
    "disembark_end": "Disembarkation ends",
    "dob": "Date of birth",
    "fields": "Fields entered",
    "fixed": "Fixed adjustment",
    "group_no": "Reservation no.",
    "is_active": "Active",
    "meal_ids": "Meals",
    "members": "Travelers",
    "package_id": "Package",
    "passenger_count": "Travelers",
    "passenger_id": "Traveler",
    "payment_id": "Payment no.",
    "port_id": "Port",
    "pct": "Percentage adjustment",
    "room_no": "Room",
    "stops": "Stops",
    "total_due": "Total due",
    "trip_id": "Cruise",
}

# Fields holding money. Counts such as "fares": 28 (number of fare cells) are whole numbers
# and are never shown as dollars; amounts are stored with decimals.
MONEY_FIELDS = {"amount", "balance", "fixed", "paid", "price", "total_due"}
MONEY_GROUPS = {"fares", "prices"}  # {"fares": {"1:FWD": 330.00}}: every cell is money

# Fields holding the ID of another row, shown by that row's name.
ID_FIELDS = {"passenger_id": "passenger", "port_id": "port", "package_id": "package", "trip_id": "trip"}
ID_LIST_FIELDS = {"meal_ids": "meal"}
COUNT_FIELDS = {"fares": "fare", "stops": "stop"}  # {"fares": 28} -> "28 fares"

_FARE_CELL = re.compile(r"^(\d+):([A-Z]+)$")  # "1:FWD" = room type 1, Forward side
_DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME = re.compile(r"^\d{2}:\d{2}(:\d{2})?$")
SUMMARY_LIMIT = 3  # changes spelled out in the summary card; the table has the rest


def action_label(code: str) -> str:
    return ACTION_LABELS.get(code) or code.replace("_", " ").capitalize()


def entity_label(code: str) -> str:
    return ENTITY_LABELS.get(code) or code.replace("_", " ").capitalize()


def field_label(key: str) -> str:
    return FIELD_LABELS.get(key) or key.replace("_", " ").capitalize()


class _Context:
    """What one entry needs to read well: fare cell names and the names behind its IDs."""

    def __init__(self, *payloads: Any):
        ids: dict[str, set[int]] = {kind: set() for kind in (*ID_FIELDS.values(), *ID_LIST_FIELDS.values())}
        for payload in payloads:
            _collect_ids(payload, ids)
        self.names = queries.names_for(ids)
        self._cells: dict[str, str] | None = None

    def cell(self, key: str) -> str:
        if self._cells is None:
            types = {str(t["STATEROOM_TYPE_ID"]): t["TYPE_NAME"] for t in staff_queries.fare_room_types()}
            sides = {s["SIDE_CODE"]: s["SIDE_NAME"] for s in staff_queries.ship_sides()}
            self._cells = {f"{t}:{s}": f"{tn}, {sn}" for t, tn in types.items() for s, sn in sides.items()}
        return self._cells.get(key, key)

    def name(self, kind: str, value: Any) -> str:
        found = self.names.get(kind, {}).get(value) if isinstance(value, int) else None
        if found:
            return found
        what = {"passenger": "Traveler", "port": "Port", "package": "Package", "trip": "Cruise", "meal": "Meal"}[kind]
        return f"{what} #{value} (deleted)" if isinstance(value, int) else str(value)


def _collect_ids(data: Any, ids: dict[str, set[int]]) -> None:
    if isinstance(data, dict):
        for key, value in data.items():
            if key in ID_FIELDS and isinstance(value, int) and not isinstance(value, bool):
                ids[ID_FIELDS[key]].add(value)
            elif key in ID_LIST_FIELDS and isinstance(value, list):
                ids[ID_LIST_FIELDS[key]].update(v for v in value if isinstance(v, int))
            else:
                _collect_ids(value, ids)
    elif isinstance(data, list):
        for item in data:
            _collect_ids(item, ids)


def _when(text: str) -> str | None:
    """ISO dates and times as people write them; None if the text is not one."""
    try:
        if _DATETIME.match(text):
            moment = datetime.fromisoformat(text.replace(" ", "T"))
            return f"{moment:%b} {moment.day}, {moment.year}, {_clock(moment.time())} UTC"
        if _DATE.match(text):
            day = date.fromisoformat(text)
            return f"{day:%b} {day.day}, {day.year}"
        if _TIME.match(text):
            return _clock(time.fromisoformat(text))
    except ValueError:
        return None
    return None


def _clock(moment: time) -> str:
    hour = moment.hour % 12 or 12
    return f"{hour}:{moment.minute:02d} {'AM' if moment.hour < 12 else 'PM'}"


def _is_money(key: str, value: Any, group: str = "") -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return False
    text = str(value)
    if not re.match(r"^-?\d+\.\d+$", text) and not isinstance(value, float):
        return False  # whole numbers are counts, not amounts
    return key in MONEY_FIELDS or group in MONEY_GROUPS


def _item(data: dict[str, Any], ctx: _Context) -> str:
    """One element of a list of records, e.g. a traveler and room, or a port stop."""
    if "port_id" in data and "arrival" in data:
        return f"{ctx.name('port', data['port_id'])} (arrives {_value('arrival', data['arrival'], ctx)}, departs {_value('departure', data.get('departure'), ctx)})"
    if "passenger_id" in data and "room_no" in data:
        return f"{ctx.name('passenger', data['passenger_id'])}, room {data['room_no']}"
    if "package_id" in data and "passenger_id" in data:
        return f"{ctx.name('package', data['package_id'])} for {ctx.name('passenger', data['passenger_id'])}"
    return ", ".join(f"{field_label(k)}: {_value(k, v, ctx)}" for k, v in sorted(data.items()))


def _value(key: str, value: Any, ctx: _Context, group: str = "") -> str:
    if value is None or value == "" or value == [] or value == {}:
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if key in ID_FIELDS and isinstance(value, int):
        return ctx.name(ID_FIELDS[key], value)
    if key in ID_LIST_FIELDS and isinstance(value, list):
        return ", ".join(ctx.name(ID_LIST_FIELDS[key], v) for v in value)
    if key in ("fields", "changed_fields") and isinstance(value, list):
        return ", ".join(field_label(str(v)) for v in value)
    if key in COUNT_FIELDS and isinstance(value, int) and not isinstance(value, bool):
        return f"{value} {COUNT_FIELDS[key]}{'' if value == 1 else 's'}"
    if _is_money(key, value, group):
        return f"${float(value):,.2f}"
    if key == "pct" and isinstance(value, (int, float)):
        return f"{float(value):g}%"
    if isinstance(value, str):
        return VALUE_LABELS.get(value) or _when(value) or value
    if isinstance(value, list):
        if all(isinstance(v, dict) for v in value):
            return "; ".join(_item(v, ctx) for v in value)
        return ", ".join(_value(key, v, ctx) for v in value)
    if isinstance(value, dict):
        return _item(value, ctx)
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _flatten(data: Any, ctx: _Context, prefix: str = "", group: str = "") -> dict[str, str]:
    """{"prices": {"1:FWD": 330.0}} -> {"Prices › Haven Suite, Forward": "$330.00"}."""
    if not isinstance(data, dict):
        return {prefix or "Value": _value("", data, ctx)} if data is not None else {}
    rows: dict[str, str] = {}
    for key, value in data.items():
        name = ctx.cell(key) if _FARE_CELL.match(key) else field_label(key)
        label = f"{prefix} › {name}" if prefix else name
        if isinstance(value, dict) and value:
            rows.update(_flatten(value, ctx, label, key))
        else:
            rows[label] = _value(key, value, ctx, group)
    return rows


def change_rows(old: Any, new: Any) -> list[dict[str, Any]]:
    """One row per field: label, before, after and its kind.

    kind is "changed" (recorded on both sides, different), "added" (only after),
    "removed" (only before) or "same". A field that only one side recorded is shown on
    that side only, never as a change to or from "—".
    """
    ctx = _Context(old, new)
    before, after = _flatten(old, ctx), _flatten(new, ctx)
    for side, other in ((before, after), (after, before)):
        # {"fares": null} next to {"fares": {...}}: the empty group is not a separate field.
        for label in [k for k, v in side.items() if v == "—" and any(o.startswith(f"{k} › ") for o in other)]:
            del side[label]
    rows = []
    for field in sorted(set(before) | set(after)):
        if field in before and field in after:
            kind = "same" if before[field] == after[field] else "changed"
        else:
            kind = "added" if field in after else "removed"
        rows.append(
            {
                "field": field,
                "before": before.get(field, ""),
                "after": after.get(field, ""),
                "kind": kind,
                "changed": kind != "same",
            }
        )
    order = {"changed": 0, "added": 1, "removed": 2, "same": 3}
    return sorted(rows, key=lambda r: order[r["kind"]])


def change_summary(rows: list[dict[str, Any]], limit: int = SUMMARY_LIMIT) -> dict[str, Any]:
    """Plain sentences for the summary card, changes first, then newly recorded values:
    "Haven Suite, Forward: $330.00 → $350.00", "Status: Canceled".

    Only the last part of a nested label is used ("Prices › Haven Suite, Forward" reads as
    "Haven Suite, Forward"); the full label stays in the table below.
    """
    lines = []
    for r in rows:
        name = r["field"].split(" › ")[-1]
        if r["kind"] == "changed":
            lines.append(f"{name}: {r['before']} → {r['after']}")
        elif r["kind"] == "added":
            lines.append(f"{name}: {r['after']}")
    return {"lines": lines[:limit], "more": max(len(lines) - limit, 0)}
