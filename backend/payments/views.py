"""Customer payment pages (PAY-01; docs/03 F5).

- Pay: ``/my/reservations/<trip>/<group>/pay/``, verified owner only. The form carries a
  request key created when the page is shown; resubmitting it (double click, browser
  retry, Back then Submit) returns the first payment's receipt instead of paying twice.
- Receipt: ``/my/payments/<payment_id>/``, owner only.

Another customer's reservation or payment is a 404 (owner-filtered queries). Business
rules (balance, deadline, cancellation, method) are decided by GSC_SP_RECORD_PAYMENT under
lock; this module only shows its answer.
"""

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render

from accounts.guards import customer_required, verified_customer_required
from bookings.queries import get_reservation
from core.errors import BusinessRuleViolation, Busy, LockTimeout, ValidationFailed

from . import queries, services
from .forms import PaymentForm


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
    else:
        reason = _not_payable_reason(reservation)
        if reason:
            messages.error(request, reason)
            return redirect("bookings:reservation-detail", trip_id, group_no)
        form = PaymentForm(
            initial={"amount": balance, "request_key": services.new_request_key()},
            balance=balance,
        )

    return render(request, "payments/pay.html", {"reservation": reservation, "form": form})


@customer_required
def receipt(request, payment_id: int):
    row = queries.get_customer_receipt(request.user.id, payment_id)
    if row is None:  # missing or someone else's
        raise Http404
    return render(request, "payments/receipt.html", {"payment": row})
