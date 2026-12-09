"""Read-only catalog and cruise queries (roadmap DB-05 / groundwork for PUB-01, PUB-02).

Everything goes through ``core.db`` with bound parameters. Public functions only ever
return OPEN trips whose boarding is still in the future, and never passenger,
reservation, payment or draft data (docs/01 B4).
"""

from typing import Any

from core.db import fetch_all, fetch_one, safe_order_by

# Rooms offered on a trip (a fare row exists for the room's type and side) that no active
# group occupies. Cancelled groups have their assignments deleted; the status check is a
# second safeguard. Joins use both composite-key columns.
_AVAILABLE_ROOMS_CTE = """
WITH available AS (
  SELECT tp.TRIP_ID, r.STATEROOM_NO, r.TYPE_ID, r.SIDE_CODE, tp.PRICE
  FROM GSC_TRIP_STATEROOM_PRICE tp
  JOIN GSC_STATEROOM r ON r.TYPE_ID = tp.TYPE_ID AND r.SIDE_CODE = tp.SIDE_CODE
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

_TRIP_COLUMNS = (
    "ts.TRIP_ID, ts.TRIP_NAME, ts.START_PORT, ts.END_PORT, "
    "(ts.START_PORT_ID = ts.END_PORT_ID) AS IS_ROUND_TRIP, "
    "ts.BOARDING_START, ts.SAIL_DT, ts.DOCK_DT, ts.DISEMBARK_END, ts.NIGHTS"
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
        "st.NUM_BATHROOM, st.NUM_BALCONY, COUNT(r.STATEROOM_NO) AS ROOM_COUNT, "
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


# --------------------------------------------------------------------------- cruises


def list_open_future_trips(sort: str | None = None) -> list[dict[str, Any]]:
    """Public cruise list: available room count and the lowest available nightly fare."""
    order_by = safe_order_by(sort, TRIP_SORTS, default="departure")
    rows = fetch_all(
        _AVAILABLE_ROOMS_CTE
        + f"SELECT {_TRIP_COLUMNS}, "
        "COUNT(a.STATEROOM_NO) AS AVAILABLE_ROOMS, MIN(a.PRICE) AS MIN_NIGHTLY_FARE "
        "FROM GSC_V_TRIP_SUMMARY ts "
        "LEFT JOIN available a ON a.TRIP_ID = ts.TRIP_ID "
        f"WHERE {_PUBLIC_TRIP_FILTER} "
        "GROUP BY ts.TRIP_ID, ts.TRIP_NAME, ts.START_PORT, ts.END_PORT, ts.START_PORT_ID, "
        "ts.END_PORT_ID, ts.BOARDING_START, ts.SAIL_DT, ts.DOCK_DT, ts.DISEMBARK_END, ts.NIGHTS "
        # order_by comes only from the TRIP_SORTS allowlist; TRIP_ID breaks ties.
        f"ORDER BY {order_by}, ts.TRIP_ID"
    )
    return [_with_bools(row) for row in rows]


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
