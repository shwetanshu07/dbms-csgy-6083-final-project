"""Read queries for payment pages (PAY-01, PAY-02).

Customer queries take the signed-in customer's id and filter on the reservation owner
(``BOOKED_BY_USER_ID``) in SQL, so another account's payment is simply not found
(docs/01 B3, docs/05 T4). Bill figures come from GSC_V_GROUP_BALANCE (docs/04 O1).
"""

from typing import Any

from bookings.queries import reference
from core.db import fetch_one

from .methods import method_label


def get_customer_receipt(user_id: int, payment_id: int) -> dict[str, Any] | None:
    """One payment on a reservation this customer owns, with that reservation's bill now."""
    row = fetch_one(
        "SELECT p.PAYMENT_ID, p.TRIP_ID, p.GROUP_NO, p.PAYMENT_DATE, p.PAYMENT_AMOUNT, "
        "       p.PAYMENT_METHOD, t.TRIP_NAME, g.BOOKING_STATUS, "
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
