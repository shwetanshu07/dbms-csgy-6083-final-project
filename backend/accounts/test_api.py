from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase

from core.db import fetch_all

from .roles import ACCOUNT_CUSTOMER, ACCOUNT_EMPLOYEE, OPERATIONS_MANAGER
from .services import ensure_employee_groups

User = get_user_model()
PASSWORD = "Sea-Breeze-2026!"
JSON = "application/json"


def register_body(**overrides):
    body = {
        "username": "lena",
        "email": "Lena@Example.test",
        "first_name": "Lena",
        "last_name": "Park",
        "password": PASSWORD,
        "password_confirm": PASSWORD,
    }
    body.update(overrides)
    return body


class AuthApiTestCase(TestCase):
    def setUp(self):
        cache.clear()  # throttle counters live in the cache

    def post(self, url, body=None, client=None, **extra):
        return (client or self.client).post(url, body or {}, content_type=JSON, **extra)


class CsrfTests(AuthApiTestCase):
    def test_csrf_endpoint_sets_cookie(self):
        response = self.client.get("/api/auth/csrf/", HTTP_ACCEPT=JSON)
        self.assertEqual(response.status_code, 200)
        self.assertIn("csrftoken", response.cookies)
        self.assertTrue(response.json()["csrf_token"])

    def test_login_and_register_require_csrf_token(self):
        User.objects.create_user("maya", "maya@example.test", PASSWORD)
        strict = Client(enforce_csrf_checks=True)
        for url, body in [
            ("/api/auth/login/", {"login": "maya", "password": PASSWORD}),
            ("/api/auth/register/", register_body()),
        ]:
            response = self.post(url, body, client=strict)
            self.assertEqual(response.status_code, 403, url)
            self.assertEqual(response.json()["error"]["code"], "permission_denied")

        token = strict.get("/api/auth/csrf/").json()["csrf_token"]
        response = self.post(
            "/api/auth/login/", {"login": "maya", "password": PASSWORD},
            client=strict, HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 200)


class RegisterTests(AuthApiTestCase):
    def test_creates_unverified_customer(self):
        response = self.post("/api/auth/register/", register_body())
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["account_type"], ACCOUNT_CUSTOMER)
        self.assertEqual(body["email"], "lena@example.test")
        self.assertFalse(body["email_verified"])
        self.assertIsNone(body["role"])
        self.assertNotIn("password", body)
        user = User.objects.get(username="lena")
        self.assertTrue(user.check_password(PASSWORD))
        self.assertNotEqual(user.password, PASSWORD)

    def test_staff_fields_in_the_request_are_ignored(self):
        response = self.post(
            "/api/auth/register/",
            register_body(account_type=ACCOUNT_EMPLOYEE, is_staff=True, is_superuser=True,
                          email_verified=True, groups=["Administrator"]),
        )
        self.assertEqual(response.status_code, 201)
        user = User.objects.get(username="lena")
        self.assertEqual(user.account_type, ACCOUNT_CUSTOMER)
        self.assertFalse(user.is_staff or user.is_superuser or user.email_verified)
        self.assertFalse(user.groups.exists())

    def test_registration_is_audited_without_personal_data(self):
        self.post("/api/auth/register/", register_body())
        user = User.objects.get(username="lena")
        rows = fetch_all(
            "SELECT ACTOR_USER_ID, ACTION_TYPE, ENTITY_KEY, NEW_VALUES FROM GSC_AUDIT_LOG "
            "WHERE ENTITY_TYPE = 'USER'"
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["ACTION_TYPE"], "ACCOUNT_REGISTERED")
        self.assertEqual(rows[0]["ENTITY_KEY"], f"user={user.id}")
        self.assertNotIn("lena@example.test", rows[0]["NEW_VALUES"])
        self.assertNotIn("pbkdf2", rows[0]["NEW_VALUES"])

    def test_validation_errors_are_reported_per_field(self):
        cases = [
            (register_body(password_confirm="different-Pass-1"), "password_confirm"),
            (register_body(password="password", password_confirm="password"), "password"),
            (register_body(username="lena@example.test"), "username"),
            (register_body(email="not-an-email"), "email"),
            (register_body(first_name=""), "first_name"),
        ]
        for body, field in cases:
            response = self.post("/api/auth/register/", body)
            self.assertEqual(response.status_code, 400, field)
            error = response.json()["error"]
            self.assertEqual(error["code"], "invalid")
            self.assertIn(field, error["fields"])

    def test_duplicates_are_rejected_regardless_of_case(self):
        User.objects.create_user("lena", "lena@example.test", PASSWORD)
        dup_username = self.post("/api/auth/register/", register_body(username="LENA", email="new@example.test"))
        self.assertIn("username", dup_username.json()["error"]["fields"])
        dup_email = self.post("/api/auth/register/", register_body(username="lena2", email="LENA@EXAMPLE.TEST"))
        self.assertIn("email", dup_email.json()["error"]["fields"])


