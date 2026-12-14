"""Administrator workspace pages (ADM-01 to ADM-03; docs/03 F7), mounted under /staff/admin/.

Administrators only. The dashboard needs the Administrator group; user management needs
``manage_users``, standard pricing ``manage_standard_prices``, the audit log
``view_audit_log`` (all Administrator-only in accounts/roles.py) and business analytics the
Administrator group plus ``view_operational_reports``. Reads come from
administration/queries.py and the operations and finance query modules; account changes go
through accounts.services, standard rates through administration.pricing.
"""

import json

from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.views.decorators.http import require_GET, require_POST

from accounts import services as account_services
from accounts.guards import staff_permission_required, staff_required
from accounts.roles import ADMINISTRATOR
from core.errors import BusinessRuleViolation, Conflict, NotFound, ValidationFailed
from core.navigation import url_or_none
from cruises import staff_queries
from payments import analytics as analytics_reports
from payments import finance_queries

from . import audit_display, pricing, queries
from .forms import AuditFilterForm, BusinessAnalyticsForm, RoleForm, StaffForm, StandardPriceForm

QUICK_LINKS = (
    ("administration:users", "User management", "Add staff, change roles, activate or deactivate accounts."),
    ("administration:standard-prices", "Standard pricing", "Default nightly rates that new cruises start from."),
    ("operations:trips", "Trip management", "Draft, publish, close and complete cruises."),
    ("operations:reservations", "Reservations", "Who is booked, rooms, packages and clearance."),
    ("finance:dashboard", "Finance", "Payments, balances, ledger and financial analytics."),
    ("administration:audit", "Audit logs", "Every significant change, who made it and when."),
)


def _url(name: str, *args) -> str | None:
    """Link to a page that a later phase adds, or None until it exists."""
    try:
        return reverse(name, args=args)
    except NoReverseMatch:
        return None


@staff_required(ADMINISTRATOR)
def dashboard(request):
    sailings = staff_queries.upcoming_sailings()
    offered = sum(s["OFFERED_ROOMS"] for s in sailings)
    occupied = sum(s["OCCUPIED_ROOMS"] for s in sailings)
    links = [
        {"url": url, "label": label, "text": text}
        for name, label, text in QUICK_LINKS
        if (url := url_or_none(name))
    ]
    return render(
        request,
        "administration/dashboard.html",
        {
            "accounts": queries.account_counts(),
            "trips": staff_queries.trip_status_counts(),
            "sailings": len(sailings),
            "reservations": sum(s["RESERVATIONS"] for s in sailings),
            "travelers": sum(s["TRAVELERS"] for s in sailings),
            "occupancy": round(100 * occupied / offered) if offered else None,
            "finance": finance_queries.dashboard_figures(),
            "recent": queries.recent_audit(),
            "audit_url": url_or_none("administration:audit"),
            "links": links,
        },
    )


@staff_permission_required("manage_users")
def user_list(request):
    search = request.GET.get("q", "").strip()[:100]
    account_type = request.GET.get("type", "")
    if account_type not in dict(queries.ACCOUNT_TYPE_CHOICES):
        account_type = ""
    role = request.GET.get("role", "")
    if role not in dict(queries.ROLE_CHOICES):
        role = ""
    status = request.GET.get("status", "")
    if status not in dict(queries.STATUS_CHOICES):
        status = ""
    rows = queries.list_users(search=search, account_type=account_type, role=role, status=status)
    for row in rows:
        row["DETAIL_URL"] = _url("administration:user-detail", row["USER_ID"])
    page = Paginator(rows, queries.USER_PAGE_SIZE).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    return render(
        request,
        "administration/users.html",
        {
            "page": page,
            "total": len(rows),
            "search": search,
            "account_type": account_type,
            "role": role,
            "status": status,
            "types": queries.ACCOUNT_TYPE_CHOICES,
            "roles": queries.ROLE_CHOICES,
            "statuses": queries.STATUS_CHOICES,
            "add_url": _url("administration:user-add"),
            "query": query.urlencode(),
            "filtered": bool(search or account_type or role or status),
        },
    )


