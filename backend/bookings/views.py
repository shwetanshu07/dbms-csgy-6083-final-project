"""Customer pages (CUS-01 onwards, docs/03 F3-F4).

Every view is ``@customer_required`` (or ``@verified_customer_required`` for booking and
payment steps) and reads only the signed-in customer's rows through ``bookings.queries``.
"""

from decimal import Decimal

from django.shortcuts import render
from django.urls import NoReverseMatch, reverse

from accounts.guards import customer_required

from . import queries

PAYMENT_METHODS = {
    "CREDIT_CARD": "Credit card",
    "DEBIT_CARD": "Debit card",
    "CASH": "Cash",
    "CHECK": "Check",
    "WIRE": "Wire transfer",
}


def _url(name: str, *args) -> str | None:
    """Link to a page that a later task adds (None until it exists)."""
    try:
        return reverse(name, args=args)
    except NoReverseMatch:
        return None


@customer_required
def dashboard(request):
    reservations = queries.list_reservations(request.user.id)
    for row in reservations:
        row["DETAIL_URL"] = _url("bookings:reservation-detail", row["TRIP_ID"], row["GROUP_NO"])
    upcoming = [r for r in reservations if r["TIMEFRAME"] == "UPCOMING"]
    history = [r for r in reservations if r["TIMEFRAME"] != "UPCOMING"]
    # Only valid bills count towards money owed; INVALID bills are flagged in the table.
    outstanding = sum(
        (r["BALANCE"] for r in upcoming if r["PAYMENT_STATUS"] != "INVALID" and r["BALANCE"] > 0),
        Decimal("0.00"),
    )
    payments = queries.recent_payments(request.user.id)
    for payment in payments:
        payment["METHOD"] = PAYMENT_METHODS.get(payment["PAYMENT_METHOD"], payment["PAYMENT_METHOD"])

    return render(
        request,
        "bookings/dashboard.html",
        {
            "upcoming": upcoming,
            "next_sailing": upcoming[0] if upcoming else None,
            # Most recent first; the full list is on My reservations.
            "history": list(reversed(history))[:5],
            "history_count": len(history),
            "traveller_count": queries.count_travellers(request.user.id),
            "outstanding": outstanding,
            "payments": payments,
            "reservations_url": _url("bookings:reservations"),
            "travellers_url": _url("bookings:travellers"),
            "payments_url": _url("payments:history"),
        },
    )
