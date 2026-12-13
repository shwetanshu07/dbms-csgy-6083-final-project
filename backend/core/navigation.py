"""Sidebar navigation for every portal: the single place menus are defined (AUTH-04).

docs/03 F1 and F3/F5/F6/F7 decide what each role sees. The base template renders whatever
``sections_for(user)`` returns, so pages never hard-code their own sidebar.

To add your page to a menu: give its URL pattern the name listed here (or change the name
here to match yours). An entry whose URL name does not resolve yet is skipped, so menus
grow as pages land and never link to a 404.

Rules that must not change (docs/03 F1, AGENTS.md):
- Employees never get the Explore section, public pages, the booking wizard or customer
  pages, including administrators.
- Customers get "My account" first and the public Explore links after it.
- Guests get Explore plus Sign in / Register.
"""

from dataclasses import dataclass, field

from django.urls import NoReverseMatch, reverse

from accounts.roles import ADMINISTRATOR, FINANCE_EMPLOYEE, OPERATIONS_MANAGER


@dataclass(frozen=True)
class NavItem:
    url_name: str
    label: str
    # Other view names that should highlight this item (e.g. detail pages under a list).
    also_active: tuple[str, ...] = field(default=())


@dataclass(frozen=True)
class NavSection:
    label: str
    items: tuple[NavItem, ...]


# --------------------------------------------------------------------- public (PUB-01..03)
EXPLORE = NavSection(
    "Explore",
    (
        NavItem("cruises:home", "Home"),
        NavItem("cruises:search", "Explore cruises", ("cruises:detail",)),
        NavItem("cruises:ports", "Ports"),
        NavItem("cruises:staterooms", "Staterooms"),
        NavItem("cruises:dining", "Dining"),
        NavItem("cruises:activities", "Activities"),
        NavItem("cruises:packages", "Packages"),
        NavItem("cruises:decks", "Deck directory"),
    ),
)

GUEST_ACCOUNT = NavSection(
    "Account",
    (
        # Password reset is reached only from "Forgot your password?" on the sign-in page,
        # so it has no menu entry; Sign in stays highlighted while the guest is on it.
        NavItem(
            "accounts:login",
            "Sign in",
            ("accounts:password-reset", "accounts:password-reset-confirm"),
        ),
        NavItem("accounts:register", "Register"),
    ),
)

# --------------------------------------------------------------------- customer (docs/03 F3)
CUSTOMER_ACCOUNT = NavSection(
    "My account",
    (
        NavItem("bookings:dashboard", "Dashboard"),
        NavItem(
            "bookings:travelers",
            "My travelers",
            ("bookings:traveler-add", "bookings:traveler-edit", "bookings:traveler-delete"),
        ),
        NavItem(
            "bookings:reservations",
            "My reservations",
            (
                "bookings:reservation-detail",
                "bookings:reservation-cancel",
                "bookings:reservation-packages",
                "bookings:reservation-edit",
                "bookings:edit-travelers",
                "bookings:edit-rooms",
                "bookings:edit-packages",
                "bookings:edit-review",
                "bookings:wizard",
                "bookings:wizard-travelers",
                "bookings:wizard-rooms",
                "bookings:wizard-packages",
                "bookings:wizard-review",
                "bookings:wizard-done",
                "payments:pay",
            ),
        ),
        NavItem("payments:history", "Payment history", ("payments:receipt",)),
        NavItem("accounts:settings", "Account settings"),
    ),
)

# --------------------------------------------------------------------- staff (docs/03 F5-F7)
STAFF_ACCOUNT = NavSection("Account", (NavItem("accounts:settings", "Account settings"),))

# Sub-pages that keep their list's menu item highlighted (OPS-01 to OPS-05).
TRIP_PAGES = (
    "operations:trip-detail",
    "operations:trip-add",
    "operations:trip-rename",
    "operations:stop-add",
    "operations:stop-edit",
    "operations:trip-fares",
    "operations:load-standard",
)
PORT_PAGES = ("operations:port-add", "operations:port-edit")
CATALOG_PAGES = ("operations:restaurant-edit", "operations:activity-edit")
RESERVATION_PAGES = ("operations:reservation-detail",)

