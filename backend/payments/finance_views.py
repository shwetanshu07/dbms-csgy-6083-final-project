"""Finance workspace pages (FIN-01; docs/03 F5, F7), mounted under /staff/finance/.

Finance Employees and Administrators (docs/03 F1: "Payment ledger/balances: all"). Every
view needs ``view_payments``; reservation pages also ``view_reservations``. Operations has
``view_reservations`` but not ``view_payments``, so it gets 403 here and sees clearance
only on its own pages. Reads only; payments are written by payments.services.
"""

import csv
from decimal import Decimal

from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.urls import NoReverseMatch, reverse
from django.utils.http import urlencode

from accounts.guards import staff_permission_required
from accounts.models import User
from core.errors import BusinessRuleViolation, Busy, LockTimeout, ValidationFailed
from core.navigation import url_or_none

from . import analytics, finance_queries, request_keys, services
from .forms import REFERENCE, AnalyticsFilterForm, LedgerFilterForm, OfflinePaymentForm
from .methods import method_label


QUICK_LINKS = (
    ("finance:balances", "Outstanding balances", "Reservations that still owe money, soonest sailing first."),
    ("finance:reservations", "Reservations", "Find a reservation by reference, cruise, owner or status."),
    ("finance:payments", "Payment ledger", "Every payment with date, method and who recorded it."),
    ("finance:analytics", "Financial analytics", "Balances by reservation, top cruises by cash collected."),
)


def _url(name: str, *args) -> str | None:
    """Link to a page a later phase adds (FIN-02), or None until it exists."""
    try:
        return reverse(name, args=args)
    except NoReverseMatch:
        return None


