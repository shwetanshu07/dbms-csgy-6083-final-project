"""Read queries for the customer area (CUS-01 onwards).

Every function takes the signed-in customer's id and filters by it in SQL
(``BOOKED_BY_USER_ID`` for reservations, ``MANAGED_BY_USER_ID`` for travellers), so a
customer can never see another account's rows (docs/01 B3, docs/05 T4). Callers pass
``request.user.id``, never an id from the request.

Bills come from GSC_V_GROUP_BALANCE, the single source of truth for totals (docs/04 O1).
"""

from typing import Any

from core.db import fetch_all, fetch_value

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


def list_reservations(user_id: int) -> list[dict[str, Any]]:
    """All of this customer's reservations with trip dates and bill, soonest sailing first.

    ``TIMEFRAME`` is UPCOMING, PAST or CANCELLED. Bill columns are NULL for cancelled
    reservations (the balance view only covers active ones).
    """
    rows = fetch_all(
        "SELECT g.TRIP_ID, g.GROUP_NO, g.BOOKING_STATUS, g.CREATED_AT, g.CANCELLED_AT, "
        "       ts.TRIP_NAME, ts.TRIP_STATUS, ts.START_PORT, ts.END_PORT, "
        "       ts.BOARDING_START, ts.SAIL_DT, ts.DOCK_DT, ts.NIGHTS, "
        "       b.Member_Count AS MEMBER_COUNT, b.Total_Due AS TOTAL_DUE, b.Paid AS PAID, "
        "       b.Outstanding_Balance AS BALANCE, b.Payment_Status AS PAYMENT_STATUS, "
        f"      {_TIMEFRAME} AS TIMEFRAME "
        "FROM GSC_TRIP_GROUP g "
        "JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = g.TRIP_ID "
        "LEFT JOIN GSC_V_GROUP_BALANCE b ON b.TRIP_ID = g.TRIP_ID AND b.GROUP_NO = g.GROUP_NO "
        "WHERE g.BOOKED_BY_USER_ID = %s "
        "ORDER BY ts.SAIL_DT, g.TRIP_ID, g.GROUP_NO",
        [user_id],
    )
    for row in rows:
        row["REFERENCE"] = reference(row["TRIP_ID"], row["GROUP_NO"])
    return rows


def count_travellers(user_id: int) -> int:
    """Number of traveller profiles this customer manages."""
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
