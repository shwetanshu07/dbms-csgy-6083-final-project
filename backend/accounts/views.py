"""Account pages (roadmap AUTH-03; docs/03 F2, docs/05 T4).

Server-rendered forms with POST/redirect/GET. Every state change goes through
``accounts.services`` (shared with the JSON API). GET never changes data: the emailed
verification link shows a confirm button rather than verifying on page load.
"""

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST
from rest_framework.throttling import ScopedRateThrottle

from core.errors import Conflict, ValidationFailed
from core.navigation import PUBLIC_HOME, url_or_none

from . import services
from .forms import (
    EmailForm,
    LoginForm,
    PasswordChangeForm,
    ProfileForm,
    RegisterForm,
    SetPasswordForm,
)
from .guards import guest_only, home_url_for, is_customer

TOO_MANY_ATTEMPTS = "Too many attempts. Please wait a few minutes and try again."


class _ThrottleScope:
    def __init__(self, scope: str):
        self.throttle_scope = scope


def _throttled(request, scope: str) -> bool:
    """Same rate limiter as the JSON API, with its own scopes (settings: page_*)."""
    return not ScopedRateThrottle().allow_request(request, _ThrottleScope(scope))


def _after_login_url(request, user) -> str:
    """Customers return to a safe ?next= page; staff always land on their own dashboard."""
    target = request.POST.get("next") or request.GET.get("next")
    if (
        target
        and is_customer(user)
        and url_has_allowed_host_and_scheme(
            target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
        )
    ):
        return target
    return home_url_for(user)


# --------------------------------------------------------------------------- sign in / out


@guest_only
@require_http_methods(["GET", "POST"])
def login_view(request):
    form = LoginForm(request.POST or None)
    if request.method == "POST":
        if _throttled(request, "page_login"):
            form.add_error(None, TOO_MANY_ATTEMPTS)
        elif form.is_valid():
            user = authenticate(
                request,
                username=form.cleaned_data["login"],
                password=form.cleaned_data["password"],
            )
            if user is None:  # unknown account, wrong password and disabled look identical
                form.add_error(None, services.INVALID_CREDENTIALS)
            else:
                login(request, user)  # rotates the session key and CSRF token
                return redirect(_after_login_url(request, user))
    return render(
        request,
        "accounts/login.html",
        {"form": form, "next": request.POST.get("next") or request.GET.get("next", "")},
    )


@require_POST
def logout_view(request):
    logout(request)
    messages.success(request, "You're signed out.")
    return redirect(url_or_none(PUBLIC_HOME) or "/")


@guest_only
@require_http_methods(["GET", "POST"])
def register_view(request):
    form = RegisterForm(request.POST or None)
    if request.method == "POST":
        if _throttled(request, "page_register"):
            form.add_error(None, TOO_MANY_ATTEMPTS)
        elif form.is_valid():
            data = form.cleaned_data
            try:
                user = services.register_customer(
                    username=data["username"],
                    email=data["email"],
                    first_name=data["first_name"],
                    last_name=data["last_name"],
                    password=data["password"],
                )
            except Conflict as exc:
                form.add_error(None, exc.message)
            else:
                login(request, user)
                messages.success(
                    request,
                    f"Welcome aboard, {user.first_name}. We sent a link to {user.email}: "
                    "confirm your email before booking.",
                )
                return redirect(_after_login_url(request, user))
    return render(
        request,
        "accounts/register.html",
        {"form": form, "next": request.POST.get("next") or request.GET.get("next", "")},
    )


# --------------------------------------------------------------------------- password reset


@require_http_methods(["GET", "POST"])
def password_reset_view(request):
    form = EmailForm(request.POST or None)
    if request.method == "POST":
        if _throttled(request, "page_password_reset"):
            form.add_error(None, TOO_MANY_ATTEMPTS)
        elif form.is_valid():
            services.request_password_reset(form.cleaned_data["email"])
            # Same answer whether or not the account exists.
            messages.info(request, services.RESET_REQUESTED)
            return redirect("accounts:password-reset")
    return render(request, "accounts/password_reset.html", {"form": form})