# --------------------------------------------------------------------------- user changes

# Refusals from accounts.services, shown as a message on the user page.
_REFUSED = (BusinessRuleViolation, ValidationFailed, Conflict, NotFound)


@staff_permission_required("manage_users")
def user_add(request):
    """Provision a staff account; the employee gets an emailed setup link (no password here)."""
    form = StaffForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            user = account_services.provision_staff(
                request.user.id,
                username=data["username"], email=data["email"],
                first_name=data["first_name"], last_name=data["last_name"], role=data["role"],
            )
        except _REFUSED as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(
                request,
                f"Staff account {user.username} created as {data['role']}. "
                f"A setup link was emailed to {user.email}.",
            )
            return redirect("administration:user-detail", user.id)
    return render(request, "administration/user_add.html", {"form": form})


def _user_or_404(user_id: int) -> dict:
    user = queries.get_user(user_id)
    if user is None:
        raise Http404
    return user


@staff_permission_required("manage_users")
def user_detail(request, user_id: int):
    user = _user_or_404(user_id)
    return render(
        request,
        "administration/user_detail.html",
        {
            "u": user,
            "is_self": user["USER_ID"] == request.user.id,
            "role_form": RoleForm(initial={"role": user["ROLE"]}),
            "activity": queries.account_activity(user_id),
            "actions": queries.actions_by(user_id),
        },
    )


@require_POST
@staff_permission_required("manage_users")
def user_status(request, user_id: int):
    """Activate (active=1) or deactivate (active=0) an account."""
    user = _user_or_404(user_id)
    active = request.POST.get("active") == "1"
    try:
        changed = account_services.set_active(request.user.id, user_id, active)
    except _REFUSED as exc:
        messages.error(request, exc.message)
    else:
        if changed:
            messages.success(
                request,
                f"{user['USERNAME']} is now {'active' if active else 'inactive'}."
                + ("" if active else " They are signed out and can't sign in."),
            )
    return redirect("administration:user-detail", user_id)


@require_POST
@staff_permission_required("manage_users")
def user_role(request, user_id: int):
    user = _user_or_404(user_id)
    form = RoleForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Choose one of the three staff roles.")
        return redirect("administration:user-detail", user_id)
    role = form.cleaned_data["role"]
    try:
        changed = account_services.change_role(request.user.id, user_id, role)
    except _REFUSED as exc:
        messages.error(request, exc.message)
    else:
        if changed:
            messages.success(request, f"{user['USERNAME']}'s role changed to {role}.")
    return redirect("administration:user-detail", user_id)


@require_POST
@staff_permission_required("manage_users")
def user_resend(request, user_id: int):
    user = _user_or_404(user_id)
    try:
        account_services.resend_setup_link(request.user.id, user_id)
    except _REFUSED as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, f"A new setup link was emailed to {user['EMAIL']}.")
    return redirect("administration:user-detail", user_id)


# --------------------------------------------------------------------------- audit log (ADM-03)


def _entity_url(row: dict) -> str | None:
    """The page for the record an audit row describes, where one exists."""
    parts, kind = row["KEY_PARTS"], row["ENTITY_TYPE"]
    try:
        if kind == "USER" and "user" in parts:
            return _url("administration:user-detail", int(parts["user"]))
        if kind == "TRIP_GROUP" and {"trip", "group"} <= parts.keys():
            return _url("finance:reservation-detail", int(parts["trip"]), int(parts["group"]))
        if kind == "TRIP" and "trip" in parts:
            return _url("operations:trip-detail", int(parts["trip"]))
        if kind == "PORT" and "port" in parts:
            return _url("operations:port-edit", int(parts["port"]))
    except ValueError:
        return None
    return None


# --------------------------------------------------------------------------- standard pricing (ADM-02)


