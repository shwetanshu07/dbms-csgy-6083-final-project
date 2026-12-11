"""My reservations, reservation detail, cancel and add packages (CUS-05; docs/03 F4).

Every page loads the reservation with ``queries.get_reservation``, which filters on the
signed-in customer, so another customer's reservation is a 404. Buttons are only shown
when a change is allowed, but the stored procedures check the same rules again under
lock, so a stale page or a hand-made POST cannot get around them.

What may change (docs/01 B5):
- before boarding, on an OPEN or CLOSED cruise, while the reservation is active:
  - no payment yet: edit (the booking wizard in edit mode, wizard_views) or cancel
  - any time: add packages
- never after boarding starts, once canceled, or after the cruise is completed.
"""

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse

from accounts.guards import customer_required
from core.errors import BusinessRuleViolation, Busy, LockTimeout
from cruises.queries import list_packages

from . import billing, booking, queries, wizard

TAMPERED = "That selection isn't available. Please choose again."
PAYMENT_METHODS = {
    "CREDIT_CARD": "Credit card",
    "DEBIT_CARD": "Debit card",
    "CASH": "Cash",
    "CHECK": "Check",
    "WIRE": "Wire transfer",
}


def _url(name: str, *args) -> str | None:
    """Link to a page that may not exist yet (e.g. payments, PAY-01)."""
    try:
        return reverse(name, args=args)
    except NoReverseMatch:
        return None


def _reservation_or_404(request, trip_id: int, group_no: int) -> dict:
    reservation = queries.get_reservation(request.user.id, trip_id, group_no)
    if reservation is None:  # missing or someone else's
        raise Http404
    return reservation


def _detail(trip_id: int, group_no: int):
    return redirect("bookings:reservation-detail", trip_id, group_no)


def _bill(reservation: dict, members: list[dict], packages: list[dict]) -> dict | None:
    """Itemized lines with the shared formula; None if a fare is missing (billing error).

    The totals shown come from GSC_V_GROUP_BALANCE; this only splits them per traveler.
    """
    if not members or any(m["NIGHTLY_FARE"] is None for m in members):
        return None
    by_member: dict[int, list[dict]] = {}
    for p in packages:
        by_member.setdefault(p["PASSENGER_ID"], []).append(
            {"name": p["PACKAGE_NAME"], "price": p["PRICE"], "basis": p["CHARGE_BASIS"]}
        )
    summary = billing.quote(
        reservation["NIGHTS"],
        [
            {
                "name": m["FULL_NAME"],
                "age": m["AGE"],
                "nightly_fare": m["NIGHTLY_FARE"],
                "packages": by_member.get(m["PASSENGER_ID"], []),
            }
            for m in members
        ],
    )
    for line, member in zip(summary["lines"], members):
        line["room_no"] = member["ROOM_NO"]
    return summary


def _change_error(request, exc) -> None:
    messages.error(request, exc.message)


# --------------------------------------------------------------------------- pages


@customer_required
def reservation_list(request):
    reservations = queries.list_reservations(request.user.id)
    upcoming = [r for r in reservations if r["TIMEFRAME"] == "UPCOMING"]
    history = list(reversed([r for r in reservations if r["TIMEFRAME"] != "UPCOMING"]))
    return render(request, "bookings/reservations.html", {"upcoming": upcoming, "history": history})


@customer_required
def reservation_detail(request, trip_id: int, group_no: int):
    reservation = _reservation_or_404(request, trip_id, group_no)
    members = queries.reservation_members(trip_id, group_no)
    packages = queries.reservation_packages(trip_id, group_no)
    payments = queries.reservation_payments(trip_id, group_no)
    for payment in payments:
        payment["METHOD"] = PAYMENT_METHODS.get(payment["PAYMENT_METHOD"], payment["PAYMENT_METHOD"])

    can_change = reservation["CAN_CHANGE"]
    unpaid = not reservation["HAS_PAYMENT"]
    owes = reservation["BALANCE"] is not None and reservation["BALANCE"] > 0
    return render(
        request,
        "bookings/reservation_detail.html",
        {
            "reservation": reservation,
            "members": members,
            "summary": _bill(reservation, members, packages),
            "payments": payments,
            "stops": queries.trip_stops(trip_id),
            "can_change": can_change,
            "cancel_url": _url("bookings:reservation-cancel", trip_id, group_no) if can_change and unpaid else None,
            "edit_url": _url("bookings:reservation-edit", trip_id, group_no) if can_change and unpaid else None,
            "add_packages_url": _url("bookings:reservation-packages", trip_id, group_no) if can_change else None,
            "pay_url": _url("payments:pay", trip_id, group_no) if can_change and owes else None,
        },
    )


