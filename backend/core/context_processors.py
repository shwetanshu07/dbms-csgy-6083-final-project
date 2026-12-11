"""Template context shared by every page (AUTH-04)."""

from accounts.guards import employee_group, home_url_for
from core.navigation import sections_for, url_or_none


def portal(request):
    """Sidebar, logo link and the signed-in user's portal for base.html.

    ``portal`` is "public" (guest), "customer" or "staff". Templates use it only for
    presentation; access control lives in accounts.guards.
    """
    user = request.user
    match = getattr(request, "resolver_match", None)
    if not user.is_authenticated:
        kind = "public"
    elif getattr(user, "is_employee", False):
        kind = "staff"
    else:
        kind = "customer"
    return {
        "portal": kind,
        "staff_group": employee_group(user),
        "home_url": home_url_for(user),
        "nav_sections": sections_for(user, match.view_name if match else None),
        "logout_url": url_or_none("accounts:logout"),
    }
