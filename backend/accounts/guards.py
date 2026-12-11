"""Route guards for pages and JSON endpoints (roadmap AUTH-04; docs/03 F1, docs/05 T4).

Every view states who may use it with exactly one of these. Hiding a link is never the
access control: the guard runs on GET and POST alike, so typing a URL or posting a form
directly gets the same answer.

Responses (docs/03 F1):
- not signed in            -> redirect to the login page with ?next= (JSON: 401)
- signed in, wrong portal  -> 403
- someone else's object    -> 404, raised by the view's own owner-filtered query
                              (``get_owned_or_404`` pattern in docs/07)

Pages (function views)::

    @customer_required
    def dashboard(request): ...

    @verified_customer_required          # booking and payment steps
    def confirm_booking(request): ...

    @staff_required(OPERATIONS_MANAGER, ADMINISTRATOR)
    def trip_list(request): ...

    @staff_permission_required("publish_trip")
    def publish(request, trip_id): ...

    @public_page                          # guests and customers; staff go to their portal
    def cruise_search(request): ...

Class-based views use the matching mixin (``CustomerRequiredMixin`` etc.). DRF views use
the permission classes at the bottom (``IsCustomer`` etc.).
"""

import functools
from collections.abc import Callable

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from rest_framework.permissions import BasePermission

from .roles import EMPLOYEE_GROUPS

_GROUP_CACHE_ATTR = "_care_employee_group"


# --------------------------------------------------------------------------- role checks


def employee_group(user) -> str | None:
    """The one employee group this user belongs to, or None (customers, guests).

    Never infer a role from ``is_staff`` (docs/05 T4); only group membership counts.
    Cached on the user object for the rest of the request.
    """
    if not getattr(user, "is_authenticated", False) or not user.is_employee:
        return None
    if not hasattr(user, _GROUP_CACHE_ATTR):
        names = list(
            user.groups.filter(name__in=EMPLOYEE_GROUPS).values_list("name", flat=True)
        )
        # Exactly one group per employee (docs/01 B3). Zero or several is a data error:
        # treat it as no staff role rather than guessing.
        setattr(user, _GROUP_CACHE_ATTR, names[0] if len(names) == 1 else None)
    return getattr(user, _GROUP_CACHE_ATTR)


def is_customer(user) -> bool:
    return bool(getattr(user, "is_authenticated", False) and user.is_active and user.is_customer)


def is_staff_member(user, *groups: str) -> bool:
    """Active employee in one of ``groups`` (any employee group when none are given)."""
    group = employee_group(user)
    if group is None or not user.is_active:
        return False
    return group in (groups or EMPLOYEE_GROUPS)


def has_staff_permission(user, codename: str) -> bool:
    """Employee whose group grants ``accounts.<codename>`` (see roles.GROUP_PERMISSIONS)."""
    return is_staff_member(user) and user.has_perm(f"accounts.{codename}")


def home_url_for(user) -> str:
    """Where this user lands after login or when clicking the logo.

    Staff always go to their own dashboard, never a public or customer page (docs/03 F1);
    until that dashboard exists they go to Account settings, never to a public page (which
    would send them straight back). Others fall back to "/" while their page is missing.
    """
    from core.navigation import CUSTOMER_HOME, PUBLIC_HOME, STAFF_HOME, url_or_none

    if getattr(user, "is_employee", False) and getattr(user, "is_authenticated", False):
        name = STAFF_HOME.get(employee_group(user)) if is_staff_member(user) else None
        return (url_or_none(name) if name else None) or url_or_none("accounts:settings") or "/"
    name = CUSTOMER_HOME if is_customer(user) else PUBLIC_HOME
    return url_or_none(name) or "/"


# --------------------------------------------------------------------------- page guards


def _guard(check: Callable, *, deny_message: str):
    """Build a view decorator: login redirect for guests, 403 when ``check`` fails."""

    def decorator(view):
        @functools.wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if not check(request.user):
                raise PermissionDenied(deny_message)
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


customer_required = _guard(is_customer, deny_message="This page is for customer accounts.")


def _verified_customer(user) -> bool:
    return is_customer(user) and user.email_verified


verified_customer_required = _guard(
    _verified_customer,
    deny_message="Please verify your email address before booking or paying.",
)


def staff_required(*groups: str):
    """Allow active employees in ``groups``; with no arguments, any employee group."""
    return _guard(
        lambda user: is_staff_member(user, *groups),
        deny_message="You do not have access to this part of the employee portal.",
    )


def staff_permission_required(codename: str):
    """Allow employees whose group has the ``accounts.<codename>`` permission."""
    return _guard(
        lambda user: has_staff_permission(user, codename),
        deny_message="You do not have permission to do that.",
    )


def public_page(view):
    """Public website pages: guests and customers. Employees are sent to their portal.

    docs/03 F1: the public website and cruise discovery are not part of any employee's
    workspace; staff who want to see them sign out first.
    """

    @functools.wraps(view)
    def wrapper(request, *args, **kwargs):
        if getattr(request.user, "is_employee", False):
            target = home_url_for(request.user)
            if target == request.path:  # never redirect to the page we are on
                raise PermissionDenied("Employees use the employee portal, not the public site.")
            return redirect(target)
        return view(request, *args, **kwargs)

    return wrapper


def guest_only(view):
    """Sign-in and registration pages: signed-in users go to their own home instead."""

    @functools.wraps(view)
    def wrapper(request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect(home_url_for(request.user))
        return view(request, *args, **kwargs)

    return wrapper


# --------------------------------------------------------------------------- class-based


class _GuardMixin:
    guard = None  # set by subclasses

    def dispatch(self, request, *args, **kwargs):
        guarded = type(self).guard(super().dispatch)
        return guarded(request, *args, **kwargs)


class CustomerRequiredMixin(_GuardMixin):
    guard = staticmethod(customer_required)


class VerifiedCustomerRequiredMixin(_GuardMixin):
    guard = staticmethod(verified_customer_required)


class StaffRequiredMixin:
    """Set ``staff_groups`` (tuple of group names) or ``staff_permission`` (codename)."""

    staff_groups: tuple[str, ...] = ()
    staff_permission: str | None = None

    def dispatch(self, request, *args, **kwargs):
        if self.staff_permission:
            guard = staff_permission_required(self.staff_permission)
        else:
            guard = staff_required(*self.staff_groups)
        return guard(super().dispatch)(request, *args, **kwargs)


# --------------------------------------------------------------------------- DRF


class IsCustomer(BasePermission):
    message = "This endpoint is for customer accounts."

    def has_permission(self, request, view):
        return is_customer(request.user)


class IsVerifiedCustomer(BasePermission):
    message = "Please verify your email address before booking or paying."

    def has_permission(self, request, view):
        return _verified_customer(request.user)


class IsStaffMember(BasePermission):
    """Any active employee; set ``staff_groups`` on the view to narrow it."""

    message = "You do not have access to this part of the employee portal."

    def has_permission(self, request, view):
        return is_staff_member(request.user, *getattr(view, "staff_groups", ()))


class HasStaffPermission(BasePermission):
    """Employee whose group grants ``view.staff_permission`` (a codename)."""

    message = "You do not have permission to do that."

    def has_permission(self, request, view):
        codename = getattr(view, "staff_permission", None)
        return bool(codename) and has_staff_permission(request.user, codename)