@customer_required
def reservation_cancel(request, trip_id: int, group_no: int):
    """GET asks for confirmation; POST cancels (GSC_SP_CANCEL_BOOKING)."""
    reservation = _reservation_or_404(request, trip_id, group_no)
    if request.method == "POST":
        try:
            booking.cancel_booking(request.user.id, trip_id, group_no)
        except (BusinessRuleViolation, LockTimeout, Busy) as exc:
            _change_error(request, exc)
            return _detail(trip_id, group_no)
        messages.success(
            request,
            f"Reservation {reservation['REFERENCE']} is canceled. Its rooms are released and "
            "your travelers can be booked again.",
        )
        return _detail(trip_id, group_no)

    allowed = reservation["CAN_CHANGE"] and not reservation["HAS_PAYMENT"]
    return render(
        request,
        "bookings/reservation_cancel.html",
        {"reservation": reservation, "allowed": allowed},
    )


@customer_required
def reservation_add_packages(request, trip_id: int, group_no: int):
    """Per-traveler checkboxes for eligible packages not yet bought (GSC_SP_ADD_PACKAGES)."""
    reservation = _reservation_or_404(request, trip_id, group_no)
    if not reservation["CAN_CHANGE"]:
        messages.error(request, "This reservation can no longer be changed.")
        return _detail(trip_id, group_no)

    members = queries.reservation_members(trip_id, group_no)
    owned = {(p["PASSENGER_ID"], p["PACKAGE_ID"]) for p in queries.reservation_packages(trip_id, group_no)}
    catalog = list_packages()

    def can_add(member: dict, package: dict) -> bool:
        return member["AGE"] >= package["MIN_AGE"] and (member["PASSENGER_ID"], package["PACKAGE_ID"]) not in owned

    errors: list[str] = []
    checked: set[tuple[int, int]] = set()
    if request.method == "POST":
        chosen = []
        for m in members:
            ids = wizard.parse_ids(request.POST.getlist(f"pkg_{m['PASSENGER_ID']}"))
            allowed = {p["PACKAGE_ID"] for p in catalog if can_add(m, p)}
            if ids is None or any(k not in allowed for k in ids):
                errors = [TAMPERED]
                ids = [k for k in (ids or []) if k in allowed]
            for k in sorted(set(ids)):
                chosen.append({"passenger_id": m["PASSENGER_ID"], "package_id": k})
                checked.add((m["PASSENGER_ID"], k))
        if not errors and not chosen:
            errors = ["Choose at least one package to add."]
        if not errors:
            try:
                result = booking.add_packages(request.user.id, trip_id, group_no, chosen)
            except (BusinessRuleViolation, LockTimeout, Busy) as exc:
                errors = [exc.message]
            else:
                count = len(chosen)
                messages.success(
                    request,
                    f"Added {count} package{'s' if count != 1 else ''}. "
                    f"New total ${result['TOTAL_DUE']:,.2f}.",
                )
                return _detail(trip_id, group_no)

    nights = reservation["NIGHTS"]
    people = []
    for m in members:
        options = []
        for p in catalog:
            options.append(
                {
                    "package": p,
                    "owned": (m["PASSENGER_ID"], p["PACKAGE_ID"]) in owned,
                    "eligible": m["AGE"] >= p["MIN_AGE"],
                    "checked": (m["PASSENGER_ID"], p["PACKAGE_ID"]) in checked,
                    "trip_price": billing.package_charge(p["PRICE"], p["CHARGE_BASIS"], nights),
                }
            )
        people.append({"traveler": m, "options": options})
    return render(
        request,
        "bookings/reservation_packages.html",
        {"reservation": reservation, "people": people, "errors": errors},
    )
