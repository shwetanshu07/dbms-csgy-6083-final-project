from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase

from .roles import (
    ACCOUNT_CUSTOMER,
    ACCOUNT_EMPLOYEE,
    ADMINISTRATOR,
    EMPLOYEE_GROUPS,
    FINANCE_EMPLOYEE,
    GROUP_PERMISSIONS,
    OPERATIONS_MANAGER,
)
from .services import ensure_employee_groups

User = get_user_model()
PASSWORD = "Sea-Breeze-2026!"


class UserTableTests(TestCase):
    """The physical names the SQL schema and seed depend on (docs/02 D4)."""

    def test_table_and_columns(self):
        with connection.cursor() as cursor:
            tables = connection.introspection.table_names(cursor)
            columns = {
                col.name
                for col in connection.introspection.get_table_description(cursor, "GSC_USER")
            }
        self.assertIn("GSC_USER", tables)
        self.assertIn("GSC_USER_groups", tables)
        self.assertIn("GSC_USER_user_permissions", tables)
        self.assertTrue({"id", "username", "email", "ACCOUNT_TYPE", "EMAIL_VERIFIED", "is_active"} <= columns)

    def test_id_is_signed_bigint(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT COLUMN_TYPE FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'GSC_USER' AND COLUMN_NAME = 'id'"
            )
            (column_type,) = cursor.fetchone()
        self.assertEqual(column_type.lower(), "bigint")

    def test_account_type_check_constraint(self):
        user = User.objects.create_user("check", "check@example.test", PASSWORD)
        with self.assertRaises(IntegrityError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE GSC_USER SET ACCOUNT_TYPE = %s WHERE id = %s", ["ADMIN", user.pk]
                )


class UserCreationTests(TestCase):
    def test_create_user_defaults_to_customer_and_lowercases_email(self):
        user = User.objects.create_user("maya", "  Maya@Example.TEST ", PASSWORD)
        self.assertEqual(user.email, "maya@example.test")
        self.assertEqual(user.account_type, ACCOUNT_CUSTOMER)
        self.assertFalse(user.email_verified)
        self.assertTrue(user.is_customer)
        self.assertNotEqual(user.password, PASSWORD)  # hashed

    def test_email_required(self):
        with self.assertRaises(ValueError):
            User.objects.create_user("noemail", "", PASSWORD)

    def test_email_unique_regardless_of_case(self):
        User.objects.create_user("first", "same@example.test", PASSWORD)
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user("second", "SAME@example.test", PASSWORD)

    def test_username_cannot_contain_at_sign(self):
        with self.assertRaises(ValidationError):
            User.objects.create_user("bob@example.test", "bob@example.test", PASSWORD)
        user = User(username="a@b", email="ab@example.test")
        with self.assertRaises(ValidationError):
            user.full_clean()

    def test_create_superuser_is_employee_administrator(self):
        user = User.objects.create_superuser("root_admin", "Admin@Example.test", PASSWORD)
        self.assertEqual(user.account_type, ACCOUNT_EMPLOYEE)
        self.assertTrue(user.email_verified)
        self.assertEqual(list(user.groups.values_list("name", flat=True)), [ADMINISTRATOR])

    def test_create_superuser_rejects_customer(self):
        with self.assertRaises(ValueError):
            User.objects.create_superuser(
                "bad_admin", "bad@example.test", PASSWORD, account_type=ACCOUNT_CUSTOMER
            )


class LoginBackendTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("maya", "maya@example.test", PASSWORD)

    def test_login_with_username(self):
        self.assertEqual(authenticate(username="maya", password=PASSWORD), self.user)

    def test_login_with_email_any_case(self):
        self.assertEqual(authenticate(username="MAYA@example.test", password=PASSWORD), self.user)

    def test_wrong_password_fails(self):
        self.assertIsNone(authenticate(username="maya", password="wrong-password"))
        self.assertIsNone(authenticate(username="maya@example.test", password="wrong-password"))

    def test_unknown_account_fails(self):
        self.assertIsNone(authenticate(username="nobody", password=PASSWORD))
        self.assertIsNone(authenticate(username="nobody@example.test", password=PASSWORD))

    def test_inactive_account_fails(self):
        self.user.is_active = False
        self.user.save()
        self.assertIsNone(authenticate(username="maya", password=PASSWORD))

    def test_client_login_uses_backend(self):
        self.assertTrue(self.client.login(username="maya@example.test", password=PASSWORD))


class EmployeeGroupTests(TestCase):
    def test_groups_match_permission_matrix(self):
        ensure_employee_groups()
        self.assertEqual(
            set(Group.objects.values_list("name", flat=True)), set(EMPLOYEE_GROUPS)
        )
        for name, codenames in GROUP_PERMISSIONS.items():
            group = Group.objects.get(name=name)
            self.assertEqual(
                set(group.permissions.values_list("codename", flat=True)), set(codenames)
            )

    def test_is_idempotent(self):
        ensure_employee_groups()
        ensure_employee_groups()
        self.assertEqual(Group.objects.count(), 3)

    def test_roles_are_separated(self):
        ops = set(GROUP_PERMISSIONS[OPERATIONS_MANAGER])
        finance = set(GROUP_PERMISSIONS[FINANCE_EMPLOYEE])
        self.assertNotIn("record_offline_payment", ops)
        self.assertNotIn("manage_standard_prices", ops)
        self.assertNotIn("manage_trips", finance)
        self.assertNotIn("view_manifest", finance)
