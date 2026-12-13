"""Read-only queries for the operations workspace (OPS-01 to OPS-05; docs/03 F6).

Employee pages only: callers are guarded views. Everything goes through ``core.db`` with
bound parameters. Operations sees reservation clearance (cleared or not), never payment
amounts or the ledger (docs/03 F1).
"""

from typing import Any

from bookings.queries import reference
from core.db import fetch_all, fetch_one

PORT_PAGE_SIZE = 25


def _like(text: str) -> str:
    """A LIKE pattern matching ``text`` anywhere, with its own % and _ taken literally."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


# --------------------------------------------------------------------------- dashboard


def trip_status_counts() -> dict[str, int]:
    rows = fetch_all("SELECT TRIP_STATUS, COUNT(*) AS N FROM GSC_TRIP GROUP BY TRIP_STATUS")
    counts = {status: 0 for status in ("DRAFT", "OPEN", "CLOSED", "COMPLETED", "CANCELLED")}
    counts.update({row["TRIP_STATUS"]: row["N"] for row in rows})
    return counts


def upcoming_sailings() -> list[dict[str, Any]]:
    """Published cruises that have not started boarding, with reservations and room use.

    Each figure is a separate scalar subquery, so no one-to-many join multiplies another
    (docs/04 Q5 fan-out rule). Canceled groups have no members or rooms left.
    """
    return fetch_all(
        "SELECT ts.TRIP_ID, ts.TRIP_NAME, ts.TRIP_STATUS, ts.START_PORT, ts.END_PORT, "
        "ts.BOARDING_START, ts.SAIL_DT, ts.NIGHTS, "
        "(SELECT COUNT(*) FROM GSC_TRIP_GROUP g "
        "  WHERE g.TRIP_ID = ts.TRIP_ID AND g.BOOKING_STATUS = 'RESERVED') AS RESERVATIONS, "
        "(SELECT COUNT(*) FROM GSC_GROUP_MEMBER gm WHERE gm.TRIP_ID = ts.TRIP_ID) AS TRAVELERS, "
        "(SELECT COUNT(DISTINCT ra.STATEROOM_NO) FROM GSC_ROOM_ASSIGNMENT ra "
        "  WHERE ra.TRIP_ID = ts.TRIP_ID) AS OCCUPIED_ROOMS, "
        "(SELECT COUNT(*) FROM GSC_STATEROOM r JOIN GSC_TRIP_STATEROOM_PRICE tp "
        "   ON tp.TYPE_ID = r.TYPE_ID AND tp.SIDE_CODE = r.SIDE_CODE "
        "  WHERE tp.TRIP_ID = ts.TRIP_ID) AS OFFERED_ROOMS "
        "FROM GSC_V_TRIP_SUMMARY ts "
        "WHERE ts.TRIP_STATUS IN ('OPEN', 'CLOSED') AND ts.BOARDING_START > UTC_TIMESTAMP() "
        "ORDER BY ts.SAIL_DT, ts.TRIP_ID"
    )


# --------------------------------------------------------------------------- ports


def list_ports(search: str = "") -> list[dict[str, Any]]:
    """Every port, optionally filtered by name, city or country code, with its itinerary
    stop count (a referenced port cannot be deleted)."""
    sql = (
        "SELECT p.PORT_ID, p.PORT_NAME, p.STREET_ADDRESS, p.CITY, p.STATE, p.POSTAL_CODE, "
        "p.COUNTRY, p.NEAREST_AIRPORT, p.PARKING_SPOTS, "
        "(SELECT COUNT(*) FROM GSC_TRIP_PORT_STOP s WHERE s.PORT_ID = p.PORT_ID) AS STOP_COUNT "
        "FROM GSC_PORT p"
    )
    params: list[Any] = []
    if search:
        # Domain tables use a case-sensitive collation (01_schema.sql); search ignores case.
        sql += (
            " WHERE CONCAT_WS(' ', p.PORT_NAME, p.CITY, p.COUNTRY) "
            "COLLATE utf8mb4_0900_ai_ci LIKE %s"
        )
        params = [_like(search)]
    return fetch_all(sql + " ORDER BY p.PORT_NAME, p.PORT_ID", params)


def get_port(port_id: int) -> dict[str, Any] | None:
    return fetch_one(
        "SELECT p.PORT_ID, p.PORT_NAME, p.STREET_ADDRESS, p.CITY, p.STATE, p.POSTAL_CODE, "
        "p.COUNTRY, p.NEAREST_AIRPORT, p.PARKING_SPOTS, "
        "(SELECT COUNT(*) FROM GSC_TRIP_PORT_STOP s WHERE s.PORT_ID = p.PORT_ID) AS STOP_COUNT "
        "FROM GSC_PORT p WHERE p.PORT_ID = %s",
        [port_id],
    )


# --------------------------------------------------------------------------- catalogs


def list_staterooms() -> list[dict[str, Any]]:
    """Physical rooms: fixed configuration, shown read-only (docs/03 F6)."""
    return fetch_all(
        "SELECT r.STATEROOM_NO, r.FLOOR_NO, st.TYPE_NAME, st.NUM_BED, ss.SIDE_NAME "
        "FROM GSC_STATEROOM r "
        "JOIN GSC_STATEROOM_TYPE st ON st.STATEROOM_TYPE_ID = r.TYPE_ID "
        "JOIN GSC_SHIP_SIDE ss ON ss.SIDE_CODE = r.SIDE_CODE "
        "ORDER BY r.STATEROOM_NO"
    )


def list_meal_types() -> list[dict[str, Any]]:
    return fetch_all("SELECT MEAL_TYPE_ID, MEAL_NAME FROM GSC_MEAL_TYPE ORDER BY MEAL_TYPE_ID")


def get_restaurant(restaurant_id: int) -> dict[str, Any] | None:
    row = fetch_one(
        "SELECT RESTAURANT_ID, RESTAURANT_NAME, FLOOR_NO, OPEN_TIME, CLOSE_TIME "
        "FROM GSC_RESTAURANT WHERE RESTAURANT_ID = %s",
        [restaurant_id],
    )
    if row is not None:
        row["MEAL_IDS"] = [
            r["MEAL_TYPE_ID"]
            for r in fetch_all(
                "SELECT MEAL_TYPE_ID FROM GSC_RESTAURANT_MEAL WHERE RESTAURANT_ID = %s "
                "ORDER BY MEAL_TYPE_ID",
                [restaurant_id],
            )
        ]
    return row


def get_activity(activity_id: int) -> dict[str, Any] | None:
    row = fetch_one(
        "SELECT ACTIVITY_TYPE_ID, ACTIVITY_NAME, MIN_AGE FROM GSC_ACTIVITY_TYPE "
        "WHERE ACTIVITY_TYPE_ID = %s",
        [activity_id],
    )
    if row is not None:
        row["FLOORS"] = [
            r["FLOOR_NO"]
            for r in fetch_all(
                "SELECT FLOOR_NO FROM GSC_ACTIVITY_UNIT WHERE ACTIVITY_TYPE_ID = %s ORDER BY FLOOR_NO",
                [activity_id],
            )
        ]
    return row


# --------------------------------------------------------------------------- trips (OPS-02)

TRIP_STATUSES = ("DRAFT", "OPEN", "CLOSED", "COMPLETED", "CANCELLED")
TRIP_PAGE_SIZE = 25


def list_trips(status: str | None = None) -> list[dict[str, Any]]:
    """Every trip (newest first), optionally one lifecycle status, with its summary."""
    sql = (
        "SELECT ts.TRIP_ID, ts.TRIP_NAME, ts.TRIP_STATUS, ts.START_PORT, ts.END_PORT, "
        "ts.SAIL_DT, ts.DISEMBARK_END, ts.NIGHTS, ts.STOP_COUNT, "
        "(SELECT COUNT(*) FROM GSC_TRIP_GROUP g "
        "  WHERE g.TRIP_ID = ts.TRIP_ID AND g.BOOKING_STATUS = 'RESERVED') AS RESERVATIONS "
        "FROM GSC_V_TRIP_SUMMARY ts"
    )
    params: list[Any] = []
    if status:
        sql += " WHERE ts.TRIP_STATUS = %s"
        params.append(status)
    return fetch_all(sql + " ORDER BY ts.TRIP_ID DESC", params)


def get_trip(trip_id: int) -> dict[str, Any] | None:
    """One trip's summary, stops (with port names) and reservation count, any status."""
    trip = fetch_one(
        "SELECT ts.TRIP_ID, ts.TRIP_NAME, ts.TRIP_STATUS, ts.START_PORT, ts.END_PORT, "
        "ts.BOARDING_START, ts.SAIL_DT, ts.DOCK_DT, ts.DISEMBARK_END, ts.NIGHTS, ts.STOP_COUNT, "
        "(SELECT t.IMAGE_PATH FROM GSC_TRIP t WHERE t.TRIP_ID = ts.TRIP_ID) AS IMAGE_PATH, "
        "(SELECT COUNT(*) FROM GSC_TRIP_GROUP g "
        "  WHERE g.TRIP_ID = ts.TRIP_ID AND g.BOOKING_STATUS = 'RESERVED') AS RESERVATIONS, "
        "(SELECT COUNT(*) FROM GSC_TRIP_STATEROOM_PRICE tp WHERE tp.TRIP_ID = ts.TRIP_ID) AS FARE_COUNT "
        "FROM GSC_V_TRIP_SUMMARY ts WHERE ts.TRIP_ID = %s",
        [trip_id],
    )
    if trip is None:
        return None
    trip["STOPS"] = fetch_all(
        "SELECT s.STOP_SEQ, s.PORT_ID, p.PORT_NAME, p.CITY, p.COUNTRY, s.ARRIVAL_DT, s.DEPARTURE_DT "
        "FROM GSC_TRIP_PORT_STOP s JOIN GSC_PORT p ON p.PORT_ID = s.PORT_ID "
        "WHERE s.TRIP_ID = %s ORDER BY s.STOP_SEQ",
        [trip_id],
    )
    return trip


