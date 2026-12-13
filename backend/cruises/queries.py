"""Read-only catalog and cruise queries (DB-05, PUB-01 to PUB-03).

Everything goes through ``core.db`` with bound parameters. Public functions only ever
return OPEN trips whose boarding is still in the future, and never passenger,
reservation, payment or draft data (docs/01 B4).
"""

from typing import Any

from core.db import fetch_all, fetch_one, safe_order_by

# Rooms offered on a trip (a fare row exists for the room's type and side) that no active
# group occupies. Canceled groups have their assignments deleted; the status check is a
# second safeguard. Joins use both composite-key columns.
_AVAILABLE_ROOMS_CTE = """
WITH available AS (
  SELECT tp.TRIP_ID, r.STATEROOM_NO, r.TYPE_ID, r.SIDE_CODE, tp.PRICE, st.NUM_BED
  FROM GSC_TRIP_STATEROOM_PRICE tp
  JOIN GSC_STATEROOM r ON r.TYPE_ID = tp.TYPE_ID AND r.SIDE_CODE = tp.SIDE_CODE
  JOIN GSC_STATEROOM_TYPE st ON st.STATEROOM_TYPE_ID = r.TYPE_ID
  WHERE NOT EXISTS (
    SELECT 1
    FROM GSC_ROOM_ASSIGNMENT ra
    JOIN GSC_GROUP_MEMBER gm ON gm.PASSENGER_ID = ra.PASSENGER_ID AND gm.TRIP_ID = ra.TRIP_ID
    JOIN GSC_TRIP_GROUP g ON g.GROUP_NO = gm.GROUP_NO AND g.TRIP_ID = gm.TRIP_ID
    WHERE ra.TRIP_ID = tp.TRIP_ID
      AND ra.STATEROOM_NO = r.STATEROOM_NO
      AND g.BOOKING_STATUS = 'RESERVED'
  )
)
"""

_PUBLIC_TRIP_FILTER = (
    "ts.TRIP_STATUS = 'OPEN' AND ts.BOARDING_START > UTC_TIMESTAMP() AND ts.NIGHTS >= 1"
)
# Public = bookable: the booking wizard (bookings.queries) uses the same rule.
BOOKABLE_TRIP_FILTER = _PUBLIC_TRIP_FILTER
# Existing reservations can still change while sales are closed, until boarding (docs/01 B5).
CHANGEABLE_TRIP_FILTER = (
    "ts.TRIP_STATUS IN ('OPEN', 'CLOSED') AND ts.BOARDING_START > UTC_TIMESTAMP() AND ts.NIGHTS >= 1"
)

_TRIP_COLUMNS = (
    "ts.TRIP_ID, ts.TRIP_NAME, ts.START_PORT, ts.END_PORT, "
    "(ts.START_PORT_ID = ts.END_PORT_ID) AS IS_ROUND_TRIP, "
    "ts.BOARDING_START, ts.SAIL_DT, ts.DOCK_DT, ts.DISEMBARK_END, ts.NIGHTS, "
    "(SELECT t.IMAGE_PATH FROM GSC_TRIP t WHERE t.TRIP_ID = ts.TRIP_ID) AS IMAGE_PATH"
)

TRIP_SORTS = {
    "departure": "ts.SAIL_DT ASC",
    "-departure": "ts.SAIL_DT DESC",
    "price": "MIN_NIGHTLY_FARE ASC",
    "-price": "MIN_NIGHTLY_FARE DESC",
    "nights": "ts.NIGHTS ASC",
    "-nights": "ts.NIGHTS DESC",
}


def _with_bools(row: dict[str, Any]) -> dict[str, Any]:
    """MySQL returns comparisons as 0/1; expose them as real booleans."""
    if "IS_ROUND_TRIP" in row and row["IS_ROUND_TRIP"] is not None:
        row["IS_ROUND_TRIP"] = bool(row["IS_ROUND_TRIP"])
    return row