@staff_permission_required("manage_standard_prices")
def standard_prices(request):
    """View and edit the standard rate matrix; the whole matrix saves at once."""
    types, sides = staff_queries.fare_room_types(), staff_queries.ship_sides()
    current = pricing.current_prices()
    form = StandardPriceForm(
        request.POST or None,
        types=types,
        sides=sides,
        fares=current,
        initial={"version": pricing.matrix_version(current)},
    )
    if request.method == "POST" and form.is_valid():
        try:
            changed = pricing.save_standard_prices(
                request.user.id, form.matrix(), form.cleaned_data["version"] or None
            )
        except Conflict as exc:  # someone else saved first: show their rates, not ours
            messages.error(request, exc.message)
            return redirect("administration:standard-prices")
        except _REFUSED as exc:
            form.add_error(None, exc.message)
        else:
            if changed:
                messages.success(request, "Standard rates saved.")
            else:
                messages.info(request, "Nothing changed.")
            return redirect("administration:standard-prices")
    _, updated = staff_queries.standard_fares()
    return render(
        request,
        "administration/standard_prices.html",
        {
            "form": form,
            "sides": sides,
            "updated": updated,
            # Filter by record, not action: the action list only offers actions already logged.
            "history_url": f"{reverse('administration:audit')}?entity_key=matrix%3Dstandard",
        },
    )


@require_GET
@staff_permission_required("view_audit_log")
def audit_list(request):
    """The append-only audit log: newest first, filtered, 25 per page. Read-only."""
    form = AuditFilterForm(
        request.GET or None,
        actions=queries.audit_choices("ACTION_TYPE"),
        entity_types=queries.audit_choices("ENTITY_TYPE"),
    )
    filters = form.filters() if form.is_bound and form.is_valid() else {}
    page = Paginator(queries.AuditRows(**filters), queries.AUDIT_PAGE_SIZE).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    return render(
        request,
        "administration/audit.html",
        {
            "form": form,
            "page": page,
            "filtered": any(v not in (None, "") for v in filters.values()),
            "query": query.urlencode(),
        },
    )


@require_GET
@staff_permission_required("view_audit_log")
def audit_detail(request, audit_id: int):
    """One audit entry with its old and new values (escaped by the template)."""
    row = queries.get_audit(audit_id)
    if row is None:
        raise Http404
    return render(
        request,
        "administration/audit_detail.html",
        {
            "a": row,
            "rows": (rows := audit_display.change_rows(row["OLD"], row["NEW"])),
            "unchanged_rows": any(not r["changed"] for r in rows),
            "summary": audit_display.change_summary(rows) if row["OLD"] and row["NEW"] else None,
            "has_before": bool(row["OLD"]),
            "has_after": bool(row["NEW"]),
            "old_json": None if row["OLD"] is None else json.dumps(row["OLD"], indent=2, sort_keys=True),
            "new_json": None if row["NEW"] is None else json.dumps(row["NEW"], indent=2, sort_keys=True),
            "entity_url": _entity_url(row),
            "actor_url": _url("administration:user-detail", row["ACTOR_USER_ID"]) if row["ACTOR_USER_ID"] else None,
        },
    )


# --------------------------------------------------------------------------- business analytics (ANA-02)

ANALYTICS_LIST_LIMIT = 10  # rows per guests table; the total is shown under it
PACKAGE_BASIS = {"PER_NIGHT": "per night", "PER_TRIP": "per cruise"}