def port_choices() -> list[tuple[int, str]]:
    return [
        (p["PORT_ID"], f"{p['PORT_NAME']} ({p['COUNTRY']})")
        for p in fetch_all("SELECT PORT_ID, PORT_NAME, COUNTRY FROM GSC_PORT ORDER BY PORT_NAME, PORT_ID")
    ]


# --------------------------------------------------------------------------- fares (OPS-03)


def ship_sides() -> list[dict[str, Any]]:
    """Sides in price order: Forward < Aft < Port < Starboard (docs/01 A#40)."""
    return fetch_all("SELECT SIDE_CODE, SIDE_NAME, PRICE_ORDER FROM GSC_SHIP_SIDE ORDER BY PRICE_ORDER")


def fare_room_types() -> list[dict[str, Any]]:
    return fetch_all(
        "SELECT STATEROOM_TYPE_ID, TYPE_NAME, NUM_BED FROM GSC_STATEROOM_TYPE "
        "ORDER BY SIZE_SQFT DESC, STATEROOM_TYPE_ID"
    )


def trip_fares(trip_id: int) -> dict[tuple[int, str], Any]:
    return {
        (r["TYPE_ID"], r["SIDE_CODE"]): r["PRICE"]
        for r in fetch_all(
            "SELECT TYPE_ID, SIDE_CODE, PRICE FROM GSC_TRIP_STATEROOM_PRICE WHERE TRIP_ID = %s",
            [trip_id],
        )
    }