@require_http_methods(["GET", "POST"])
def password_reset_confirm_view(request, uidb64: str, token: str):
    try:
        user = services.user_for_reset_link(uidb64, token)
    except ValidationFailed:
        return render(request, "accounts/link_invalid.html", {"kind": "reset"}, status=400)

    form = SetPasswordForm(user, request.POST or None)
    if request.method == "POST":
        if _throttled(request, "page_token"):
            form.add_error(None, TOO_MANY_ATTEMPTS)
        elif form.is_valid():
            try:
                services.reset_password(user, token, form.cleaned_data["new_password"])
            except ValidationFailed:
                return render(
                    request, "accounts/link_invalid.html", {"kind": "reset"}, status=400
                )
            if request.user.is_authenticated:
                logout(request)
            messages.success(request, "Your password has been reset. Please sign in.")
            return redirect("accounts:login")
    return render(request, "accounts/password_reset_confirm.html", {"form": form})


# --------------------------------------------------------------------------- email verification


@require_http_methods(["GET", "POST"])
def verify_email_view(request, uidb64: str, token: str):
    """GET shows a confirm button; only the POST verifies (GET never changes data)."""
    if request.method == "POST":
        if _throttled(request, "page_token"):
            messages.error(request, TOO_MANY_ATTEMPTS)
            return redirect(request.path)
        try:
            services.verify_email(uidb64, token)
        except ValidationFailed:
            return render(request, "accounts/link_invalid.html", {"kind": "verify"}, status=400)
        messages.success(request, "Your email is confirmed. You can book cruises now.")
        if request.user.is_authenticated:
            request.user.refresh_from_db(fields=["email_verified"])
            return redirect(home_url_for(request.user))
        return redirect("accounts:login")
    return render(request, "accounts/verify_email.html")


@login_required
@require_POST
def resend_verification_view(request):
    if _throttled(request, "page_verify_resend"):
        messages.error(request, TOO_MANY_ATTEMPTS)
    elif services.resend_verification(request.user):
        messages.info(request, f"We sent a new confirmation link to {request.user.email}.")
    else:
        messages.info(request, "Your email is already confirmed.")
    return redirect("accounts:settings")


# --------------------------------------------------------------------------- account settings


@login_required
@require_http_methods(["GET", "POST"])
def settings_view(request):
    """Name, email and password for any signed-in user (customers and staff).

    Account type, role and active status are never editable here (docs/03 F3).
    """
    user = request.user
    action = request.POST.get("action") if request.method == "POST" else None
    profile_form = ProfileForm(user, request.POST if action == "profile" else None, prefix="profile")
    password_form = PasswordChangeForm(
        user, request.POST if action == "password" else None, prefix="password"
    )

    if action == "profile" and profile_form.is_valid():
        data = profile_form.cleaned_data
        try:
            email_changed = services.update_profile(
                user, first_name=data["first_name"], last_name=data["last_name"], email=data["email"]
            )
        except Conflict as exc:
            profile_form.add_error("email", exc.message)
        else:
            if email_changed:
                messages.success(
                    request, f"Details saved. We sent a confirmation link to {data['email']}."
                )
            else:
                messages.success(request, "Details saved.")
            return redirect("accounts:settings")

    if action == "password" and _throttled(request, "page_password_change"):
        password_form.add_error(None, TOO_MANY_ATTEMPTS)
    elif action == "password" and password_form.is_valid():
        services.change_password(user, password_form.cleaned_data["new_password1"])
        update_session_auth_hash(request, user)  # stay signed in on this device only
        messages.success(request, "Password changed.")
        return redirect("accounts:settings")

    layout = "layouts/staff.html" if user.is_employee else "layouts/customer.html"
    return render(
        request,
        "accounts/settings.html",
        {"layout": layout, "profile_form": profile_form, "password_form": password_form},
    )
