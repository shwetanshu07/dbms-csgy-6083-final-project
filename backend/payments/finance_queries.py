"""Read queries for the finance workspace (FIN-01; docs/03 F5, docs/04 O1).

Employee pages only: callers are views guarded by ``view_payments``. Everything goes
through ``core.db`` with bound parameters; filter conditions are fixed SQL fragments.

Sources of truth:
- Bills, paid and balance: GSC_V_GROUP_BALANCE (never stored, never recomputed here).
- The ledger: GSC_PAYMENT, append-only.
- Who recorded a payment, and whether online or offline: its PAYMENT_RECORD audit row
  (NEW_VALUES->'$.payment_id'). Seed/legacy payments have no audit row and show "—".

Data minimization (docs/03 F1): finance gets the account owner's name and email and the
travelers' names and rooms. No date of birth, address, phone or nationality is selected.
Cash collected is receipts, not profit or recognized revenue.
"""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from bookings.queries import reference
from core.db import fetch_all, fetch_one

from .methods import method_label

RESERVATION_PAGE_SIZE = 25

# Upcoming = payments still possible: active, trip OPEN or CLOSED, boarding in the future.
_UPCOMING = (
    "(g.BOOKING_STATUS = 'RESERVED' AND ts.TRIP_STATUS IN ('OPEN', 'CLOSED') "
    " AND ts.BOARDING_START > UTC_TIMESTAMP())"
)
_TIMEFRAME = (
    "CASE WHEN g.BOOKING_STATUS = 'CANCELLED' THEN 'CANCELLED' "
    f"     WHEN {_UPCOMING} THEN 'UPCOMING' ELSE 'PAST' END"
)

# One payment with its audit row (one PAYMENT_RECORD row per payment, so no fan-out) and
# the employee or customer who recorded it.
_PAYMENT_WITH_RECORDER = (
    "FROM GSC_PAYMENT p "
    "LEFT JOIN GSC_AUDIT_LOG a ON a.ENTITY_TYPE = 'TRIP_GROUP' "
    "      AND a.ENTITY_KEY = CONCAT('trip=', p.TRIP_ID, ';group=', p.GROUP_NO) "
    "      AND a.ACTION_TYPE = 'PAYMENT_RECORD' "
    "      AND CAST(JSON_EXTRACT(a.NEW_VALUES, '$.payment_id') AS UNSIGNED) = p.PAYMENT_ID "
    "LEFT JOIN GSC_USER ru ON ru.id = a.ACTOR_USER_ID "
)
_RECORDER_COLUMNS = (
    "JSON_UNQUOTE(JSON_EXTRACT(a.NEW_VALUES, '$.channel')) AS CHANNEL, "
    "ru.username AS RECORDED_BY "
)

# Payment status filter values (the view's spelling) plus canceled reservations.
STATUS_CHOICES = (
    ("UNPAID", "Unpaid"),
    ("PARTIAL", "Partial"),
    ("FULLY PAID", "Fully paid"),
    ("INVALID", "Billing error"),
    ("CANCELLED", "Canceled"),
)