class LoginTests(AuthApiTestCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user("maya", "maya@example.test", PASSWORD, first_name="Maya")

    def test_login_by_username_or_email_then_me(self):
        for login in ["maya", "MAYA@example.test"]:
            client = Client()
            response = self.post("/api/auth/login/", {"login": login, "password": PASSWORD}, client=client)
            self.assertEqual(response.status_code, 200, login)
            self.assertEqual(response.json()["user"]["username"], "maya")
            me = client.get("/api/auth/me/", HTTP_ACCEPT=JSON)
            self.assertEqual(me.status_code, 200)
            self.assertEqual(me.json()["email"], "maya@example.test")
            self.assertFalse(me.json()["email_verified"])

    def test_failures_are_indistinguishable(self):
        self.user.is_active = False
        self.user.save()
        User.objects.create_user("sam", "sam@example.test", PASSWORD)
        messages = set()
        for body in [
            {"login": "sam", "password": "wrong-password"},      # wrong password
            {"login": "nobody", "password": PASSWORD},           # unknown username
            {"login": "nobody@example.test", "password": PASSWORD},  # unknown email
            {"login": "maya", "password": PASSWORD},             # disabled account
        ]:
            response = self.post("/api/auth/login/", body)
            self.assertEqual(response.status_code, 400)
            error = response.json()["error"]
            self.assertEqual(error["code"], "invalid_credentials")
            messages.add(error["message"])
        self.assertEqual(len(messages), 1)

    def test_login_rotates_the_session_key(self):
        session = self.client.session
        session["probe"] = True
        session.save()
        before = session.session_key
        self.post("/api/auth/login/", {"login": "maya", "password": PASSWORD})
        self.assertNotEqual(self.client.session.session_key, before)

    def test_employee_login_reports_role_and_permissions(self):
        groups = ensure_employee_groups()
        ops = User.objects.create_user("ops", "ops@example.test", PASSWORD, account_type=ACCOUNT_EMPLOYEE)
        ops.groups.set([groups[OPERATIONS_MANAGER]])
        body = self.post("/api/auth/login/", {"login": "ops", "password": PASSWORD}).json()["user"]
        self.assertEqual(body["role"], OPERATIONS_MANAGER)
        self.assertIn("publish_trip", body["permissions"])
        self.assertNotIn("record_offline_payment", body["permissions"])

    def test_login_is_rate_limited(self):
        for _ in range(10):
            self.post("/api/auth/login/", {"login": "maya", "password": "wrong-password"})
        response = self.post("/api/auth/login/", {"login": "maya", "password": PASSWORD})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json()["error"]["code"], "throttled")


class LogoutAndMeTests(AuthApiTestCase):
    def test_me_requires_login_with_401(self):
        response = self.client.get("/api/auth/me/", HTTP_ACCEPT=JSON)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"]["code"], "not_authenticated")

    def test_logout_ends_the_session(self):
        User.objects.create_user("maya", "maya@example.test", PASSWORD)
        self.post("/api/auth/login/", {"login": "maya", "password": PASSWORD})
        self.assertEqual(self.post("/api/auth/logout/").status_code, 204)
        self.assertEqual(self.client.get("/api/auth/me/", HTTP_ACCEPT=JSON).status_code, 401)

    def test_logout_requires_login(self):
        self.assertEqual(self.post("/api/auth/logout/").status_code, 401)
