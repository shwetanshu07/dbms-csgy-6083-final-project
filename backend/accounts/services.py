"""Account services: the one implementation behind both the HTML pages and the JSON API.

Views (``accounts/views.py``) and API endpoints (``accounts/api.py``) validate input their
own way, then call these functions for every state change, so registration, password
reset, verification and profile changes behave identically on both paths (AGENTS.md:
one shared implementation of each mutation).
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.db import IntegrityError, transaction

from core.audit import entity_key, write_audit
from core.errors import Conflict, ValidationFailed
from core.transactions import run_transaction

from .emails import send_password_reset_email, send_verification_email
from .roles import ACCOUNT_CUSTOMER, GROUP_PERMISSIONS
from .tokens import email_verification_token, password_reset_token, user_from_uid

INVALID_CREDENTIALS = "Invalid username/email or password."
INVALID_LINK = "This link is invalid or has expired."
RESET_REQUESTED = (
    "If an account exists for that email, we have sent a link to reset the password."
)


# --------------------------------------------------------------------------- registration


def register_customer(*, username, email, first_name, last_name, password):
    """Create a CUSTOMER account (never staff), audit it, then email a verification link.

    Input must already be validated (RegisterSerializer or RegisterForm). Raises Conflict
    if an identical registration won the race between validation and insert.
    """
    user_model = get_user_model()

    def create():
        user = user_model.objects.create_user(
            username=username,
            email=email,
            password=password,
            first_name=first_name,
            last_name=last_name,
            account_type=ACCOUNT_CUSTOMER,
            email_verified=False,
        )
        write_audit(
            actor_id=user.id,
            action_type="ACCOUNT_REGISTERED",
            entity_type="USER",
            entity_key=entity_key(user=user.id),
            new={"username": user.username, "account_type": user.account_type},
        )
        return user

    try:
        user = run_transaction(create)
    except IntegrityError as exc:
        raise Conflict("That username or email was just registered.", code="duplicate") from exc
    send_verification_email(user)  # after commit: never email about a rolled-back account
    return user


# --------------------------------------------------------------------------- password reset


def request_password_reset(email: str) -> None:
    """Email a reset link if an active account has this email. Silent either way."""
    user = get_user_model().objects.filter(email__iexact=email).first()
    if user is not None and user.is_active and user.has_usable_password():
        send_password_reset_email(user)


def user_for_reset_link(uidb64: str, token: str):
    """The account a reset link belongs to, or ValidationFailed if the link is bad."""
    user = user_from_uid(uidb64)
    if user is None or not user.is_active or not password_reset_token.check_token(user, token):
        raise ValidationFailed(INVALID_LINK, code="invalid_token")
    return user


def reset_password(user, token: str, new_password: str) -> None:
    """Set the new password (already strength-checked by the caller). The token works once."""

    def reset():
        # Re-read and lock the account, then re-check the token: two concurrent
        # requests with the same token cannot both succeed.
        locked = get_user_model().objects.select_for_update().get(pk=user.pk)
        if not password_reset_token.check_token(locked, token):
            raise ValidationFailed(INVALID_LINK, code="invalid_token")
        locked.set_password(new_password)
        # The link reached this inbox, which also proves the address belongs to them.
        locked.email_verified = True
        locked.save(update_fields=["password", "email_verified"])
        write_audit(
            actor_id=locked.id,
            action_type="PASSWORD_RESET",
            entity_type="USER",
            entity_key=entity_key(user=locked.id),
        )

    run_transaction(reset)


# --------------------------------------------------------------------------- email verification


def verify_email(uidb64: str, token: str) -> None:
    """Mark the account's email verified from an emailed link. Clicking twice is fine."""
    user = user_from_uid(uidb64)
    if user is None or not user.is_active:
        raise ValidationFailed(INVALID_LINK, code="invalid_token")
    if user.email_verified:
        return
    if not email_verification_token.check_token(user, token):
        raise ValidationFailed(INVALID_LINK, code="invalid_token")

    def verify():
        updated = (
            get_user_model()
            .objects.filter(pk=user.pk, email_verified=False)
            .update(email_verified=True)
        )
        if updated:
            write_audit(
                actor_id=user.id,
                action_type="EMAIL_VERIFIED",
                entity_type="USER",
                entity_key=entity_key(user=user.id),
            )

    run_transaction(verify)


def resend_verification(user) -> bool:
    """Send a new verification link. Returns False when the email is already verified."""
    if user.email_verified:
        return False
    send_verification_email(user)
    return True


# --------------------------------------------------------------------------- account settings


def update_profile(user, *, first_name: str, last_name: str, email: str) -> bool:
    """Change name and email (already validated). A new email must be verified again.

    Returns True when the email changed and a verification link was sent. Account type,
    role and active status are never changed here (docs/03 F3).
    """
    user_model = get_user_model()
    old = {"first_name": user.first_name, "last_name": user.last_name, "email": user.email}
    new = {"first_name": first_name, "last_name": last_name, "email": email}
    if old == new:
        return False
    email_changed = old["email"] != email

    def save():
        locked = user_model.objects.select_for_update().get(pk=user.pk)
        locked.first_name, locked.last_name, locked.email = first_name, last_name, email
        fields = ["first_name", "last_name", "email"]
        if email_changed:
            locked.email_verified = False
            fields.append("email_verified")
        locked.save(update_fields=fields)
        write_audit(
            actor_id=locked.id,
            action_type="PROFILE_UPDATED",
            entity_type="USER",
            entity_key=entity_key(user=locked.id),
            old=old,
            new=new,
        )
        return locked

    try:
        saved = run_transaction(save)
    except IntegrityError as exc:
        raise Conflict("An account with this email already exists.", code="duplicate") from exc
    user.first_name, user.last_name, user.email = first_name, last_name, email
    user.email_verified = saved.email_verified
    if email_changed:
        send_verification_email(saved)
    return email_changed


def change_password(user, new_password: str) -> None:
    """Set a new password for a signed-in user (old password and strength already checked)."""

    def save():
        locked = get_user_model().objects.select_for_update().get(pk=user.pk)
        locked.set_password(new_password)
        locked.save(update_fields=["password"])
        write_audit(
            actor_id=locked.id,
            action_type="PASSWORD_CHANGED",
            entity_type="USER",
            entity_key=entity_key(user=locked.id),
        )
        return locked

    saved = run_transaction(save)
    user.password = saved.password


# --------------------------------------------------------------------------- employee groups


@transaction.atomic
def ensure_employee_groups() -> dict[str, Group]:
    """Create the three employee groups and set exactly their permissions.

    Safe to run repeatedly: it converges each group to the matrix in ``roles.py``.
    Requires migrations to have run, because the permissions are created by them.
    """
    from .models import User

    content_type = ContentType.objects.get_for_model(User)
    groups = {}
    for group_name, codenames in GROUP_PERMISSIONS.items():
        permissions = list(
            Permission.objects.filter(content_type=content_type, codename__in=codenames)
        )
        missing = set(codenames) - {p.codename for p in permissions}
        if missing:
            raise RuntimeError(
                f"Permissions {sorted(missing)} are missing; run migrations first."
            )
        group, _ = Group.objects.get_or_create(name=group_name)
        group.permissions.set(permissions)
        groups[group_name] = group
    return groups