# --------------------------------------------------------------------------- catalogs


def list_ports() -> list[dict[str, Any]]:
    return fetch_all(
        "SELECT PORT_ID, PORT_NAME, STREET_ADDRESS, CITY, STATE, POSTAL_CODE, COUNTRY, "
        "NEAREST_AIRPORT, PARKING_SPOTS FROM GSC_PORT ORDER BY PORT_NAME, PORT_ID"
    )


def list_stateroom_types() -> list[dict[str, Any]]:
    """Room types with their physical room count and the floors they occupy."""
    return fetch_all(
        "SELECT st.STATEROOM_TYPE_ID, st.TYPE_NAME, st.SIZE_SQFT, st.NUM_BED, "
        "st.NUM_BATHROOM, st.NUM_BALCONY, st.IMAGE_PATH, COUNT(r.STATEROOM_NO) AS ROOM_COUNT, "
        "GROUP_CONCAT(DISTINCT r.FLOOR_NO ORDER BY r.FLOOR_NO) AS FLOORS "
        "FROM GSC_STATEROOM_TYPE st "
        "LEFT JOIN GSC_STATEROOM r ON r.TYPE_ID = st.STATEROOM_TYPE_ID "
        "GROUP BY st.STATEROOM_TYPE_ID "
        "ORDER BY st.SIZE_SQFT DESC, st.STATEROOM_TYPE_ID"
    )


def list_packages() -> list[dict[str, Any]]:
    """Packages with the restaurants each one covers (only Specialty Dining has any)."""
    return fetch_all(
        "SELECT k.PACKAGE_ID, k.PACKAGE_NAME, k.PRICE, k.CHARGE_BASIS, k.MIN_AGE, "
        "GROUP_CONCAT(r.RESTAURANT_NAME ORDER BY r.RESTAURANT_NAME SEPARATOR ', ') AS RESTAURANTS "
        "FROM GSC_PKG k "
        "LEFT JOIN GSC_PKG_RESTAURANT pr ON pr.PACKAGE_ID = k.PACKAGE_ID "
        "LEFT JOIN GSC_RESTAURANT r ON r.RESTAURANT_ID = pr.RESTAURANT_ID "
        "GROUP BY k.PACKAGE_ID "
        "ORDER BY k.PACKAGE_ID"
    )


def list_restaurants_with_meals() -> list[dict[str, Any]]:
    return fetch_all(
        "SELECT r.RESTAURANT_ID, r.RESTAURANT_NAME, r.FLOOR_NO, r.OPEN_TIME, r.CLOSE_TIME, "
        "GROUP_CONCAT(m.MEAL_NAME ORDER BY m.MEAL_TYPE_ID SEPARATOR ', ') AS MEALS "
        "FROM GSC_RESTAURANT r "
        "LEFT JOIN GSC_RESTAURANT_MEAL rm ON rm.RESTAURANT_ID = r.RESTAURANT_ID "
        "LEFT JOIN GSC_MEAL_TYPE m ON m.MEAL_TYPE_ID = rm.MEAL_TYPE_ID "
        "GROUP BY r.RESTAURANT_ID "
        "ORDER BY r.FLOOR_NO, r.RESTAURANT_NAME"
    )


def list_activities() -> list[dict[str, Any]]:
    """Activity types with the decks they are on. Informational only (docs/01 B6)."""
    return fetch_all(
        "SELECT a.ACTIVITY_TYPE_ID, a.ACTIVITY_NAME, a.MIN_AGE, "
        "GROUP_CONCAT(DISTINCT u.FLOOR_NO ORDER BY u.FLOOR_NO) AS FLOORS "
        "FROM GSC_ACTIVITY_TYPE a "
        "LEFT JOIN GSC_ACTIVITY_UNIT u ON u.ACTIVITY_TYPE_ID = a.ACTIVITY_TYPE_ID "
        "GROUP BY a.ACTIVITY_TYPE_ID "
        "ORDER BY a.ACTIVITY_NAME, a.ACTIVITY_TYPE_ID"
    )


