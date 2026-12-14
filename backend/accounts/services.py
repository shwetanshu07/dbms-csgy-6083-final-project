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
from core.errors import BusinessRuleViolation, Conflict, NotFound, ValidationFailed
from core.transactions import run_transaction

from .emails import send_account_setup_email, send_password_reset_email, send_verification_email
from .roles import ACCOUNT_CUSTOMER, ACCOUNT_EMPLOYEE, ADMINISTRATOR, EMPLOYEE_GROUPS, GROUP_PERMISSIONS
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


# --------------------------------------------------------------------------- user management (ADM-01)
#
# Administrators provision staff, activate/deactivate accounts and change staff roles
# (docs/01 B3, B8; docs/03 F7; docs/05 T4). Rules:
# - Exactly one employee group per employee; customers have none; the account type never
#   changes. Accounts are never deleted (FKs restrict); they are deactivated.
# - The last active Administrator can't be deactivated or demoted. An administrator can't
#   change their own status or role here (they would lock themselves out mid-session).
# - Every change is audited in the same transaction and takes effect on the user's next
#   request (groups are read per request; Django drops inactive users from the session).
#
# Concurrency: every change locks the GSC_USER rows of all Administrator-group members,
# the actor and the target, in ascending id order (docs/04 O5: account-only operations
# lock user rows and take no trip/group locks). Then it re-reads who is an active
# administrator. So two administrators deactivating each other at the same moment run
# one after the other, and the second sees the first's change and is refused.


def _active_admin_ids() -> set[int]:
    return set(
        get_user_model()
        .objects.filter(groups__name=ADMINISTRATOR, is_active=True)
        .values_list("id", flat=True)
    )


def _group(role: str) -> Group:
    """One of the three employee groups (created by create_demo_data / ensure_employee_groups)."""
    return Group.objects.get(name=role)


def _role_of(user) -> str | None:
    names = list(user.groups.filter(name__in=EMPLOYEE_GROUPS).values_list("name", flat=True))
    return names[0] if len(names) == 1 else None


def _lock_for_account_change(actor_id: int, target_id: int | None = None):
    """Inside a transaction: lock admins + actor + target (ascending id), check the actor.

    Returns (actor, target) as freshly locked rows. The admin id list is read first and
    then locked; an administrator added concurrently can only make the later checks safer.
    """
    user_model = get_user_model()
    admin_ids = user_model.objects.filter(groups__name=ADMINISTRATOR).values_list("id", flat=True)
    ids = set(admin_ids) | {actor_id} | ({target_id} if target_id is not None else set())
    locked = {u.id: u for u in user_model.objects.select_for_update().filter(id__in=ids).order_by("id")}

    actor = locked.get(actor_id)
    if actor is None or not actor.is_active or actor.id not in _active_admin_ids():
        raise BusinessRuleViolation("Only an active administrator can manage accounts.", code="not_allowed")
    if target_id is None:
        return actor, None
    target = locked.get(target_id)
    if target is None:
        raise NotFound("Account not found.")
    return actor, target


def _check_admin_kept(actor, target, *, removing_admin: bool) -> None:
    """Refuse a change that would leave no active administrator, or that changes oneself."""
    if removing_admin and not (_active_admin_ids() - {target.id}):
        raise BusinessRuleViolation(
            "This is the last active administrator; add or activate another administrator first.",
            code="last_admin",
        )
    if target.id == actor.id:
        raise BusinessRuleViolation(
            "You can't change your own account status or role here; ask another administrator.",
            code="self_change",
        )


def provision_staff(actor_id: int, *, username, email, first_name, last_name, role):
    """Create an EMPLOYEE in exactly one group with no usable password, audit it, then email
    a one-time setup link (after commit). Input already validated by the form."""
    if role not in EMPLOYEE_GROUPS:
        raise ValidationFailed("Choose one of the three staff roles.", code="invalid_role")
    user_model = get_user_model()

    def create():
        _lock_for_account_change(actor_id)
        user = user_model.objects.create_user(
            username=username,
            email=email,
            password=None,  # unusable until the setup link is used
            first_name=first_name,
            last_name=last_name,
            account_type=ACCOUNT_EMPLOYEE,
            email_verified=False,
            is_staff=(role == ADMINISTRATOR),
            is_superuser=False,
        )
        user.groups.set([_group(role)])
        write_audit(
            actor_id=actor_id,
            action_type="STAFF_CREATE",
            entity_type="USER",
            entity_key=entity_key(user=user.id),
            new={"username": user.username, "account_type": ACCOUNT_EMPLOYEE, "role": role},
        )
        return user

    try:
        user = run_transaction(create)
    except IntegrityError as exc:
        raise Conflict("That username or email is already used by another account.", code="duplicate") from exc
    send_account_setup_email(user)  # after commit: never email about a rolled-back account
    return user


def resend_setup_link(actor_id: int, user_id: int) -> None:
    """Email a new setup link to an active employee who has not set a password yet."""
    def check():
        _actor, target = _lock_for_account_change(actor_id, user_id)
        if not target.is_employee or not target.is_active or target.has_usable_password():
            raise BusinessRuleViolation(
                "Setup links are only for active staff who haven't set a password yet.", code="no_setup"
            )
        return target

    send_account_setup_email(run_transaction(check))


def set_active(actor_id: int, user_id: int, active: bool) -> bool:
    """Activate or deactivate any account. Returns False if it was already in that state."""

    def change():
        actor, target = _lock_for_account_change(actor_id, user_id)
        if target.is_active == active:
            return False
        _check_admin_kept(actor, target, removing_admin=not active and target.id in _active_admin_ids())
        target.is_active = active
        target.save(update_fields=["is_active"])
        write_audit(
            actor_id=actor_id,
            action_type="USER_ACTIVATE" if active else "USER_DEACTIVATE",
            entity_type="USER",
            entity_key=entity_key(user=target.id),
            old={"is_active": not active},
            new={"is_active": active},
        )
        return True

    return run_transaction(change)


def change_role(actor_id: int, user_id: int, role: str) -> bool:
    """Move an employee to another of the three groups. Returns False if unchanged."""
    if role not in EMPLOYEE_GROUPS:
        raise ValidationFailed("Choose one of the three staff roles.", code="invalid_role")

    def change():
        actor, target = _lock_for_account_change(actor_id, user_id)
        if not target.is_employee:
            raise BusinessRuleViolation("Customers don't have staff roles.", code="not_employee")
        old_role = _role_of(target)
        if old_role == role:
            return False
        _check_admin_kept(
            actor, target,
            removing_admin=old_role == ADMINISTRATOR and target.id in _active_admin_ids(),
        )
        target.groups.set([_group(role)])  # exactly one group
        target.is_staff = role == ADMINISTRATOR
        target.save(update_fields=["is_staff"])
        write_audit(
            actor_id=actor_id,
            action_type="ROLE_CHANGE",
            entity_type="USER",
            entity_key=entity_key(user=target.id),
            old={"role": old_role},
            new={"role": role},
        )
        return True

    return run_transaction(change)
