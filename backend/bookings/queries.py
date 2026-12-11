"""Read queries for the customer area (CUS-01 onwards).

Every function takes the signed-in customer's id and filters by it in SQL
(``BOOKED_BY_USER_ID`` for reservations, ``MANAGED_BY_USER_ID`` for travelers), so a
customer can never see another account's rows (docs/01 B3, docs/05 T4). Callers pass
``request.user.id``, never an id from the request.

Bills come from GSC_V_GROUP_BALANCE, the single source of truth for totals (docs/04 O1).
"""

from typing import Any

from core.db import fetch_all, fetch_one, fetch_value
from cruises.queries import BOOKABLE_TRIP_FILTER

# A reservation is "upcoming" while it can still be managed: active, on a trip that is
# OPEN or CLOSED (sales closed, still sailing), before boarding starts (docs/01 B4, B5).
_TIMEFRAME = (
    "CASE WHEN g.BOOKING_STATUS = 'CANCELLED' THEN 'CANCELLED' "
    "     WHEN ts.TRIP_STATUS IN ('OPEN', 'CLOSED') AND ts.BOARDING_START > UTC_TIMESTAMP() "
    "          THEN 'UPCOMING' "
    "     ELSE 'PAST' END"
)


def reference(trip_id: int, group_no: int) -> str:
    """Public reservation reference built from the composite key, e.g. CARE-0101-0003.

    Derived, never stored (docs/01 B5). Python formatting widens instead of truncating
    if an id ever has more than four digits.
    """
    return f"CARE-{trip_id:04d}-{group_no:04d}"


_RESERVATION_SELECT = (
    "SELECT g.TRIP_ID, g.GROUP_NO, g.BOOKING_STATUS, g.CREATED_AT, g.CANCELLED_AT, "
    "       ts.TRIP_NAME, ts.TRIP_STATUS, ts.START_PORT, ts.END_PORT, "
    "       ts.BOARDING_START, ts.SAIL_DT, ts.DOCK_DT, ts.NIGHTS, "
    "       b.Member_Count AS MEMBER_COUNT, b.Total_Due AS TOTAL_DUE, b.Paid AS PAID, "
    "       b.Outstanding_Balance AS BALANCE, b.Payment_Status AS PAYMENT_STATUS, "
    f"      {_TIMEFRAME} AS TIMEFRAME "
    "FROM GSC_TRIP_GROUP g "
    "JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = g.TRIP_ID "
    "LEFT JOIN GSC_V_GROUP_BALANCE b ON b.TRIP_ID = g.TRIP_ID AND b.GROUP_NO = g.GROUP_NO "
)


def _with_reference(row: dict[str, Any]) -> dict[str, Any]:
    row["REFERENCE"] = reference(row["TRIP_ID"], row["GROUP_NO"])
    return row


def list_reservations(user_id: int) -> list[dict[str, Any]]:
    """All of this customer's reservations with trip dates and bill, soonest sailing first.

    ``TIMEFRAME`` is UPCOMING, PAST or CANCELLED (the schema's spelling). Bill columns
    are NULL for canceled reservations (the balance view only covers active ones).
    """
    rows = fetch_all(
        _RESERVATION_SELECT
        + "WHERE g.BOOKED_BY_USER_ID = %s ORDER BY ts.SAIL_DT, g.TRIP_ID, g.GROUP_NO",
        [user_id],
    )
    return [_with_reference(r) for r in rows]


def get_reservation(user_id: int, trip_id: int, group_no: int) -> dict[str, Any] | None:
    """One reservation by its full composite key, only if this customer owns it."""
    row = fetch_one(
        _RESERVATION_SELECT
        + "WHERE g.TRIP_ID = %s AND g.GROUP_NO = %s AND g.BOOKED_BY_USER_ID = %s",
        [trip_id, group_no, user_id],
    )
    return _with_reference(row) if row else None


def count_travelers(user_id: int) -> int:
    """Number of traveler profiles this customer manages."""
    return fetch_value(
        "SELECT COUNT(*) FROM GSC_PASSENGER WHERE MANAGED_BY_USER_ID = %s", [user_id]
    )


def recent_payments(user_id: int, limit: int = 5) -> list[dict[str, Any]]:
    """Latest payments on this customer's own reservations (read-only)."""
    rows = fetch_all(
        "SELECT p.PAYMENT_ID, p.TRIP_ID, p.GROUP_NO, p.PAYMENT_DATE, p.PAYMENT_AMOUNT, "
        "       p.PAYMENT_METHOD "
        "FROM GSC_PAYMENT p "
        "JOIN GSC_TRIP_GROUP g ON g.TRIP_ID = p.TRIP_ID AND g.GROUP_NO = p.GROUP_NO "
        "WHERE g.BOOKED_BY_USER_ID = %s "
        "ORDER BY p.PAYMENT_DATE DESC, p.PAYMENT_ID DESC "
        "LIMIT %s",
        [user_id, limit],
    )
    for row in rows:
        row["REFERENCE"] = reference(row["TRIP_ID"], row["GROUP_NO"])
    return rows