def _like(text: str) -> str:
    """A LIKE pattern matching ``text`` anywhere, with its own % and _ taken literally."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _payment_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for row in rows:
        row["REFERENCE"] = reference(row["TRIP_ID"], row["GROUP_NO"])
        row["METHOD"] = method_label(row["PAYMENT_METHOD"])
    return rows


# --------------------------------------------------------------------------- dashboard


def dashboard_figures() -> dict[str, Any]:
    """Headline numbers for the finance dashboard. Each is its own aggregate (no fan-out)."""
    cash = fetch_one(
        "SELECT COUNT(*) AS PAYMENT_COUNT, COALESCE(SUM(PAYMENT_AMOUNT), 0) AS CASH_COLLECTED, "
        "       COALESCE(SUM(CASE WHEN PAYMENT_DATE >= DATE_FORMAT(UTC_TIMESTAMP(), '%%Y-%%m-01') "
        "                         THEN PAYMENT_AMOUNT END), 0) AS CASH_THIS_MONTH "
        "FROM GSC_PAYMENT"
    )
    statuses = fetch_all(
        "SELECT b.Payment_Status AS PAYMENT_STATUS, COUNT(*) AS N, "
        "       COALESCE(SUM(CASE WHEN b.Outstanding_Balance > 0 THEN b.Outstanding_Balance END), 0) AS OWED "
        "FROM GSC_V_GROUP_BALANCE b "
        "JOIN GSC_TRIP_GROUP g ON g.TRIP_ID = b.TRIP_ID AND g.GROUP_NO = b.GROUP_NO "
        "JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = b.TRIP_ID "
        f"WHERE {_UPCOMING} "
        "GROUP BY b.Payment_Status"
    )
    by_status = {row["PAYMENT_STATUS"]: row for row in statuses}
    past_unpaid = fetch_one(
        "SELECT COUNT(*) AS N, COALESCE(SUM(b.Outstanding_Balance), 0) AS OWED "
        "FROM GSC_V_GROUP_BALANCE b "
        "JOIN GSC_TRIP_GROUP g ON g.TRIP_ID = b.TRIP_ID AND g.GROUP_NO = b.GROUP_NO "
        "JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = b.TRIP_ID "
        f"WHERE NOT {_UPCOMING} AND b.Outstanding_Balance > 0"
    )
    return {
        "payment_count": cash["PAYMENT_COUNT"],
        "cash_collected": cash["CASH_COLLECTED"],
        "cash_this_month": cash["CASH_THIS_MONTH"],
        # INVALID bills have no balance; only valid unpaid/partial amounts are owed.
        "upcoming_outstanding": sum(
            (by_status[s]["OWED"] for s in ("UNPAID", "PARTIAL") if s in by_status), Decimal("0.00")
        ),
        # Template-friendly keys (a template can't look up "FULLY PAID").
        "counts": {
            key: by_status[status]["N"] if status in by_status else 0
            for key, status in (("unpaid", "UNPAID"), ("partial", "PARTIAL"),
                                ("fully_paid", "FULLY PAID"), ("invalid", "INVALID"))
        },
        "past_unpaid_count": past_unpaid["N"],
        "past_unpaid_owed": past_unpaid["OWED"],
    }


def recent_payments(limit: int = 8) -> list[dict[str, Any]]:
    rows = fetch_all(
        "SELECT p.PAYMENT_ID, p.TRIP_ID, p.GROUP_NO, p.PAYMENT_DATE, p.PAYMENT_AMOUNT, p.PAYMENT_METHOD, "
        f"      {_RECORDER_COLUMNS}"
        f"{_PAYMENT_WITH_RECORDER}"
        "ORDER BY p.PAYMENT_DATE DESC, p.PAYMENT_ID DESC LIMIT %s",
        [limit],
    )
    return _payment_rows(rows)


# --------------------------------------------------------------------------- reservations

_RESERVATION_SELECT = (
    "SELECT g.TRIP_ID, g.GROUP_NO, g.BOOKING_STATUS, g.CREATED_AT, g.CANCELLED_AT, "
    "       ts.TRIP_NAME, ts.TRIP_STATUS, ts.BOARDING_START, ts.SAIL_DT, ts.NIGHTS, "
    "       u.username AS OWNER_USERNAME, u.email AS OWNER_EMAIL, "
    "       TRIM(CONCAT(u.first_name, ' ', u.last_name)) AS OWNER_NAME, "
    "       (SELECT COUNT(*) FROM GSC_GROUP_MEMBER gm "
    "         WHERE gm.TRIP_ID = g.TRIP_ID AND gm.GROUP_NO = g.GROUP_NO) AS MEMBER_COUNT, "
    "       b.Room_Total AS ROOM_TOTAL, b.Package_Total AS PACKAGE_TOTAL, b.Total_Due AS TOTAL_DUE, "
    "       b.Paid AS PAID, b.Outstanding_Balance AS BALANCE, b.Payment_Status AS PAYMENT_STATUS, "
    "       (SELECT COALESCE(SUM(pay.PAYMENT_AMOUNT), 0) FROM GSC_PAYMENT pay "
    "         WHERE pay.TRIP_ID = g.TRIP_ID AND pay.GROUP_NO = g.GROUP_NO) AS PAID_ANY_STATUS, "
    f"      {_TIMEFRAME} AS TIMEFRAME "
    "FROM GSC_TRIP_GROUP g "
    "JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = g.TRIP_ID "
    "LEFT JOIN GSC_USER u ON u.id = g.BOOKED_BY_USER_ID "
    "LEFT JOIN GSC_V_GROUP_BALANCE b ON b.TRIP_ID = g.TRIP_ID AND b.GROUP_NO = g.GROUP_NO "
)


def _reservation_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for row in rows:
        row["REFERENCE"] = reference(row["TRIP_ID"], row["GROUP_NO"])
    return rows


def list_reservations(
    *,
    trip_id: int | None = None,
    group_no: int | None = None,
    owner: str = "",
    status: str = "",
) -> list[dict[str, Any]]:
    """Reservations with owner and bill, soonest sailing first, then reference.

    ``owner`` matches username, email, or first/last name (substring). ``status`` is a
    payment status from STATUS_CHOICES, or CANCELLED.
    """
    where, params = ["1 = 1"], []
    if trip_id is not None:
        where.append("g.TRIP_ID = %s")
        params.append(trip_id)
    if group_no is not None:
        where.append("g.GROUP_NO = %s")
        params.append(group_no)
    if owner:
        pattern = _like(owner)
        where.append(
            "(u.username LIKE %s OR u.email LIKE %s "
            " OR CONCAT(u.first_name, ' ', u.last_name) LIKE %s)"
        )
        params += [pattern, pattern, pattern]
    if status == "CANCELLED":
        where.append("g.BOOKING_STATUS = 'CANCELLED'")
    elif status:
        where.append("b.Payment_Status = %s")
        params.append(status)
    rows = fetch_all(
        _RESERVATION_SELECT
        + "WHERE " + " AND ".join(where)
        + " ORDER BY ts.BOARDING_START, g.TRIP_ID, g.GROUP_NO",
        params,
    )
    return _reservation_rows(rows)


def get_reservation(trip_id: int, group_no: int) -> dict[str, Any] | None:
    rows = list_reservations(trip_id=trip_id, group_no=group_no)
    return rows[0] if rows else None


def reservation_travelers(trip_id: int, group_no: int) -> list[dict[str, Any]]:
    """Names and rooms only (docs/03 F1: minimal traveler identity for finance)."""
    return fetch_all(
        "SELECT CONCAT_WS(' ', p.FIRST_NAME, p.MIDDLE_NAME, p.LAST_NAME) AS NAME, "
        "       ra.STATEROOM_NO AS ROOM_NO "
        "FROM GSC_GROUP_MEMBER gm "
        "JOIN GSC_PASSENGER p ON p.PASSENGER_ID = gm.PASSENGER_ID "
        "LEFT JOIN GSC_ROOM_ASSIGNMENT ra ON ra.TRIP_ID = gm.TRIP_ID AND ra.PASSENGER_ID = gm.PASSENGER_ID "
        "WHERE gm.TRIP_ID = %s AND gm.GROUP_NO = %s "
        "ORDER BY p.LAST_NAME, p.FIRST_NAME, p.PASSENGER_ID",
        [trip_id, group_no],
    )


def reservation_payments(trip_id: int, group_no: int) -> list[dict[str, Any]]:
    rows = fetch_all(
        "SELECT p.PAYMENT_ID, p.TRIP_ID, p.GROUP_NO, p.PAYMENT_DATE, p.PAYMENT_AMOUNT, p.PAYMENT_METHOD, "
        f"      {_RECORDER_COLUMNS}"
        f"{_PAYMENT_WITH_RECORDER}"
        "WHERE p.TRIP_ID = %s AND p.GROUP_NO = %s "
        "ORDER BY p.PAYMENT_DATE, p.PAYMENT_ID",
        [trip_id, group_no],
    )
    return _payment_rows(rows)


def find_payment_by_key(trip_id: int, group_no: int, request_key: str) -> dict[str, Any] | None:
    """The payment made with this request key on this reservation, if any (FIN-02)."""
    return fetch_one(
        "SELECT PAYMENT_ID, PAYMENT_AMOUNT, PAYMENT_METHOD FROM GSC_PAYMENT "
        "WHERE REQUEST_KEY = %s AND TRIP_ID = %s AND GROUP_NO = %s",
        [request_key, trip_id, group_no],
    )


def cruise_choices() -> list[dict[str, Any]]:
    """Cruises that have reservations, for filters (SAIL_DT: NULL until an itinerary exists)."""
    return fetch_all(
        "SELECT t.TRIP_ID, t.TRIP_NAME, ts.SAIL_DT FROM GSC_TRIP t "
        "LEFT JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = t.TRIP_ID "
        "WHERE EXISTS (SELECT 1 FROM GSC_TRIP_GROUP g WHERE g.TRIP_ID = t.TRIP_ID) "
        "ORDER BY t.TRIP_ID"
    )


# --------------------------------------------------------------------------- balances


def outstanding_balances() -> dict[str, list[dict[str, Any]]]:
    """Money still owed (docs/03 F5).

    ``upcoming``: active reservations that can still pay (before boarding), with a
    positive balance or a bill that cannot be calculated; soonest boarding first, then
    the largest balance. ``after_boarding``: balances left once boarding started or the
    cruise ended. They can no longer be collected online and are flagged for follow-up.
    """
    base = (
        _RESERVATION_SELECT
        + "WHERE g.BOOKING_STATUS = 'RESERVED' "
        "  AND (b.Outstanding_Balance > 0 OR b.Payment_Status = 'INVALID') "
    )
    upcoming = fetch_all(
        base + f"AND {_UPCOMING} ORDER BY ts.BOARDING_START, b.Outstanding_Balance DESC, g.TRIP_ID, g.GROUP_NO"
    )
    after = fetch_all(
        base + f"AND NOT {_UPCOMING} ORDER BY ts.BOARDING_START DESC, b.Outstanding_Balance DESC, g.TRIP_ID, g.GROUP_NO"
    )
    return {"upcoming": _reservation_rows(upcoming), "after_boarding": _reservation_rows(after)}


# --------------------------------------------------------------------------- ledger

LEDGER_PAGE_SIZE = 25
CHANNEL_CHOICES = (("ONLINE", "Online (customer card)"), ("OFFLINE", "Offline (recorded by staff)"))


def list_payments(
    *,
    date_from: date | None = None,
    date_to: date | None = None,
    method: str = "",
    trip_id: int | None = None,
    group_no: int | None = None,
    channel: str = "",
) -> list[dict[str, Any]]:
    """The payment ledger (FIN-01; docs/03 F5): every payment, newest first.

    Filters (all optional): a UTC date range including both end days, a method, a cruise
    or one reservation, and the channel from the payment's audit row. Seed/legacy payments
    have no audit row, so they match no channel filter. The conditions are fixed SQL
    fragments; only values are parameters.
    """
    where, params = ["1 = 1"], []
    if date_from is not None:
        where.append("p.PAYMENT_DATE >= %s")
        params.append(date_from)
    if date_to is not None:
        where.append("p.PAYMENT_DATE < %s")  # before the start of the next day
        params.append(date_to + timedelta(days=1))
    if method:
        where.append("p.PAYMENT_METHOD = %s")
        params.append(method)
    if trip_id is not None:
        where.append("p.TRIP_ID = %s")
        params.append(trip_id)
    if group_no is not None:
        where.append("p.GROUP_NO = %s")
        params.append(group_no)
    if channel:
        where.append("JSON_UNQUOTE(JSON_EXTRACT(a.NEW_VALUES, '$.channel')) = %s")
        params.append(channel)
    rows = fetch_all(
        "SELECT p.PAYMENT_ID, p.TRIP_ID, p.GROUP_NO, p.PAYMENT_DATE, p.PAYMENT_AMOUNT, p.PAYMENT_METHOD, "
        f"      {_RECORDER_COLUMNS}, t.TRIP_NAME, "
        "       TRIM(CONCAT(ou.first_name, ' ', ou.last_name)) AS OWNER_NAME, ou.username AS OWNER_USERNAME "
        f"{_PAYMENT_WITH_RECORDER}"
        "JOIN GSC_TRIP t ON t.TRIP_ID = p.TRIP_ID "
        "JOIN GSC_TRIP_GROUP g ON g.TRIP_ID = p.TRIP_ID AND g.GROUP_NO = p.GROUP_NO "
        "LEFT JOIN GSC_USER ou ON ou.id = g.BOOKED_BY_USER_ID "
        "WHERE " + " AND ".join(where) + " "
        "ORDER BY p.PAYMENT_DATE DESC, p.PAYMENT_ID DESC",
        params,
    )
    return _payment_rows(rows)