def deck_directory() -> list[dict[str, Any]]:
    """Every deck with its staterooms, activities and restaurants (UNION ALL, docs/04 O2).

    Returns one dict per deck: ``{"FLOOR_NO": n, "ITEMS": [{"KIND", "NAME"}, ...]}``.
    """
    rows = fetch_all(
        "SELECT r.FLOOR_NO, 'Staterooms' AS KIND, "
        "CONCAT(st.TYPE_NAME, ' (', COUNT(*), ')') AS NAME "
        "FROM GSC_STATEROOM r JOIN GSC_STATEROOM_TYPE st ON st.STATEROOM_TYPE_ID = r.TYPE_ID "
        "GROUP BY r.FLOOR_NO, st.TYPE_NAME "
        "UNION ALL "
        "SELECT u.FLOOR_NO, 'Activity', a.ACTIVITY_NAME "
        "FROM GSC_ACTIVITY_UNIT u JOIN GSC_ACTIVITY_TYPE a ON a.ACTIVITY_TYPE_ID = u.ACTIVITY_TYPE_ID "
        "UNION ALL "
        "SELECT FLOOR_NO, 'Restaurant', RESTAURANT_NAME FROM GSC_RESTAURANT "
        "ORDER BY FLOOR_NO, KIND, NAME"
    )
    decks: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        decks.setdefault(row["FLOOR_NO"], []).append({"KIND": row["KIND"], "NAME": row["NAME"]})
    return [{"FLOOR_NO": floor, "ITEMS": items} for floor, items in sorted(decks.items())]


def list_public_ports() -> list[dict[str, Any]]:
    """Ports visited by at least one public cruise (search drop-downs)."""
    return fetch_all(
        "SELECT DISTINCT p.PORT_ID, p.PORT_NAME, p.COUNTRY "
        "FROM GSC_PORT p "
        "JOIN GSC_TRIP_PORT_STOP s ON s.PORT_ID = p.PORT_ID "
        "JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = s.TRIP_ID "
        f"WHERE {_PUBLIC_TRIP_FILTER} "
        "ORDER BY p.PORT_NAME, p.PORT_ID"
    )


# --------------------------------------------------------------------------- cruises

# Search filters (PUB-02, docs/01 B4). Keys are the validated values from
# cruises.forms.CruiseSearchForm. Trip filters go in WHERE; room filters go in the JOIN to
# the available-rooms CTE so type, beds and fare must all match the SAME room.
_TRIP_FILTERS = {
    "from_port": "ts.START_PORT_ID = %s",
    "to_port": "ts.END_PORT_ID = %s",
    "visits": "EXISTS (SELECT 1 FROM GSC_TRIP_PORT_STOP vs "
    "WHERE vs.TRIP_ID = ts.TRIP_ID AND vs.PORT_ID = %s)",
    "sail_from": "DATE(ts.SAIL_DT) >= %s",
    "sail_to": "DATE(ts.SAIL_DT) <= %s",
    "min_nights": "ts.NIGHTS >= %s",
    "max_nights": "ts.NIGHTS <= %s",
}
_ROOM_FILTERS = {
    "room_type": "a.TYPE_ID = %s",
    "beds": "a.NUM_BED >= %s",
    "max_fare": "a.PRICE <= %s",
}
_TRIP_TYPES = {
    "round": "ts.START_PORT_ID = ts.END_PORT_ID",
    "oneway": "ts.START_PORT_ID <> ts.END_PORT_ID",
}


