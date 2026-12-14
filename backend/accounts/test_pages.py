"""AUTH-03: account pages (sign in/out, register, password reset, verification, settings)."""

import re

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase

from core.db import fetch_value

from .roles import ACCOUNT_CUSTOMER, ACCOUNT_EMPLOYEE, FINANCE_EMPLOYEE
from .services import ensure_employee_groups

User = get_user_model()
PASSWORD = "Sea-Breeze-2026!"
NEW_PASSWORD = "Harbor-Lights-2027!"


def link_path(message, kind: str) -> str:
    """The /accounts/... path from an emailed link (``reset`` or ``verify-email``)."""
    match = re.search(rf"https?://[^/\s]+(/accounts/{kind}/[^\s]+/[^\s]+/)", message.body)
    assert match, message.body
    return match.group(1)


class PageTestCase(TestCase):
    def setUp(self):
        cache.clear()  # throttle counters live in the cache
        self.maya = User.objects.create_user(
            "maya", "maya@example.test", PASSWORD, first_name="Maya", email_verified=True
        )


class LoginLogoutTests(PageTestCase):
    def test_login_page_renders_with_layout(self):
        response = self.client.get("/accounts/login/")
        self.assertContains(response, "<h1>Sign in</h1>", html=True)
        self.assertContains(response, "css/care.css")
        self.assertContains(response, "csrfmiddlewaretoken")

    def test_password_reset_is_linked_only_from_sign_in(self):
        reset_link = 'href="/accounts/password-reset/"'
        self.assertNotContains(self.client.get("/"), reset_link)
        self.assertNotContains(self.client.get("/accounts/register/"), reset_link)
        self.assertContains(self.client.get("/accounts/login/"), reset_link, count=1)

    def test_login_with_username_or_email(self):
        for login in ("maya", "MAYA@example.test"):
            self.client.logout()
            response = self.client.post("/accounts/login/", {"login": login, "password": PASSWORD})
            self.assertEqual(response.status_code, 302, login)
            self.assertEqual(int(self.client.session["_auth_user_id"]), self.maya.pk)

    def test_wrong_password_and_disabled_account_get_the_same_message(self):
        response = self.client.post("/accounts/login/", {"login": "maya", "password": "nope"})
        self.assertContains(response, "Invalid username/email or password.")
        self.maya.is_active = False
        self.maya.save(update_fields=["is_active"])
        response = self.client.post("/accounts/login/", {"login": "maya", "password": PASSWORD})
        self.assertContains(response, "Invalid username/email or password.")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_customer_returns_to_safe_next_only(self):
        response = self.client.post(
            "/accounts/login/", {"login": "maya", "password": PASSWORD, "next": "/cruises/101/"}
        )
        self.assertRedirects(response, "/cruises/101/", fetch_redirect_response=False)
        self.client.logout()
        response = self.client.post(
            "/accounts/login/",
            {"login": "maya", "password": PASSWORD, "next": "https://evil.example/steal"},
        )
        self.assertNotIn("evil.example", response["Location"])

    def test_staff_ignore_next_and_go_to_their_portal(self):
        groups = ensure_employee_groups()
        finance = User.objects.create_user(
            "finance", "finance@example.test", PASSWORD, account_type=ACCOUNT_EMPLOYEE
        )
        finance.groups.set([groups[FINANCE_EMPLOYEE]])
        response = self.client.post(
            "/accounts/login/", {"login": "finance", "password": PASSWORD, "next": "/cruises/101/"}
        )
        self.assertNotEqual(response["Location"], "/cruises/101/")

    def test_signed_in_users_skip_the_login_page(self):
        self.client.force_login(self.maya)
        self.assertEqual(self.client.get("/accounts/login/").status_code, 302)
        self.assertEqual(self.client.get("/accounts/register/").status_code, 302)

    def test_logout_is_post_only(self):
        self.client.force_login(self.maya)
        self.assertEqual(self.client.get("/accounts/logout/").status_code, 405)
        self.client.post("/accounts/logout/")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_repeated_login_attempts_are_throttled(self):
        for _ in range(10):
            self.client.post("/accounts/login/", {"login": "maya", "password": "nope"})
        response = self.client.post("/accounts/login/", {"login": "maya", "password": PASSWORD})
        self.assertContains(response, "Too many attempts")
        self.assertNotIn("_auth_user_id", self.client.session)


