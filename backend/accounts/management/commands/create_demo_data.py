"""Create the three employee groups and the four demo accounts (roadmap AUTH-02).

Follows the provisioning block at the top of database/02_seed_data.sql: the seed looks
accounts up by username and verifies that exactly these four exist with the right groups,
so the usernames and roles here must not change. Passwords are hashed by Django
(set_password via create_user); nothing is written to auth tables with raw SQL.
"""

import os

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.roles import (
    ACCOUNT_CUSTOMER,
    ACCOUNT_EMPLOYEE,
    ADMINISTRATOR,
    FINANCE_EMPLOYEE,
    OPERATIONS_MANAGER,
)
from accounts.services import ensure_employee_groups

# (username, email, first name, last name, account type, employee group)
DEMO_ACCOUNTS = (
    ("maya", "maya.chen@gmail.com", "Maya", "Chen", ACCOUNT_CUSTOMER, None),
    ("ops", "sam.patel@carecruiseline.com", "Sam", "Patel", ACCOUNT_EMPLOYEE, OPERATIONS_MANAGER),
    ("finance", "taylor.brooks@carecruiseline.com", "Taylor", "Brooks", ACCOUNT_EMPLOYEE, FINANCE_EMPLOYEE),
    ("admin", "morgan.lee@carecruiseline.com", "Morgan", "Lee", ACCOUNT_EMPLOYEE, ADMINISTRATOR),
)


class Command(BaseCommand):
    help = "Create the employee groups/permissions and the four demo accounts on a fresh database."

    def handle(self, *args, **options):
        password = os.getenv("DEMO_ACCOUNT_PASSWORD", "")
        if not password:
            raise CommandError("Set DEMO_ACCOUNT_PASSWORD in backend/.env.")

        User = get_user_model()
        for username, email, first, last, *_ in DEMO_ACCOUNTS:
            candidate = User(username=username, email=email, first_name=first, last_name=last)
            try:
                validate_password(password, candidate)
            except ValidationError as exc:
                raise CommandError(
                    f"DEMO_ACCOUNT_PASSWORD is too weak for '{username}': {' '.join(exc.messages)}"
                ) from exc

        with transaction.atomic():
            # The seed requires exactly four accounts, so never add to an existing set.
            if User.objects.exists():
                raise CommandError(
                    "Accounts already exist. Use a fresh database (make reset-db); "
                    "the seed requires exactly the four demo accounts."
                )
            groups = ensure_employee_groups()
            for username, email, first, last, account_type, role in DEMO_ACCOUNTS:
                user = User.objects.create_user(
                    username=username,
                    email=email,
                    password=password,
                    first_name=first,
                    last_name=last,
                    account_type=account_type,
                    email_verified=True,
                    is_active=True,
                    is_staff=(role == ADMINISTRATOR),
                    is_superuser=False,
                )
                if role:
                    user.groups.set([groups[role]])
                self.stdout.write(f"  {username:<8} {account_type:<8} {role or '(no group)'}")

        self.stdout.write(self.style.SUCCESS("Created 3 employee groups and 4 demo accounts."))
