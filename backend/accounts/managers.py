from django.contrib.auth.models import UserManager as DjangoUserManager
from django.db import transaction

from .roles import ACCOUNT_CUSTOMER, ACCOUNT_EMPLOYEE, ADMINISTRATOR
from .validators import validate_no_at_sign


def normalize_login_email(email: str | None) -> str:
    """Emails are stored fully lowercased so uniqueness and login are case-insensitive."""
    if not email or not email.strip():
        raise ValueError("Users must have an email address.")
    return email.strip().lower()


class UserManager(DjangoUserManager):
    def create_user(self, username, email=None, password=None, **extra_fields):
        validate_no_at_sign(username)
        # Least privilege by default: a user is a customer unless explicitly an employee.
        extra_fields.setdefault("account_type", ACCOUNT_CUSTOMER)
        return super().create_user(
            username, normalize_login_email(email), password, **extra_fields
        )

    @transaction.atomic
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        """Bootstrap administrator: always an EMPLOYEE in the Administrator group."""
        validate_no_at_sign(username)
        if extra_fields.get("account_type", ACCOUNT_EMPLOYEE) != ACCOUNT_EMPLOYEE:
            raise ValueError("Superusers must be EMPLOYEE accounts.")
        extra_fields["account_type"] = ACCOUNT_EMPLOYEE
        extra_fields.setdefault("email_verified", True)
        user = super().create_superuser(
            username, normalize_login_email(email), password, **extra_fields
        )

        from .services import ensure_employee_groups

        groups = ensure_employee_groups()
        user.groups.set([groups[ADMINISTRATOR]])
        return user
