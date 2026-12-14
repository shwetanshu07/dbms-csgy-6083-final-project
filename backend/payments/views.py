"""Customer payment pages (PAY-01; docs/03 F5).

- Pay: ``/my/reservations/<trip>/<group>/pay/``, verified owner only.
- Receipt: ``/my/payments/<payment_id>/``, owner only.
- History: ``/my/payments/``, the signed-in customer's payments only (PAY-02).

Another customer's reservation or payment is a 404 (owner-filtered queries). Business
rules (balance, deadline, cancellation, method) are decided by GSC_SP_RECORD_PAYMENT under
lock; this module only shows its answer.

Request keys: one per intentional payment, kept in the session per reservation so a
reload is still a retry (payments/request_keys.py has the full lifecycle). Viewing a
payment's receipt retires its key.
"""

from decimal import Decimal

from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import redirect, render

from accounts.guards import customer_required, verified_customer_required
from bookings.queries import get_reservation
from core.errors import BusinessRuleViolation, Busy, LockTimeout, ValidationFailed

from . import queries, request_keys, services
from .forms import PaymentForm, PaymentHistoryFilterForm

def _reservation_or_404(request, trip_id: int, group_no: int) -> dict:
    reservation = get_reservation(request.user.id, trip_id, group_no)
    if reservation is None:  # missing or someone else's
        raise Http404
    return reservation


def _not_payable_reason(reservation: dict) -> str | None:
    """Why a new payment can't start (shown before the form). None if it can."""
    if reservation["BOOKING_STATUS"] != "RESERVED":
        return "This reservation is canceled."
    if not reservation["CAN_CHANGE"]:
        return "Payments are closed for this cruise: boarding has started."
    if reservation["TOTAL_DUE"] is None:
        return "This reservation's bill could not be calculated, so it cannot be paid. Please contact us."
    if reservation["BALANCE"] <= 0:
        return "This reservation is already fully paid."
    return None


@verified_customer_required
def pay(request, trip_id: int, group_no: int):
    reservation = _reservation_or_404(request, trip_id, group_no)
    balance = reservation["BALANCE"]

    if request.method == "POST":
        # Always hand a well-formed POST to the procedure, even if the page now looks
        # unpayable: it may be a retry of a payment that already went through, and only
        # the procedure can return that receipt (docs/01 B7).
        form = PaymentForm(request.POST, balance=balance)
        if "request_key" in form.errors:
            messages.error(request, form.errors["request_key"][0])
            return redirect("payments:pay", trip_id, group_no)
        if form.is_valid():
            data = form.cleaned_data
            try:
                receipt = services.record_payment(
                    request.user.id, trip_id, group_no,
                    data["amount"], data["method"], data["request_key"],
                )
            except (BusinessRuleViolation, LockTimeout, Busy, ValidationFailed) as exc:
                form.add_error(None, exc.message)
            else:
                if receipt["REPLAYED"]:
                    messages.info(request, "This payment was already recorded. Here is its receipt.")
                else:
                    messages.success(request, f"Payment of ${receipt['PAYMENT_AMOUNT']:,.2f} recorded.")
                return redirect("payments:receipt", receipt["PAYMENT_ID"])
        return render(request, "payments/pay.html", {"reservation": reservation, "form": form})

    # GET: reuse the pending key unless it has already paid (step 3 above).
    key = request_keys.pending(request.session, request_keys.CUSTOMER, trip_id, group_no)
    if key:
        earlier = queries.find_customer_payment_by_key(request.user.id, trip_id, group_no, key)
        if earlier:
            messages.info(
                request,
                f"Your payment of ${earlier['PAYMENT_AMOUNT']:,.2f} went through. Here is its receipt.",
            )
            return redirect("payments:receipt", earlier["PAYMENT_ID"])
    reason = _not_payable_reason(reservation)
    if reason:
        messages.error(request, reason)
        return redirect("bookings:reservation-detail", trip_id, group_no)
    key = request_keys.pending_or_new(request.session, request_keys.CUSTOMER, trip_id, group_no)
    form = PaymentForm(initial={"amount": balance, "request_key": key}, balance=balance)
    return render(request, "payments/pay.html", {"reservation": reservation, "form": form})


@customer_required
def receipt(request, payment_id: int):
    row = queries.get_customer_receipt(request.user.id, payment_id)
    if row is None:  # missing or someone else's
        raise Http404
    # The customer has now seen this payment: retire its key (step 4 above).
    request_keys.retire(request.session, request_keys.CUSTOMER, row["TRIP_ID"], row["GROUP_NO"], row["REQUEST_KEY"])
    return render(request, "payments/receipt.html", {"payment": row})


@customer_required
def history(request):
    """All payments on the signed-in customer's reservations, newest first, with filters.

    Invalid filters are shown as form errors and the full list is returned instead.
    """
    form = PaymentHistoryFilterForm(
        request.GET or None, reservations=queries.customer_paid_reservations(request.user.id)
    )
    filters = form.filters() if form.is_bound and form.is_valid() else {}
    rows = queries.list_customer_payments(request.user.id, **filters)
    page = Paginator(rows, queries.HISTORY_PAGE_SIZE).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    return render(
        request,
        "payments/history.html",
        {
            "form": form,
            "page": page,
            "count": len(rows),
            "total_paid": sum((r["PAYMENT_AMOUNT"] for r in rows), Decimal("0.00")),
            "filtered": any(v is not None for v in filters.values()),
            "query": query.urlencode(),
        },
    )