def _int_or_none(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@staff_permission_required("view_payments")
def dashboard(request):
    links = [
        {"url": url, "label": label, "text": text}
        for name, label, text in QUICK_LINKS
        if (url := url_or_none(name))
    ]
    return render(
        request,
        "finance/dashboard.html",
        {
            "figures": finance_queries.dashboard_figures(),
            "recent": finance_queries.recent_payments(),
            "links": links,
        },
    )


@staff_permission_required("view_payments")
@staff_permission_required("view_reservations")
def reservation_list(request):
    cruises = finance_queries.cruise_choices()
    trip_id = _int_or_none(request.GET.get("trip"))
    status = request.GET.get("status", "")
    if status not in dict(finance_queries.STATUS_CHOICES):
        status = ""
    owner = request.GET.get("owner", "").strip()[:100]
    ref = request.GET.get("ref", "").strip()[:20]
    group_no = None
    if ref:
        match = REFERENCE.fullmatch(ref)
        if match:
            trip_id, group_no = int(match.group(1)), _int_or_none(match.group(2))
        else:
            messages.warning(request, "Enter a reference like CARE-0101-0001 (or just the cruise number).")
    rows = finance_queries.list_reservations(trip_id=trip_id, group_no=group_no, owner=owner, status=status)
    page = Paginator(rows, finance_queries.RESERVATION_PAGE_SIZE).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    return render(
        request,
        "finance/reservations.html",
        {
            "page": page,
            "total": len(rows),
            "cruises": cruises,
            "trip_id": trip_id,
            "status": status,
            "statuses": finance_queries.STATUS_CHOICES,
            "owner": owner,
            "ref": ref,
            "query": query.urlencode(),
            "filtered": bool(trip_id or status or owner or ref),
        },
    )


@staff_permission_required("view_payments")
@staff_permission_required("view_reservations")
def reservation_detail(request, trip_id: int, group_no: int):
    reservation = finance_queries.get_reservation(trip_id, group_no)
    if reservation is None:
        raise Http404
    # The payment list below shows any payment just recorded: retire its key (FIN-02).
    key = request_keys.pending(request.session, request_keys.STAFF, trip_id, group_no)
    if key and finance_queries.find_payment_by_key(trip_id, group_no, key):
        request_keys.retire(request.session, request_keys.STAFF, trip_id, group_no, key)
    return render(
        request,
        "finance/reservation_detail.html",
        {
            "r": reservation,
            "travelers": finance_queries.reservation_travelers(trip_id, group_no),
            "payments": finance_queries.reservation_payments(trip_id, group_no),
            "record_url": (
                _url("finance:record-payment", trip_id, group_no)
                if reservation["TIMEFRAME"] == "UPCOMING" and (reservation["BALANCE"] or 0) > 0
                and request.user.has_perm("accounts.record_offline_payment")
                else None
            ),
        },
    )


def _owed(rows) -> Decimal:
    """Sum of positive balances; rows with a bill that can't be calculated add nothing."""
    return sum((r["BALANCE"] for r in rows if r["BALANCE"] is not None and r["BALANCE"] > 0), Decimal("0.00"))


@staff_permission_required("view_payments")
def balances(request):
    data = finance_queries.outstanding_balances()
    return render(
        request,
        "finance/balances.html",
        {
            "upcoming": data["upcoming"],
            "after_boarding": data["after_boarding"],
            "upcoming_total": _owed(data["upcoming"]),
            "after_total": _owed(data["after_boarding"]),
        },
    )


# --------------------------------------------------------------------------- ledger


def _ledger_form(request) -> LedgerFilterForm:
    return LedgerFilterForm(
        request.GET or None,
        cruises=finance_queries.cruise_choices(),
        channels=finance_queries.CHANNEL_CHOICES,
    )


def _filters(form: LedgerFilterForm) -> dict:
    return form.filters() if form.is_bound and form.is_valid() else {}


@staff_permission_required("view_payments")
def ledger(request):
    """Every payment, newest first, with filters and totals over all matches (docs/03 F5).

    Invalid filters are shown as form errors and the full ledger is listed instead.
    """
    form = _ledger_form(request)
    filters = _filters(form)
    rows = finance_queries.list_payments(**filters)
    page = Paginator(rows, finance_queries.LEDGER_PAGE_SIZE).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    return render(
        request,
        "finance/payments.html",
        {
            "form": form,
            "page": page,
            "count": len(rows),
            "total": sum((r["PAYMENT_AMOUNT"] for r in rows), Decimal("0.00")),
            "filtered": any(v not in (None, "") for v in filters.values()),
            "query": query.urlencode(),
        },
    )


# Spreadsheet apps run a cell that starts with one of these as a formula ("CSV injection").
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
CSV_COLUMNS = (
    "Date (UTC)", "Payment ID", "Reference", "Cruise", "Customer", "Method", "Channel",
    "Recorded by", "Amount (USD)",
)


def _cell(value) -> str:
    """One CSV cell; text that a spreadsheet would treat as a formula is prefixed with '."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(_FORMULA_START) else text


@staff_permission_required("view_payments")
def ledger_csv(request):
    """The filtered ledger as CSV: same query and guard as the page. No request keys or
    traveler data. Invalid filters go back to the page, which explains them."""
    form = _ledger_form(request)
    if form.is_bound and not form.is_valid():
        messages.error(request, "Fix the filters before downloading.")
        return redirect(f"{reverse('finance:payments')}?{request.GET.urlencode()}")
    rows = finance_queries.list_payments(**_filters(form))

    stamp = timezone.now().strftime("%Y%m%d-%H%M")
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="care-payments-{stamp}.csv"'
    writer = csv.writer(response)
    writer.writerow(CSV_COLUMNS)
    for r in rows:
        writer.writerow(
            [
                _cell(r["PAYMENT_DATE"].strftime("%Y-%m-%d %H:%M:%S")),
                _cell(r["PAYMENT_ID"]),
                _cell(r["REFERENCE"]),
                _cell(r["TRIP_NAME"]),
                _cell(r["OWNER_NAME"] or r["OWNER_USERNAME"]),
                _cell(r["METHOD"]),
                _cell((r["CHANNEL"] or "").lower()),
                _cell(r["RECORDED_BY"]),
                _cell(f"{r['PAYMENT_AMOUNT']:.2f}"),
            ]
        )
    return response


# --------------------------------------------------------------------------- offline payment


def _not_recordable_reason(r: dict) -> str | None:
    """Why no new payment can be recorded (shown before the form). None if it can."""
    if r["BOOKING_STATUS"] != "RESERVED":
        return "This reservation is canceled."
    if r["TIMEFRAME"] != "UPCOMING":
        return "Payments are closed for this cruise: boarding has started."
    if r["TOTAL_DUE"] is None:
        return "This reservation's bill can't be calculated, so no payment can be recorded."
    if r["BALANCE"] <= 0:
        return "This reservation is already fully paid."
    return None


@staff_permission_required("view_payments")
@staff_permission_required("record_offline_payment")
def record_payment(request, trip_id: int, group_no: int):
    """Record money already received for a reservation (FIN-02; docs/01 B7, docs/03 F5).

    Same service, procedure, locks, balance check, request key and audit as a customer
    payment; the procedure allows all five methods for Finance/Admin and marks the audit
    row OFFLINE. After recording, back to the reservation page, which lists the payment.
    """
    reservation = finance_queries.get_reservation(trip_id, group_no)
    if reservation is None:
        raise Http404
    detail = redirect("finance:reservation-detail", trip_id, group_no)

    if request.method == "POST":
        # A well-formed POST always reaches the procedure: it may be a retry of a payment
        # that already went through, which only the procedure can recognize.
        form = OfflinePaymentForm(request.POST, balance=reservation["BALANCE"])
        if "request_key" in form.errors:
            messages.error(request, form.errors["request_key"][0])
            return redirect("finance:record-payment", trip_id, group_no)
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
                what = (f"Payment #{receipt['PAYMENT_ID']} of ${receipt['PAYMENT_AMOUNT']:,.2f} "
                        f"({method_label(receipt['PAYMENT_METHOD'])})")
                if receipt["REPLAYED"]:
                    messages.info(request, f"{what} was already recorded.")
                else:
                    messages.success(
                        request,
                        f"{what} recorded for {reservation['REFERENCE']}. "
                        f"Balance now ${receipt['BALANCE']:,.2f}.",
                    )
                return detail
        return render(request, "finance/record_payment.html", {"r": reservation, "form": form})

    # GET: reuse the pending key unless it has already paid (payments/request_keys.py).
    key = request_keys.pending(request.session, request_keys.STAFF, trip_id, group_no)
    if key:
        earlier = finance_queries.find_payment_by_key(trip_id, group_no, key)
        if earlier:
            messages.info(
                request,
                f"Payment #{earlier['PAYMENT_ID']} of ${earlier['PAYMENT_AMOUNT']:,.2f} "
                f"({method_label(earlier['PAYMENT_METHOD'])}) was recorded.",
            )
            return detail
    reason = _not_recordable_reason(reservation)
    if reason:
        messages.error(request, reason)
        return detail
    key = request_keys.pending_or_new(request.session, request_keys.STAFF, trip_id, group_no)
    form = OfflinePaymentForm(initial={"request_key": key}, balance=reservation["BALANCE"])
    return render(request, "finance/record_payment.html", {"r": reservation, "form": form})


# --------------------------------------------------------------------------- analytics

LARGEST_BALANCES = 10  # the rest are on the Outstanding balances page


def _period(date_from, date_to) -> str:
    """The Q6 payment window in words, e.g. "1 Jan 2026 – 31 Mar 2026"."""
    def day(d):
        return f"{d.day} {d:%b %Y}"

    if date_from and date_to:
        return f"{day(date_from)} – {day(date_to)}"
    if date_from:
        return f"From {day(date_from)}"
    if date_to:
        return f"Up to {day(date_to)}"
    return "All time"


def _query_string(values: dict) -> str:
    kept = {k: v.isoformat() if hasattr(v, "isoformat") else v for k, v in values.items() if v is not None}
    return "?" + urlencode(kept) if kept else ""


@staff_permission_required("view_financial_reports")
def analytics_page(request):
    """Financial analytics (docs/03 F8), run live on MySQL.

    Two sections, each with its own filter: payments received (date range: monthly chart
    and top cruises, Q6) and balances (cruise: payment status chart and largest balances,
    Q5). Applying one filter keeps the other. The SQL, business questions and full results
    belong in the report, not on this page.
    """
    form = AnalyticsFilterForm(request.GET or None, cruises=finance_queries.cruise_choices())
    cleaned = {}
    if form.is_bound:
        form.is_valid()  # cleaned_data keeps the valid fields, so a bad date doesn't drop the cruise
        cleaned = form.cleaned_data
    trip_id = cleaned.get("trip")
    dates_ok = not form.non_field_errors()  # start after end: ignore both dates
    date_from = cleaned.get("date_from") if dates_ok else None
    date_to = cleaned.get("date_to") if dates_ok else None

    top_cruises = analytics.run("Q6_TOP_CRUISES_BY_CASH", {"date_from": date_from, "date_to": date_to})
    monthly = _every_month(analytics.run("FIN_MONTHLY_CASH", {"date_from": date_from, "date_to": date_to}))
    statuses = analytics.run("FIN_PAYMENT_STATUS", {"trip_id": trip_id})
    owing = [r for r in analytics.run("Q5_RESERVATION_BALANCES", {"trip_id": trip_id})
             if r["Outstanding_Balance"] is not None and r["Outstanding_Balance"] > 0]
    largest = owing[:LARGEST_BALANCES]
    names = {
        u.username: u.get_full_name() or u.username
        for u in User.objects.filter(username__in={r["Customer"] for r in largest if r["Customer"]})
    }
    status_words = dict(finance_queries.STATUS_CHOICES)  # "INVALID" -> "Billing error", ...

    url = reverse("finance:analytics")
    return render(
        request,
        "finance/analytics.html",
        {
            "form": form,
            "trip_id": trip_id,
            "date_from": date_from,
            "date_to": date_to,
            "clear_dates_url": url + _query_string({"trip": trip_id}) if (date_from or date_to) else None,
            "clear_trip_url": url + _query_string({"date_from": date_from, "date_to": date_to}) if trip_id else None,
            "period": _period(date_from, date_to),
            "top_cruises": top_cruises,
            "largest": [
                {
                    "ref": r["Reservation"],
                    "trip_id": r["Trip_ID"],
                    "group_no": r["Group_No"],
                    "customer": names.get(r["Customer"], r["Customer"] or "—"),
                    "cruise": r["Cruise"],
                    "total": r["Total_Due"],
                    "paid": r["Paid"],
                    "balance": r["Outstanding_Balance"],
                    "label": r["Payment_Status"],
                }
                for r in largest
            ],
            "owing_count": len(owing),
            # Drawn by static/js/finance_analytics.js (Chart.js) from the json_script copy.
            "charts": {
                "monthly": {
                    "labels": [r["Month"] for r in monthly],
                    "values": [float(r["Cash_Collected"]) for r in monthly],
                    "payments": [r["Payments"] for r in monthly],
                },
                "status": {
                    "keys": [r["Payment_Status"] for r in statuses],
                    "labels": [status_words.get(r["Payment_Status"], r["Payment_Status"].capitalize()) for r in statuses],
                    "counts": [r["Reservations"] for r in statuses],
                    "outstanding": [float(r["Outstanding"]) for r in statuses],
                },
            },
            "monthly_total": sum((r["Cash_Collected"] for r in monthly), Decimal("0.00")),
            "status_counts": [{"label": r["Payment_Status"], "value": r["Reservations"]} for r in statuses],
        },
    )


def _every_month(rows: list[dict]) -> list[dict]:
    """FIN_MONTHLY_CASH rows, first month to last, with months that had no payments as $0.

    GROUP BY leaves those months out; a column chart over time must still show them.
    """
    if not rows:
        return []
    by_month = {r["Month"]: r for r in rows}
    year, month = (int(part) for part in rows[0]["Month"].split("-"))
    filled = []
    while (key := f"{year}-{month:02d}") <= rows[-1]["Month"]:
        filled.append(by_month.get(key, {"Month": key, "Payments": 0, "Cash_Collected": Decimal("0.00")}))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return filled
