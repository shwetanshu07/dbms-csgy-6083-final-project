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

from . import queries, travelers
from .forms import TravelerForm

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
            "traveler_count": queries.count_travelers(request.user.id),
            "outstanding": outstanding,
            "payments": payments,
            "reservations_url": _url("bookings:reservations"),
            "travelers_url": _url("bookings:travelers"),
            "payments_url": _url("payments:history"),
        },
    )


# --------------------------------------------------------------------------- travelers (CUS-02)

TRAVELERS_PER_PAGE = 25


def _safe_next(request) -> str | None:
    """Where to return after adding a traveler (the booking wizard uses this).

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


def _owned_traveler_or_404(request, passenger_id: int) -> dict:
    row = queries.get_traveler(request.user.id, passenger_id)
    if row is None:  # missing or someone else's: same answer (docs/03 F1)
        raise Http404
    return row


def _form_initial(row: dict) -> dict:
    return {field: row[column] for field, column in travelers.COLUMNS.items()}


@customer_required
def traveler_list(request):
    rows = queries.list_travelers(request.user.id)
    page = Paginator(rows, TRAVELERS_PER_PAGE).get_page(request.GET.get("page"))
    return render(request, "bookings/travelers.html", {"page": page, "total": len(rows)})


@customer_required
def traveler_add(request):
    next_url = _safe_next(request)
    form = TravelerForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            travelers.create_traveler(request.user.id, form.cleaned_data)
        except ValidationFailed as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, f"{form.cleaned_data['first_name']} was added to your travelers.")
            return redirect(next_url or "bookings:travelers")
    return render(
        request,
        "bookings/traveler_form.html",
        {"form": form, "next": next_url, "cancel_url": next_url or reverse("bookings:travelers")},
    )


@customer_required
def traveler_edit(request, passenger_id: int):
    row = _owned_traveler_or_404(request, passenger_id)
    form = TravelerForm(
        request.POST or None,
        initial=_form_initial(row),
        dob_locked=row["RESERVATION_COUNT"] > 0,
    )
    if request.method == "POST" and form.is_valid():
        try:
            changed = travelers.update_traveler(request.user.id, passenger_id, form.cleaned_data)
        except NotFound:
            raise Http404 from None
        except ValidationFailed as exc:
            form.add_error("dob" if exc.code == "dob_locked" else None, exc.message)
        else:
            if changed:
                messages.success(request, f"{form.cleaned_data['first_name']}'s profile was saved.")
            else:
                messages.info(request, "Nothing changed.")
            return redirect("bookings:travelers")
    return render(
        request,
        "bookings/traveler_form.html",
        {"form": form, "traveler": row, "cancel_url": reverse("bookings:travelers")},
    )


@customer_required
def traveler_delete(request, passenger_id: int):
    """GET shows a confirmation page; POST deletes (docs/07: destructive actions confirm)."""
    row = _owned_traveler_or_404(request, passenger_id)
    if request.method == "POST":
        try:
            travelers.delete_traveler(request.user.id, passenger_id)
        except NotFound:
            raise Http404 from None
        except Conflict as exc:
            messages.error(request, exc.message)
        else:
            messages.success(request, f"{row['FULL_NAME']} was deleted.")
        return redirect("bookings:travelers")
    return render(request, "bookings/traveler_delete.html", {"traveler": row})