class RegisterTests(PageTestCase):
    def register(self, **overrides):
        data = {
            "first_name": "Lena",
            "last_name": "Ortiz",
            "username": "lena",
            "email": "Lena@Example.test",
            "password": PASSWORD,
            "password_confirm": PASSWORD,
        }
        data.update(overrides)
        return self.client.post("/accounts/register/", data)

    def test_registration_creates_a_signed_in_unverified_customer(self):
        response = self.register(account_type="EMPLOYEE", is_staff="on", email_verified="on")
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(username="lena")
        self.assertEqual(user.account_type, ACCOUNT_CUSTOMER)  # never taken from the form
        self.assertFalse(user.is_staff)
        self.assertFalse(user.email_verified)
        self.assertEqual(user.email, "lena@example.test")
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            fetch_value(
                "SELECT COUNT(*) FROM GSC_AUDIT_LOG WHERE ACTION_TYPE = 'ACCOUNT_REGISTERED' "
                "AND ACTOR_USER_ID = %s",
                [user.pk],
            ),
            1,
        )

    def test_validation_errors_are_shown_on_the_form(self):
        response = self.register(email="maya@example.test", password_confirm="different")
        self.assertContains(response, "An account with this email already exists.")
        response = self.register(username="has@sign")
        self.assertEqual(response.status_code, 200)
        response = self.register(password="short", password_confirm="short")
        self.assertContains(response, "too short")
        self.assertFalse(User.objects.filter(username="lena").exists())

    def test_unverified_customers_see_a_reminder(self):
        self.register()
        response = self.client.get("/accounts/settings/")
        self.assertContains(response, "t confirmed yet")


class PasswordResetTests(PageTestCase):
    def request_reset(self, email="maya@example.test"):
        return self.client.post("/accounts/password-reset/", {"email": email})

    def test_same_answer_for_known_and_unknown_email(self):
        known = self.request_reset()
        unknown = self.request_reset("nobody@example.test")
        self.assertEqual(known.status_code, 302)
        self.assertEqual(unknown.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)

    def test_reset_link_sets_password_once(self):
        self.request_reset()
        path = link_path(mail.outbox[0], "reset")
        self.assertContains(self.client.get(path), "Choose a new password")

        mismatch = self.client.post(
            path, {"new_password": NEW_PASSWORD, "new_password_confirm": "other"}
        )
        self.assertContains(mismatch, "Passwords do not match.")

        response = self.client.post(
            path, {"new_password": NEW_PASSWORD, "new_password_confirm": NEW_PASSWORD}
        )
        self.assertRedirects(response, "/accounts/login/", fetch_redirect_response=False)
        self.maya.refresh_from_db()
        self.assertTrue(self.maya.check_password(NEW_PASSWORD))

        reused = self.client.get(path)
        self.assertEqual(reused.status_code, 400)
        self.assertContains(reused, "invalid or has expired", status_code=400)

    def test_garbage_link_is_rejected(self):
        response = self.client.get("/accounts/reset/xx/not-a-token/")
        self.assertEqual(response.status_code, 400)


class VerifyEmailTests(PageTestCase):
    def setUp(self):
        super().setUp()
        self.lena = User.objects.create_user("lena", "lena@example.test", PASSWORD)

    def test_get_does_not_verify_but_post_does(self):
        from .emails import send_verification_email

        send_verification_email(self.lena)
        path = link_path(mail.outbox[0], "verify-email")
        self.assertContains(self.client.get(path), "Confirm my email")
        self.lena.refresh_from_db()
        self.assertFalse(self.lena.email_verified)

        self.client.post(path)
        self.lena.refresh_from_db()
        self.assertTrue(self.lena.email_verified)

    def test_resend_requires_login_and_post(self):
        self.assertEqual(self.client.post("/accounts/verify-email/resend/").status_code, 302)
        self.client.force_login(self.lena)
        self.assertEqual(self.client.get("/accounts/verify-email/resend/").status_code, 405)
        self.client.post("/accounts/verify-email/resend/")
        self.assertEqual(len(mail.outbox), 1)


