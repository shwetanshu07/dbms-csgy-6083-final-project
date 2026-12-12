"""Administrator workspace pages (ADM-01, ADM-03; docs/03 F7), mounted under /staff/admin/.

Administrators only. The dashboard needs the Administrator group; user management needs
``manage_users`` and the audit log ``view_audit_log`` (both Administrator-only in
accounts/roles.py). Reads come from administration/queries.py and the operations and
finance query modules; account changes go through accounts.services.
"""

from django.core.paginator import Paginator
from django.shortcuts import render
from django.urls import NoReverseMatch, reverse

from accounts.guards import staff_permission_required, staff_required
from accounts.roles import ADMINISTRATOR
from core.navigation import url_or_none
from cruises import staff_queries
from payments import finance_queries

from . import queries

QUICK_LINKS = (
    ("administration:users", "User management", "Add staff, change roles, activate or deactivate accounts."),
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