def standard_fares() -> tuple[dict[tuple[int, str], Any], dict[str, Any] | None]:
    """The administrator's standard matrix and its latest change (time, by whom)."""
    fares = {
        (r["TYPE_ID"], r["SIDE_CODE"]): r["PRICE"]
        for r in fetch_all("SELECT TYPE_ID, SIDE_CODE, PRICE FROM GSC_STANDARD_STATEROOM_PRICE")
    }
    updated = fetch_one(
        "SELECT sp.UPDATED_AT, u.first_name, u.last_name, u.username "
        "FROM GSC_STANDARD_STATEROOM_PRICE sp LEFT JOIN GSC_USER u ON u.id = sp.UPDATED_BY_USER_ID "
        "ORDER BY sp.UPDATED_AT DESC LIMIT 1"
    )
    return fares, updated


def fare_rows(fares: dict[tuple[int, str], Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(sides, rows) for a read-only matrix: one row per room type, None = not offered."""
    sides = ship_sides()
    rows = [
        {"type": t, "prices": [fares.get((t["STATEROOM_TYPE_ID"], s["SIDE_CODE"])) for s in sides]}
        for t in fare_room_types()
    ]
    return sides, rows


# --------------------------------------------------------------------------- inventory, reservations, manifest (OPS-05)
#
# Operations sees clearance only: GSC_V_GROUP_BALANCE.Payment_Status reduced to cleared /
# not cleared / data issue. No amount, balance or ledger column is selected here
# (docs/03 F1, F6). Ages are at the first sailing departure (docs/01 B5), by the shared
# GSC_FN_AGE_AT_DATE. Per-row figures are scalar subqueries, so no one-to-many join
# multiplies another (docs/04 Q5 fan-out rule).

SAILING_STATUSES = ("OPEN", "CLOSED", "COMPLETED")
RESERVATION_PAGE_SIZE = 25
MANIFEST_PAGE_SIZE = 100


def clearance(payment_status: str | None) -> str:
    """CLEARED when the balance is zero (FULLY PAID); NOT_CLEARED while money is owed
    (UNPAID, PARTIAL); INVALID for bill data that can't be priced or is overpaid."""
    if payment_status == "FULLY PAID":
        return "CLEARED"
    if payment_status in ("UNPAID", "PARTIAL"):
        return "NOT_CLEARED"
    return "INVALID"


def sailing_choices() -> list[dict[str, Any]]:
    """Published cruises (open, closed, completed), soonest upcoming first, then past."""
    return fetch_all(
        "SELECT TRIP_ID, TRIP_NAME, TRIP_STATUS, SAIL_DT, BOARDING_START, "
        "       (BOARDING_START > UTC_TIMESTAMP()) AS UPCOMING "
        "FROM GSC_V_TRIP_SUMMARY WHERE TRIP_STATUS IN ('OPEN', 'CLOSED', 'COMPLETED') "
        "ORDER BY UPCOMING DESC, "
        "         CASE WHEN BOARDING_START > UTC_TIMESTAMP() THEN BOARDING_START END, "
        "         BOARDING_START DESC, TRIP_ID"
    )


def room_inventory(trip_id: int) -> list[dict[str, Any]]:
    """Every physical room for one cruise: offered (has a fare), occupying reservation,
    guests and paying-age beds used (age 5+ at sailing; docs/04 Q3)."""
    rows = fetch_all(
        "SELECT r.STATEROOM_NO, r.FLOOR_NO, rt.TYPE_NAME, ss.SIDE_NAME, rt.NUM_BED, "
        "       (tp.PRICE IS NOT NULL) AS OFFERED, "
        "       (SELECT MIN(gm.GROUP_NO) FROM GSC_ROOM_ASSIGNMENT ra "
        "          JOIN GSC_GROUP_MEMBER gm ON gm.TRIP_ID = ra.TRIP_ID AND gm.PASSENGER_ID = ra.PASSENGER_ID "
        "         WHERE ra.TRIP_ID = ts.TRIP_ID AND ra.STATEROOM_NO = r.STATEROOM_NO) AS GROUP_NO, "
        "       (SELECT COUNT(*) FROM GSC_ROOM_ASSIGNMENT ra "
        "         WHERE ra.TRIP_ID = ts.TRIP_ID AND ra.STATEROOM_NO = r.STATEROOM_NO) AS GUESTS, "
        "       (SELECT COUNT(*) FROM GSC_ROOM_ASSIGNMENT ra "
        "          JOIN GSC_PASSENGER p ON p.PASSENGER_ID = ra.PASSENGER_ID "
        "         WHERE ra.TRIP_ID = ts.TRIP_ID AND ra.STATEROOM_NO = r.STATEROOM_NO "
        "           AND GSC_FN_AGE_AT_DATE(p.DOB, DATE(ts.SAIL_DT)) >= 5) AS USED_BEDS "
        "FROM GSC_V_TRIP_SUMMARY ts "
        "CROSS JOIN GSC_STATEROOM r "
        "JOIN GSC_STATEROOM_TYPE rt ON rt.STATEROOM_TYPE_ID = r.TYPE_ID "
        "JOIN GSC_SHIP_SIDE ss ON ss.SIDE_CODE = r.SIDE_CODE "
        "LEFT JOIN GSC_TRIP_STATEROOM_PRICE tp "
        "       ON tp.TRIP_ID = ts.TRIP_ID AND tp.TYPE_ID = r.TYPE_ID AND tp.SIDE_CODE = r.SIDE_CODE "
        "WHERE ts.TRIP_ID = %s "
        "ORDER BY r.FLOOR_NO DESC, r.STATEROOM_NO",
        [trip_id],
    )
    for row in rows:
        row["OFFERED"] = bool(row["OFFERED"])
        if row["GROUP_NO"] is not None:
            row["STATE"] = "OCCUPIED"
            row["REFERENCE"] = reference(trip_id, row["GROUP_NO"])
        else:
            row["STATE"] = "AVAILABLE" if row["OFFERED"] else "NOT_OFFERED"
    return rows


def _reservation_filters(trip_id, group_no, status) -> tuple[str, list[Any]]:
    where, params = ["1 = 1"], []
    if trip_id is not None:
        where.append("g.TRIP_ID = %s")
        params.append(trip_id)
    if group_no is not None:
        where.append("g.GROUP_NO = %s")
        params.append(group_no)
    if status:
        where.append("g.BOOKING_STATUS = %s")
        params.append(status)
    return " AND ".join(where), params


def list_reservations(trip_id: int | None = None, group_no: int | None = None, status: str | None = None):
    """Reservations with travelers, rooms and clearance; newest sailing first."""
    where, params = _reservation_filters(trip_id, group_no, status)
    rows = fetch_all(
        "SELECT g.TRIP_ID, g.GROUP_NO, g.BOOKING_STATUS, g.CREATED_AT, g.CANCELLED_AT, "
        "       ts.TRIP_NAME, ts.TRIP_STATUS, ts.SAIL_DT, b.Payment_Status AS PAYMENT_STATUS, "
        "       (SELECT GROUP_CONCAT(CONCAT(p.FIRST_NAME, ' ', p.LAST_NAME) "
        "                            ORDER BY p.LAST_NAME, p.FIRST_NAME, p.PASSENGER_ID SEPARATOR ', ') "
        "          FROM GSC_GROUP_MEMBER gm JOIN GSC_PASSENGER p ON p.PASSENGER_ID = gm.PASSENGER_ID "
        "         WHERE gm.TRIP_ID = g.TRIP_ID AND gm.GROUP_NO = g.GROUP_NO) AS TRAVELERS, "
        "       (SELECT GROUP_CONCAT(DISTINCT ra.STATEROOM_NO ORDER BY ra.STATEROOM_NO SEPARATOR ', ') "
        "          FROM GSC_GROUP_MEMBER gm JOIN GSC_ROOM_ASSIGNMENT ra "
        "            ON ra.TRIP_ID = gm.TRIP_ID AND ra.PASSENGER_ID = gm.PASSENGER_ID "
        "         WHERE gm.TRIP_ID = g.TRIP_ID AND gm.GROUP_NO = g.GROUP_NO) AS ROOMS, "
        "       (SELECT COUNT(*) FROM GSC_GROUP_MEMBER gm "
        "         WHERE gm.TRIP_ID = g.TRIP_ID AND gm.GROUP_NO = g.GROUP_NO) AS MEMBER_COUNT "
        "FROM GSC_TRIP_GROUP g "
        "JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = g.TRIP_ID "
        "LEFT JOIN GSC_V_GROUP_BALANCE b ON b.TRIP_ID = g.TRIP_ID AND b.GROUP_NO = g.GROUP_NO "
        f"WHERE {where} "
        "ORDER BY ts.BOARDING_START DESC, g.TRIP_ID DESC, g.GROUP_NO",
        params,
    )
    for row in rows:
        row["REFERENCE"] = reference(row["TRIP_ID"], row["GROUP_NO"])
        row["CLEARANCE"] = clearance(row["PAYMENT_STATUS"]) if row["BOOKING_STATUS"] == "RESERVED" else None
        del row["PAYMENT_STATUS"]
    return rows


def get_reservation(trip_id: int, group_no: int) -> dict[str, Any] | None:
    rows = list_reservations(trip_id, group_no)
    return rows[0] if rows else None


def manifest(trip_id: int, group_no: int | None = None) -> list[dict[str, Any]]:
    """One row per traveler on a cruise (or one reservation): reference, name, age at
    sailing, room, deck and packages, with the reservation's clearance."""
    where, params = _reservation_filters(trip_id, group_no, "RESERVED")
    rows = fetch_all(
        "SELECT g.TRIP_ID, g.GROUP_NO, p.PASSENGER_ID, p.FIRST_NAME, p.MIDDLE_NAME, p.LAST_NAME, "
        "       GSC_FN_AGE_AT_DATE(p.DOB, DATE(ts.SAIL_DT)) AS AGE, "
        "       ra.STATEROOM_NO AS ROOM_NO, r.FLOOR_NO AS DECK, rt.TYPE_NAME AS ROOM_TYPE, ss.SIDE_NAME, "
        "       (SELECT GROUP_CONCAT(k.PACKAGE_NAME ORDER BY k.PACKAGE_ID SEPARATOR ', ') "
        "          FROM GSC_PASSENGER_PKG pp JOIN GSC_PKG k ON k.PACKAGE_ID = pp.PACKAGE_ID "
        "         WHERE pp.TRIP_ID = gm.TRIP_ID AND pp.PASSENGER_ID = gm.PASSENGER_ID) AS PACKAGES, "
        "       b.Payment_Status AS PAYMENT_STATUS "
        "FROM GSC_TRIP_GROUP g "
        "JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = g.TRIP_ID "
        "JOIN GSC_GROUP_MEMBER gm ON gm.TRIP_ID = g.TRIP_ID AND gm.GROUP_NO = g.GROUP_NO "
        "JOIN GSC_PASSENGER p ON p.PASSENGER_ID = gm.PASSENGER_ID "
        "LEFT JOIN GSC_ROOM_ASSIGNMENT ra ON ra.TRIP_ID = gm.TRIP_ID AND ra.PASSENGER_ID = gm.PASSENGER_ID "
        "LEFT JOIN GSC_STATEROOM r ON r.STATEROOM_NO = ra.STATEROOM_NO "
        "LEFT JOIN GSC_STATEROOM_TYPE rt ON rt.STATEROOM_TYPE_ID = r.TYPE_ID "
        "LEFT JOIN GSC_SHIP_SIDE ss ON ss.SIDE_CODE = r.SIDE_CODE "
        "LEFT JOIN GSC_V_GROUP_BALANCE b ON b.TRIP_ID = g.TRIP_ID AND b.GROUP_NO = g.GROUP_NO "
        f"WHERE {where} "
        "ORDER BY g.GROUP_NO, p.LAST_NAME, p.FIRST_NAME, p.PASSENGER_ID",
        params,
    )
    for row in rows:
        row["REFERENCE"] = reference(row["TRIP_ID"], row["GROUP_NO"])
        row["NAME"] = " ".join(n for n in (row["FIRST_NAME"], row["MIDDLE_NAME"], row["LAST_NAME"]) if n)
        row["CLEARANCE"] = clearance(row.pop("PAYMENT_STATUS"))
    return rows