class SettingsTests(PageTestCase):
    def test_guests_are_sent_to_login(self):
        response = self.client.get("/accounts/settings/")
        self.assertIn("/accounts/login/?next=/accounts/settings/", response["Location"])

    def test_change_name_keeps_verification(self):
        self.client.force_login(self.maya)
        self.client.post(
            "/accounts/settings/",
            {
                "action": "profile",
                "profile-first_name": "Maya",
                "profile-last_name": "Chen-Ruiz",
                "profile-email": "maya@example.test",
            },
        )
        self.maya.refresh_from_db()
        self.assertEqual(self.maya.last_name, "Chen-Ruiz")
        self.assertTrue(self.maya.email_verified)
        self.assertEqual(len(mail.outbox), 0)

    def test_new_email_must_be_verified_again(self):
        self.client.force_login(self.maya)
        self.client.post(
            "/accounts/settings/",
            {
                "action": "profile",
                "profile-first_name": "Maya",
                "profile-last_name": "Chen",
                "profile-email": "maya.new@example.test",
            },
        )
        self.maya.refresh_from_db()
        self.assertEqual(self.maya.email, "maya.new@example.test")
        self.assertFalse(self.maya.email_verified)
        self.assertEqual(len(mail.outbox), 1)

    def test_account_type_cannot_be_changed(self):
        self.client.force_login(self.maya)
        self.client.post(
            "/accounts/settings/",
            {
                "action": "profile",
                "profile-first_name": "Maya",
                "profile-last_name": "Chen",
                "profile-email": "maya@example.test",
                "account_type": ACCOUNT_EMPLOYEE,
                "profile-account_type": ACCOUNT_EMPLOYEE,
            },
        )
        self.maya.refresh_from_db()
        self.assertEqual(self.maya.account_type, ACCOUNT_CUSTOMER)

    def test_password_change_keeps_this_session(self):
        self.client.force_login(self.maya)
        wrong = self.client.post(
            "/accounts/settings/",
            {
                "action": "password",
                "password-old_password": "nope",
                "password-new_password1": NEW_PASSWORD,
                "password-new_password2": NEW_PASSWORD,
            },
        )
        self.assertEqual(wrong.status_code, 200)
        self.client.post(
            "/accounts/settings/",
            {
                "action": "password",
                "password-old_password": PASSWORD,
                "password-new_password1": NEW_PASSWORD,
                "password-new_password2": NEW_PASSWORD,
            },
        )
        self.maya.refresh_from_db()
        self.assertTrue(self.maya.check_password(NEW_PASSWORD))
        self.assertEqual(self.client.get("/accounts/settings/").status_code, 200)


class SecurityEvidenceTests(PageTestCase):
    """Assignment requirements shown by tests (docs/01 B9): SQL injection, XSS, CSRF."""

    def test_sql_injection_in_login_is_just_a_wrong_login(self):
        for attempt in ("' OR '1'='1", "maya' -- ", "maya'; DROP TABLE GSC_USER; --"):
            response = self.client.post("/accounts/login/", {"login": attempt, "password": attempt})
            self.assertContains(response, "Invalid username/email or password.")
        self.assertTrue(User.objects.filter(username="maya").exists())

    def test_script_in_a_name_is_escaped_not_run(self):
        payload = "<script>alert('xss')</script>"
        self.client.force_login(self.maya)
        self.client.post(
            "/accounts/settings/",
            {
                "action": "profile",
                "profile-first_name": payload,
                "profile-last_name": "Chen",
                "profile-email": "maya@example.test",
            },
        )
        self.maya.refresh_from_db()
        self.assertEqual(self.maya.first_name, payload)  # stored as typed
        page = self.client.get("/accounts/settings/").content.decode()
        self.assertNotIn(payload, page)  # never rendered as live HTML
        self.assertIn("&lt;script&gt;", page)

    def test_forms_require_a_csrf_token(self):
        from django.test import Client

        strict = Client(enforce_csrf_checks=True)
        response = strict.post("/accounts/login/", {"login": "maya", "password": PASSWORD})
        self.assertEqual(response.status_code, 403)
        strict.force_login(self.maya)
        self.assertEqual(strict.post("/accounts/logout/").status_code, 403)
        self.assertEqual(
            strict.post(
                "/accounts/settings/",
                {"action": "password", "password-old_password": PASSWORD},
            ).status_code,
            403,
        )
