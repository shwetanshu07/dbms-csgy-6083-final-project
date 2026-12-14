"""Read queries for payment pages (PAY-01, PAY-02).

Customer queries take the signed-in customer's id and filter on the reservation owner
(``BOOKED_BY_USER_ID``) in SQL, so another account's payment is simply not found
(docs/01 B3, docs/05 T4). Bill figures come from GSC_V_GROUP_BALANCE (docs/04 O1).
"""

from datetime import date, timedelta
from typing import Any

from bookings.queries import reference
from core.db import fetch_all, fetch_one

from .methods import method_label


def find_customer_payment_by_key(
    user_id: int, trip_id: int, group_no: int, request_key: str
) -> dict[str, Any] | None:
    """The payment made with this request key on this customer's reservation, if any."""
    return fetch_one(
        "SELECT p.PAYMENT_ID, p.PAYMENT_AMOUNT "
        "FROM GSC_PAYMENT p "
        "JOIN GSC_TRIP_GROUP g ON g.TRIP_ID = p.TRIP_ID AND g.GROUP_NO = p.GROUP_NO "
        "WHERE p.REQUEST_KEY = %s AND p.TRIP_ID = %s AND p.GROUP_NO = %s "
        "  AND g.BOOKED_BY_USER_ID = %s",
        [request_key, trip_id, group_no, user_id],
    )


def get_customer_receipt(user_id: int, payment_id: int) -> dict[str, Any] | None:
    """One payment on a reservation this customer owns, with that reservation's bill now."""
    row = fetch_one(
        "SELECT p.PAYMENT_ID, p.TRIP_ID, p.GROUP_NO, p.PAYMENT_DATE, p.PAYMENT_AMOUNT, "
        "       p.PAYMENT_METHOD, p.REQUEST_KEY, t.TRIP_NAME, g.BOOKING_STATUS, "
        "       b.Total_Due AS TOTAL_DUE, b.Paid AS PAID, "
        "       b.Outstanding_Balance AS BALANCE, b.Payment_Status AS PAYMENT_STATUS "
        "FROM GSC_PAYMENT p "
        "JOIN GSC_TRIP_GROUP g ON g.TRIP_ID = p.TRIP_ID AND g.GROUP_NO = p.GROUP_NO "
        "JOIN GSC_TRIP t ON t.TRIP_ID = p.TRIP_ID "
        "LEFT JOIN GSC_V_GROUP_BALANCE b ON b.TRIP_ID = p.TRIP_ID AND b.GROUP_NO = p.GROUP_NO "
        "WHERE p.PAYMENT_ID = %s AND g.BOOKED_BY_USER_ID = %s",
        [payment_id, user_id],
    )
    if row is None:
        return None
    row["REFERENCE"] = reference(row["TRIP_ID"], row["GROUP_NO"])
    row["METHOD"] = method_label(row["PAYMENT_METHOD"])
    return row


HISTORY_PAGE_SIZE = 25


def customer_paid_reservations(user_id: int) -> list[dict[str, Any]]:
    """This customer's reservations that have at least one payment (history filter choices)."""
    rows = fetch_all(
        "SELECT DISTINCT p.TRIP_ID, p.GROUP_NO, t.TRIP_NAME "
        "FROM GSC_PAYMENT p "
        "JOIN GSC_TRIP_GROUP g ON g.TRIP_ID = p.TRIP_ID AND g.GROUP_NO = p.GROUP_NO "
        "JOIN GSC_TRIP t ON t.TRIP_ID = p.TRIP_ID "
        "WHERE g.BOOKED_BY_USER_ID = %s "
        "ORDER BY p.TRIP_ID, p.GROUP_NO",
        [user_id],
    )
    for row in rows:
        row["REFERENCE"] = reference(row["TRIP_ID"], row["GROUP_NO"])
    return rows


def list_customer_payments(
    user_id: int,
    *,
    trip_id: int | None = None,
    group_no: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[dict[str, Any]]:
    """Every payment on this customer's reservations, newest first (PAY-02).

    Optional filters: one reservation (both key parts), and a UTC date range that
    includes both end days. The conditions are fixed SQL; only values are parameters.
    ``PAYMENT_STATUS`` is the reservation's current status from GSC_V_GROUP_BALANCE.
    """
    sql = (
        "SELECT p.PAYMENT_ID, p.TRIP_ID, p.GROUP_NO, p.PAYMENT_DATE, p.PAYMENT_AMOUNT, "
        "       p.PAYMENT_METHOD, t.TRIP_NAME, g.BOOKING_STATUS, b.Payment_Status AS PAYMENT_STATUS "
        "FROM GSC_PAYMENT p "
        "JOIN GSC_TRIP_GROUP g ON g.TRIP_ID = p.TRIP_ID AND g.GROUP_NO = p.GROUP_NO "
        "JOIN GSC_TRIP t ON t.TRIP_ID = p.TRIP_ID "
        "LEFT JOIN GSC_V_GROUP_BALANCE b ON b.TRIP_ID = p.TRIP_ID AND b.GROUP_NO = p.GROUP_NO "
        "WHERE g.BOOKED_BY_USER_ID = %s"
    )
    params: list[Any] = [user_id]
    if trip_id is not None and group_no is not None:
        sql += " AND p.TRIP_ID = %s AND p.GROUP_NO = %s"
        params += [trip_id, group_no]
    if date_from is not None:
        sql += " AND p.PAYMENT_DATE >= %s"
        params.append(date_from)
    if date_to is not None:
        sql += " AND p.PAYMENT_DATE < %s"  # before the start of the next day
        params.append(date_to + timedelta(days=1))
    sql += " ORDER BY p.PAYMENT_DATE DESC, p.PAYMENT_ID DESC"
    rows = fetch_all(sql, params)
    for row in rows:
        row["REFERENCE"] = reference(row["TRIP_ID"], row["GROUP_NO"])
        row["METHOD"] = method_label(row["PAYMENT_METHOD"])
    return rows
