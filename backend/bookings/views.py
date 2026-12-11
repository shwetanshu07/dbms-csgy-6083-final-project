"""Customer pages (CUS-01 onwards, docs/03 F3-F4).

Every view is ``@customer_required`` (or ``@verified_customer_required`` for booking and
payment steps) and reads only the signed-in customer's rows through ``bookings.queries``.
"""

from decimal import Decimal

from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils.http import url_has_allowed_host_and_scheme

from accounts.guards import customer_required
from core.errors import Conflict, NotFound, ValidationFailed

from . import queries, travellers
from .forms import TravellerForm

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


# --------------------------------------------------------------------------- travellers (CUS-02)

TRAVELLERS_PER_PAGE = 25


def _safe_next(request) -> str | None:
    """Where to return after adding a traveller (the booking wizard uses this).

    Only a path inside the customer area on this site is accepted, so the link can't
    send anyone elsewhere.
    """
    target = request.POST.get("next") or request.GET.get("next")
    if (
        target
        and target.startswith("/my/")
        and url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure())
    ):
        return target
    return None


def _owned_traveller_or_404(request, passenger_id: int) -> dict:
    row = queries.get_traveller(request.user.id, passenger_id)
    if row is None:  # missing or someone else's: same answer (docs/03 F1)
        raise Http404
    return row


def _form_initial(row: dict) -> dict:
    return {field: row[column] for field, column in travellers.COLUMNS.items()}


@customer_required
def traveller_list(request):
    rows = queries.list_travellers(request.user.id)
    page = Paginator(rows, TRAVELLERS_PER_PAGE).get_page(request.GET.get("page"))
    return render(request, "bookings/travellers.html", {"page": page, "total": len(rows)})


@customer_required
def traveller_add(request):
    next_url = _safe_next(request)
    form = TravellerForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            travellers.create_traveller(request.user.id, form.cleaned_data)
        except ValidationFailed as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, f"{form.cleaned_data['first_name']} was added to your travellers.")
            return redirect(next_url or "bookings:travellers")
    return render(
        request,
        "bookings/traveller_form.html",
        {"form": form, "next": next_url, "cancel_url": next_url or reverse("bookings:travellers")},
    )


@customer_required
def traveller_edit(request, passenger_id: int):
    row = _owned_traveller_or_404(request, passenger_id)
    form = TravellerForm(
        request.POST or None,
        initial=_form_initial(row),
        dob_locked=row["RESERVATION_COUNT"] > 0,
    )
    if request.method == "POST" and form.is_valid():
        try:
            changed = travellers.update_traveller(request.user.id, passenger_id, form.cleaned_data)
        except NotFound:
            raise Http404 from None
        except ValidationFailed as exc:
            form.add_error("dob" if exc.code == "dob_locked" else None, exc.message)
        else:
            if changed:
                messages.success(request, f"{form.cleaned_data['first_name']}'s profile was saved.")
            else:
                messages.info(request, "Nothing changed.")
            return redirect("bookings:travellers")
    return render(
        request,
        "bookings/traveller_form.html",
        {"form": form, "traveller": row, "cancel_url": reverse("bookings:travellers")},
    )


@customer_required
def traveller_delete(request, passenger_id: int):
    """GET shows a confirmation page; POST deletes (docs/07: destructive actions confirm)."""
    row = _owned_traveller_or_404(request, passenger_id)
    if request.method == "POST":
        try:
            travellers.delete_traveller(request.user.id, passenger_id)
        except NotFound:
            raise Http404 from None
        except Conflict as exc:
            messages.error(request, exc.message)
        else:
            messages.success(request, f"{row['FULL_NAME']} was deleted.")
        return redirect("bookings:travellers")
    return render(request, "bookings/traveller_delete.html", {"traveller": row})