OPERATIONS_PORTAL = NavSection(
    "Employee portal",
    (
        NavItem("operations:dashboard", "Dashboard"),
        NavItem("operations:trips", "Trip management", TRIP_PAGES),
        NavItem("operations:ports", "Port management", PORT_PAGES),
        NavItem("operations:inventory", "Room inventory"),
        NavItem("operations:catalogs", "Onboard catalogs", CATALOG_PAGES),
        NavItem("operations:reservations", "Reservations", RESERVATION_PAGES),
        NavItem("operations:manifest", "Passenger manifest"),
        NavItem("operations:analytics", "Operational analytics"),
    ),
)

# Finance sub-pages (FIN-01, FIN-02).
FINANCE_RESERVATION_PAGES = ("finance:reservation-detail", "finance:record-payment")
FINANCE_PAGES = (
    "finance:dashboard",
    "finance:payments",
    "finance:reservations",
    *FINANCE_RESERVATION_PAGES,
    "finance:balances",
    "finance:analytics",
)

FINANCE_PORTAL = NavSection(
    "Employee portal",
    (
        NavItem("finance:dashboard", "Dashboard"),
        NavItem("finance:reservations", "Reservations", FINANCE_RESERVATION_PAGES),
        NavItem("finance:payments", "Payments"),
        NavItem("finance:balances", "Outstanding balances"),
        NavItem("finance:analytics", "Financial analytics"),
    ),
)

ADMIN_PORTAL = NavSection(
    "Employee portal",
    (
        NavItem("administration:dashboard", "Dashboard"),
        NavItem("administration:users", "User management", ("administration:user-add", "administration:user-detail")),
        NavItem("administration:standard-prices", "Standard pricing"),
        NavItem("operations:trips", "Trip management", TRIP_PAGES),
        NavItem("operations:ports", "Ports", PORT_PAGES),
        # docs/03 F7 "Ship/Facilities" is the operations catalog page (OPS-01), as Ports is.
        NavItem("operations:catalogs", "Ship / facilities", CATALOG_PAGES),
        NavItem("operations:reservations", "Reservations", RESERVATION_PAGES),
        NavItem("operations:manifest", "Passenger manifest"),
        NavItem("finance:dashboard", "Finance", FINANCE_PAGES),
        NavItem("administration:analytics", "Business analytics"),
        NavItem("administration:audit", "Audit logs", ("administration:audit-detail",)),
    ),
)

STAFF_SECTIONS = {
    ADMINISTRATOR: (ADMIN_PORTAL, STAFF_ACCOUNT),
    OPERATIONS_MANAGER: (OPERATIONS_PORTAL, STAFF_ACCOUNT),
    FINANCE_EMPLOYEE: (FINANCE_PORTAL, STAFF_ACCOUNT),
}

# Where each kind of user lands after login or when they click the logo.
CUSTOMER_HOME = "bookings:dashboard"
STAFF_HOME = {
    ADMINISTRATOR: "administration:dashboard",
    OPERATIONS_MANAGER: "operations:dashboard",
    FINANCE_EMPLOYEE: "finance:dashboard",
}
PUBLIC_HOME = "cruises:home"


def url_or_none(url_name: str) -> str | None:
    try:
        return reverse(url_name)
    except NoReverseMatch:
        return None


def raw_sections_for(user) -> tuple[NavSection, ...]:
    """The menu definition for this user, before URL resolution (used by tests)."""
    from accounts.guards import employee_group

    if not user.is_authenticated:
        return (EXPLORE, GUEST_ACCOUNT)
    if user.is_employee:
        return STAFF_SECTIONS.get(employee_group(user), (STAFF_ACCOUNT,))
    return (CUSTOMER_ACCOUNT, EXPLORE)


def sections_for(user, current_view: str | None = None) -> list[dict]:
    """Resolved menu for templates: only entries whose page exists, with the active one marked."""
    resolved = []
    for section in raw_sections_for(user):
        items = []
        for item in section.items:
            url = url_or_none(item.url_name)
            if url is None:
                continue
            active = current_view is not None and (
                current_view == item.url_name or current_view in item.also_active
            )
            items.append({"url": url, "label": item.label, "active": active})
        if items:
            resolved.append({"label": section.label, "items": items})
    return resolved
