from django.contrib.auth.models import AbstractUser
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.db import models
from django.db.models import Q

from .managers import UserManager, normalize_login_email
from .roles import ACCOUNT_CUSTOMER, ACCOUNT_EMPLOYEE, CUSTOM_PERMISSIONS
from .validators import validate_no_at_sign


class User(AbstractUser):
    """The single account table for customers and employees (docs/02 D4).

    Physical table ``GSC_USER``. The SQL-managed schema has foreign keys to ``id`` (signed
    BIGINT) and reads ``username``, ``ACCOUNT_TYPE`` and ``is_active``, so those names
    must not change. Roles come from Django groups (see ``roles.py``), not a role table.
    """

    class AccountType(models.TextChoices):
        CUSTOMER = ACCOUNT_CUSTOMER, "Customer"
        EMPLOYEE = ACCOUNT_EMPLOYEE, "Employee"

    id = models.BigAutoField(primary_key=True)
    username = models.CharField(
        "username",
        max_length=150,
        unique=True,
        help_text="Required. 150 characters or fewer. Letters, digits and ./+/-/_ only.",
        validators=[UnicodeUsernameValidator(), validate_no_at_sign],
        error_messages={"unique": "A user with that username already exists."},
    )
    email = models.EmailField("email address", unique=True)
    account_type = models.CharField(
        max_length=8,
        choices=AccountType.choices,
        default=AccountType.CUSTOMER,
        db_column="ACCOUNT_TYPE",
    )
    email_verified = models.BooleanField(default=False, db_column="EMAIL_VERIFIED")

    objects = UserManager()

    class Meta:
        db_table = "GSC_USER"
        verbose_name = "user"
        verbose_name_plural = "users"
        constraints = [
            models.CheckConstraint(
                condition=Q(account_type__in=[ACCOUNT_CUSTOMER, ACCOUNT_EMPLOYEE]),
                name="GSC_CK_USER_ACCOUNT_TYPE",
            ),
        ]
        permissions = CUSTOM_PERMISSIONS

    def clean(self):
        super().clean()
        if self.email:
            self.email = normalize_login_email(self.email)

    def save(self, *args, **kwargs):
        if self.email:
            self.email = normalize_login_email(self.email)
        super().save(*args, **kwargs)

    @property
    def is_customer(self) -> bool:
        return self.account_type == ACCOUNT_CUSTOMER

    @property
    def is_employee(self) -> bool:
        return self.account_type == ACCOUNT_EMPLOYEE