# Age today uses the shared UDF (docs/04 O1); booking uses age at the sailing date instead.
_TRAVELER_SELECT = (
    "SELECT p.PASSENGER_ID, p.FIRST_NAME, p.MIDDLE_NAME, p.LAST_NAME, p.DOB, "
    "       GSC_FN_AGE_AT_DATE(p.DOB, UTC_DATE()) AS AGE, p.GENDER, p.NATIONALITY, "
    "       p.STREET_ADDRESS, p.CITY, p.STATE, p.POSTAL_CODE, p.COUNTRY_CODE, p.EMAIL, p.PHONE, "
    "       (SELECT COUNT(*) FROM GSC_GROUP_MEMBER gm WHERE gm.PASSENGER_ID = p.PASSENGER_ID) "
    "         AS RESERVATION_COUNT "
    "FROM GSC_PASSENGER p "
)


def _with_full_name(row: dict[str, Any]) -> dict[str, Any]:
    parts = (row["FIRST_NAME"], row["MIDDLE_NAME"], row["LAST_NAME"])
    row["FULL_NAME"] = " ".join(p for p in parts if p)
    return row


def list_travelers(user_id: int) -> list[dict[str, Any]]:
    """Traveler profiles this customer manages, by name, with age today and how many
    reservations each is on (0 means it can be deleted and its date of birth edited)."""
    rows = fetch_all(
        _TRAVELER_SELECT
        + "WHERE p.MANAGED_BY_USER_ID = %s ORDER BY p.LAST_NAME, p.FIRST_NAME, p.PASSENGER_ID",
        [user_id],
    )
    return [_with_full_name(r) for r in rows]


def get_traveler(user_id: int, passenger_id: int) -> dict[str, Any] | None:
    """One profile, only if this customer manages it (None otherwise, shown as 404)."""
    rows = fetch_all(
        _TRAVELER_SELECT + "WHERE p.PASSENGER_ID = %s AND p.MANAGED_BY_USER_ID = %s",
        [passenger_id, user_id],
    )
    return _with_full_name(rows[0]) if rows else None


# --------------------------------------------------------------------------- booking wizard


def get_bookable_trip(trip_id: int) -> dict[str, Any] | None:
    """The cruise being booked, only while it is open for new reservations (OPEN, boarding
    in the future, at least one night). The same rule as the public cruise pages."""
    return fetch_one(
        "SELECT ts.TRIP_ID, ts.TRIP_NAME, ts.START_PORT, ts.END_PORT, ts.BOARDING_START, "
        "       ts.SAIL_DT, ts.DOCK_DT, ts.NIGHTS "
        "FROM GSC_V_TRIP_SUMMARY ts "
        f"WHERE ts.TRIP_ID = %s AND {BOOKABLE_TRIP_FILTER}",
        [trip_id],
    )


def travelers_for_trip(user_id: int, trip_id: int) -> list[dict[str, Any]]:
    """This customer's travelers with their age at sailing (docs/01 B5: one age for the
    whole trip, on the first departure date) and whether each is already booked on it."""
    rows = fetch_all(
        "SELECT p.PASSENGER_ID, p.FIRST_NAME, p.MIDDLE_NAME, p.LAST_NAME, p.DOB, "
        "       GSC_FN_AGE_AT_DATE(p.DOB, DATE(ts.SAIL_DT)) AS AGE, "
        "       p.DOB > DATE(ts.SAIL_DT) AS BORN_AFTER_SAILING, "
        "       EXISTS (SELECT 1 FROM GSC_GROUP_MEMBER gm "
        "               WHERE gm.TRIP_ID = ts.TRIP_ID AND gm.PASSENGER_ID = p.PASSENGER_ID) "
        "         AS ON_TRIP "
        "FROM GSC_PASSENGER p "
        "JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = %s "
        "WHERE p.MANAGED_BY_USER_ID = %s "
        "ORDER BY p.LAST_NAME, p.FIRST_NAME, p.PASSENGER_ID",
        [trip_id, user_id],
    )
    for row in rows:
        row["ON_TRIP"] = bool(row["ON_TRIP"])
        row["BORN_AFTER_SAILING"] = bool(row["BORN_AFTER_SAILING"])
        _with_full_name(row)
    return rows
