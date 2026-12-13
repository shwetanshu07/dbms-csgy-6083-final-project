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

from accounts.guards import staff_permission_required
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

# The two assessed financial SQLs (docs/04 O2, docs/01 B9): category, business question.
FINANCIAL_REPORTS = (
    {
        "id": "Q5",
        "name": "Q5_RESERVATION_BALANCES",
        "category": "WITH clause (CTEs / inline views)",
        "title": "Reservation billing and outstanding balance",
        "question": (
            "How much is due, paid and outstanding for each active reservation, and which "
            "bills can't be calculated? Largest balance first, to set collection priorities."
        ),
        "how": (
            "Room charges, package charges and payments are each aggregated in their own CTE "
            "and only then joined on both key parts, so one-to-many rows never multiply "
            "(no fan-out). A missing room, fare or age makes the bill INVALID instead of $0."
        ),
        "variables": ("trip_id",),
    },
    {
        "id": "Q6",
        "name": "Q6_TOP_CRUISES_BY_CASH",
        "category": "Top N (ORDER BY ... LIMIT 5)",
        "title": "Top five cruises by cash collected",
        "question": (
            "Which five published cruises have collected the most money from reservation "
            "payments? Cash receipts, not profit or recognized revenue."
        ),
        "how": (
            "Cruises with no payments still appear with $0 (LEFT JOINs, the date window is in "
            "the JOIN condition). Ties are broken by trip id."
        ),
        "variables": ("date_from", "date_to"),
    },
)


def _sql_literal(value) -> str:
    """Display only: how a validated input looks in the SET line (None, int or date)."""
    if value is None:
        return "NULL"
    if isinstance(value, int):
        return str(value)
    return f"'{value.isoformat()}'"


@staff_permission_required("view_financial_reports")
def analytics_page(request):
    """Financial analytics (docs/03 F8): Q5, Q6 and charts, run live on MySQL.

    Each report shows its business question, the inputs used, the actual rows and the
    exact SQL that produced them (with the SET line that supplies its inputs).
    """
    form = AnalyticsFilterForm(request.GET or None, cruises=finance_queries.cruise_choices())
    cleaned = form.cleaned_data if form.is_bound and form.is_valid() else {}
    inputs = {
        "trip_id": cleaned.get("trip"),
        "date_from": cleaned.get("date_from"),
        "date_to": cleaned.get("date_to"),
    }

    reports = []
    for spec in FINANCIAL_REPORTS:
        variables = {v: inputs[v] for v in spec["variables"]}
        rows = analytics.run(spec["name"], variables)
        reports.append(
            {
                **spec,
                "table": analytics.table(rows),
                "count": len(rows),
                "rows": rows,
                "set_line": "SET " + ", ".join(f"@{v} = {_sql_literal(x)}" for v, x in variables.items()) + ";",
                "sql": analytics.sql(spec["name"]) + ";",
            }
        )
    q6_rows = reports[1]["rows"]

    monthly = analytics.run("FIN_MONTHLY_CASH", {"date_from": inputs["date_from"], "date_to": inputs["date_to"]})
    statuses = analytics.run("FIN_PAYMENT_STATUS", {"trip_id": inputs["trip_id"]})
    return render(
        request,
        "finance/analytics.html",
        {
            "form": form,
            "reports": reports,
            "charts": {
                "monthly": analytics.bars(monthly, "Month", "Cash_Collected"),
                "monthly_total": sum((r["Cash_Collected"] for r in monthly), Decimal("0.00")),
                "status": analytics.bars(statuses, "Payment_Status", "Reservations"),
                "top": analytics.bars(q6_rows, "Cruise", "Cash_Collected"),
            },
            "filtered": any(v is not None for v in inputs.values()),
        },
    )