def list_open_future_trips(
    sort: str | None = None, filters: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Public cruise list: available room count and the lowest available nightly fare.

    With room filters (type, beds, max fare) only trips with at least one available room
    matching all of them are returned, and the count and fare describe those rooms only.
    Without them, sold-out trips are listed with zero rooms.
    """
    filters = {k: v for k, v in (filters or {}).items() if v not in (None, "")}
    order_by = safe_order_by(sort, TRIP_SORTS, default="departure")

    room_sql, room_params = "", []
    for key, condition in _ROOM_FILTERS.items():
        if key in filters:
            room_sql += f" AND {condition}"
            room_params.append(filters[key])

    where_sql, where_params = _PUBLIC_TRIP_FILTER, []
    for key, condition in _TRIP_FILTERS.items():
        if key in filters:
            where_sql += f" AND {condition}"
            where_params.append(filters[key])
    if filters.get("trip_type") in _TRIP_TYPES:
        where_sql += f" AND {_TRIP_TYPES[filters['trip_type']]}"

    having = " HAVING COUNT(a.STATEROOM_NO) > 0" if room_params else ""
    rows = fetch_all(
        _AVAILABLE_ROOMS_CTE
        + f"SELECT {_TRIP_COLUMNS}, "
        "COUNT(a.STATEROOM_NO) AS AVAILABLE_ROOMS, MIN(a.PRICE) AS MIN_NIGHTLY_FARE "
        "FROM GSC_V_TRIP_SUMMARY ts "
        f"LEFT JOIN available a ON a.TRIP_ID = ts.TRIP_ID{room_sql} "
        f"WHERE {where_sql} "
        "GROUP BY ts.TRIP_ID, ts.TRIP_NAME, ts.START_PORT, ts.END_PORT, ts.START_PORT_ID, "
        "ts.END_PORT_ID, ts.BOARDING_START, ts.SAIL_DT, ts.DOCK_DT, ts.DISEMBARK_END, ts.NIGHTS"
        f"{having} "
        # Only fixed SQL fragments are concatenated; every value is a bound parameter.
        # order_by comes only from the TRIP_SORTS allowlist; TRIP_ID breaks ties.
        f"ORDER BY {order_by}, ts.TRIP_ID",
        room_params + where_params,
    )
    return [_with_bools(row) for row in rows]


def list_available_rooms(
    trip_id: int, min_beds: int = 1, keep_group: int | None = None
) -> list[dict[str, Any]]:
    """Q1 (docs/04 O2): offered, unoccupied staterooms on an open future cruise that sleep
    at least ``min_beds`` paying-age guests, with nightly and whole-trip per-guest fares.

    Multi-table join of rooms, types, sides, trip fares and the trip summary view. The
    result is provisional: booking re-checks availability under the trip lock.

    ``keep_group``: editing that reservation (CUS-05). Its own rooms count as free, and a
    cruise with sales closed still qualifies until boarding.
    """
    trip_filter = _PUBLIC_TRIP_FILTER if keep_group is None else CHANGEABLE_TRIP_FILTER
    return fetch_all(
        "SELECT r.STATEROOM_NO AS ROOM_NO, rt.TYPE_NAME AS ROOM_TYPE, ss.SIDE_NAME AS SHIP_SIDE, "
        "r.FLOOR_NO AS DECK, rt.NUM_BED AS BEDS, tp.PRICE AS NIGHTLY_PER_GUEST, "
        "ts.NIGHTS, ROUND(tp.PRICE * ts.NIGHTS, 2) AS TRIP_PER_GUEST "
        "FROM GSC_STATEROOM r "
        "JOIN GSC_STATEROOM_TYPE rt ON rt.STATEROOM_TYPE_ID = r.TYPE_ID "
        "JOIN GSC_SHIP_SIDE ss ON ss.SIDE_CODE = r.SIDE_CODE "
        "JOIN GSC_TRIP_STATEROOM_PRICE tp ON tp.TYPE_ID = r.TYPE_ID AND tp.SIDE_CODE = r.SIDE_CODE "
        "JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = tp.TRIP_ID "
        f"WHERE ts.TRIP_ID = %s AND {trip_filter} AND rt.NUM_BED >= %s "
        "AND NOT EXISTS ("
        "  SELECT 1 FROM GSC_ROOM_ASSIGNMENT ra "
        "  JOIN GSC_GROUP_MEMBER gm ON gm.PASSENGER_ID = ra.PASSENGER_ID AND gm.TRIP_ID = ra.TRIP_ID "
        "  JOIN GSC_TRIP_GROUP g ON g.GROUP_NO = gm.GROUP_NO AND g.TRIP_ID = gm.TRIP_ID "
        "  WHERE ra.TRIP_ID = ts.TRIP_ID AND ra.STATEROOM_NO = r.STATEROOM_NO "
        "    AND g.BOOKING_STATUS = 'RESERVED' AND NOT g.GROUP_NO <=> %s"
        ") "
        "ORDER BY tp.PRICE, rt.NUM_BED, ss.PRICE_ORDER, r.STATEROOM_NO",
        [trip_id, min_beds, keep_group],
    )


def get_public_trip(trip_id: int) -> dict[str, Any] | None:
    """One public cruise with its itinerary and offered fares, or None if not public."""
    trip = fetch_one(
        f"SELECT {_TRIP_COLUMNS} FROM GSC_V_TRIP_SUMMARY ts "
        f"WHERE ts.TRIP_ID = %s AND {_PUBLIC_TRIP_FILTER}",
        [trip_id],
    )
    if trip is None:
        return None
    _with_bools(trip)

    trip["STOPS"] = fetch_all(
        "SELECT s.STOP_SEQ, p.PORT_ID, p.PORT_NAME, p.CITY, p.COUNTRY, "
        "s.ARRIVAL_DT, s.DEPARTURE_DT "
        "FROM GSC_TRIP_PORT_STOP s JOIN GSC_PORT p ON p.PORT_ID = s.PORT_ID "
        "WHERE s.TRIP_ID = %s ORDER BY s.STOP_SEQ",
        [trip_id],
    )
    trip["FARES"] = fetch_all(
        _AVAILABLE_ROOMS_CTE
        + "SELECT st.TYPE_NAME, st.NUM_BED, ss.SIDE_CODE, ss.SIDE_NAME, "
        "tp.PRICE AS NIGHTLY_FARE, COUNT(a.STATEROOM_NO) AS AVAILABLE_ROOMS "
        "FROM GSC_TRIP_STATEROOM_PRICE tp "
        "JOIN GSC_STATEROOM_TYPE st ON st.STATEROOM_TYPE_ID = tp.TYPE_ID "
        "JOIN GSC_SHIP_SIDE ss ON ss.SIDE_CODE = tp.SIDE_CODE "
        "LEFT JOIN available a ON a.TRIP_ID = tp.TRIP_ID "
        "  AND a.TYPE_ID = tp.TYPE_ID AND a.SIDE_CODE = tp.SIDE_CODE "
        "WHERE tp.TRIP_ID = %s "
        "GROUP BY st.STATEROOM_TYPE_ID, st.TYPE_NAME, st.NUM_BED, ss.SIDE_CODE, ss.SIDE_NAME, "
        "ss.PRICE_ORDER, tp.PRICE "
        "ORDER BY st.STATEROOM_TYPE_ID, ss.PRICE_ORDER",
        [trip_id],
    )
    return trip


# --------------------------------------------------------------------------- billing


def get_group_balance(trip_id: int, group_no: int) -> dict[str, Any] | None:
    """Bill for one reservation from GSC_V_GROUP_BALANCE (always BOTH key parts).

    Not public: callers must check ownership or staff role before using it.
    """
    return fetch_one(
        "SELECT * FROM GSC_V_GROUP_BALANCE WHERE TRIP_ID = %s AND GROUP_NO = %s",
        [trip_id, group_no],
    )