@staff_required(ADMINISTRATOR)
@staff_permission_required("view_operational_reports")
def analytics(request):
    """Operational business analytics (docs/03 F7, F8), run live on MySQL from
    database/05_analytics_queries.sql. Money reports are on finance:analytics.

    Three sections: upcoming sailings (rooms booked per cruise, package sales), one cruise
    (bed use by room type and rooms still available; cruise filter, guests filter on the
    rooms card) and guests (repeat guests, package cross-sell). Each filter keeps the other.
    """
    sailings = staff_queries.sailing_choices()
    form = BusinessAnalyticsForm(request.GET or None, sailings=sailings)
    cleaned = {}
    if form.is_bound:
        form.is_valid()  # cleaned_data keeps the valid field, so a bad one doesn't drop the other
        cleaned = form.cleaned_data
    trip_id, guests = cleaned.get("trip"), cleaned.get("guests")
    sailing = next((s for s in sailings if s["TRIP_ID"] == trip_id), sailings[0] if sailings else None)

    upcoming = staff_queries.upcoming_sailings()
    packages = analytics_reports.run("OPS_PACKAGE_SALES")

    beds_by_type, beds_total, beds_used = [], 0, 0
    rooms_left, on_sale = [], False
    if sailing:
        rows = analytics_reports.run("Q3_BED_UTILIZATION", {"trip_id": sailing["TRIP_ID"]})
        for room_type in staff_queries.fare_room_types():
            mine = [r for r in rows if r["Room_Type"] == room_type["TYPE_NAME"]]
            if mine:
                beds = sum(r["Beds"] for r in mine)
                used = sum(r["Used_Beds"] for r in mine)
                beds_by_type.append({"label": room_type["TYPE_NAME"], "beds": beds, "used": used})
        beds_total = sum(t["beds"] for t in beds_by_type)
        beds_used = sum(t["used"] for t in beds_by_type)

        on_sale = sailing["TRIP_STATUS"] == "OPEN" and bool(sailing["UPCOMING"])
        if on_sale:
            by_type: dict[str, dict] = {}  # Q1 is sorted by fare, so the first row per type is the cheapest
            for r in analytics_reports.run("Q1_AVAILABLE_ROOMS", {"trip_id": sailing["TRIP_ID"], "min_beds": guests or 1}):
                entry = by_type.setdefault(
                    r["Room_Type"],
                    {"type": r["Room_Type"], "beds": r["Beds"], "rooms": 0, "trip": r["Trip_Per_Guest"]},
                )
                entry["rooms"] += 1
            rooms_left = list(by_type.values())

    repeat = analytics_reports.run("Q2_REPEAT_GUESTS")
    cross_sell = analytics_reports.run("Q4_PACKAGE_CROSS_SELL")

    return render(
        request,
        "administration/analytics.html",
        {
            "form": form,
            "sailings": sailings,
            "sailing": sailing,
            "trip_id": trip_id,
            "guests": guests,
            "beds_total": beds_total,
            "beds_used": beds_used,
            "beds_pct": round(100 * beds_used / beds_total) if beds_total else None,
            "on_sale": on_sale,
            "rooms_left": rooms_left,
            "rooms_left_count": sum(r["rooms"] for r in rooms_left),
            "repeat": repeat[:ANALYTICS_LIST_LIMIT],
            "repeat_count": len(repeat),
            "cross_sell": cross_sell[:ANALYTICS_LIST_LIMIT],
            "cross_sell_count": len(cross_sell),
            "packages_sold": sum(p["Sold"] for p in packages),
            "upcoming_count": len(upcoming),
            "finance_url": url_or_none("finance:analytics"),
            # Drawn by static/js/business_analytics.js (Chart.js) from the json_script copy.
            "charts": {
                "occupancy": {
                    "labels": [
                        f"{s['TRIP_NAME']} · {s['SAIL_DT'].day} {s['SAIL_DT']:%b}" if s["SAIL_DT"] else s["TRIP_NAME"]
                        for s in upcoming
                    ],
                    "booked": [s["OCCUPIED_ROOMS"] for s in upcoming],
                    "free": [max(s["OFFERED_ROOMS"] - s["OCCUPIED_ROOMS"], 0) for s in upcoming],
                },
                "packages": {
                    "labels": [p["Package"] for p in packages],
                    "sold": [p["Sold"] for p in packages],
                    "basis": [PACKAGE_BASIS.get(p["Charge_Basis"], "") for p in packages],
                },
                "beds": {
                    "labels": [t["label"] for t in beds_by_type],
                    "used": [t["used"] for t in beds_by_type],
                    "empty": [max(t["beds"] - t["used"], 0) for t in beds_by_type],
                },
            },
        },
    )
