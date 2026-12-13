"""Administrator workspace pages (ADM-01, ADM-03; docs/03 F7), mounted under /staff/admin/.

Administrators only. The dashboard needs the Administrator group; user management needs
``manage_users`` and the audit log ``view_audit_log`` (both Administrator-only in
accounts/roles.py). Reads come from administration/queries.py and the operations and
finance query modules; account changes go through accounts.services.
"""

from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.views.decorators.http import require_POST

from accounts import services as account_services
from accounts.guards import staff_permission_required, staff_required
from accounts.roles import ADMINISTRATOR
from core.errors import BusinessRuleViolation, Conflict, NotFound, ValidationFailed
from core.navigation import url_or_none
from cruises import staff_queries
from payments import finance_queries

from . import queries
from .forms import RoleForm, StaffForm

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
            messages.success(request, f"{user['USERNAME']} is now {role}. Their menu changes on their next page.")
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
