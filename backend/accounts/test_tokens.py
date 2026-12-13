import datetime
import re
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from core.db import fetch_all

User = get_user_model()
PASSWORD = "Sea-Breeze-2026!"
NEW_PASSWORD = "Harbor-Lights-2027!"
JSON = "application/json"
LINK_RE = re.compile(r"/accounts/(?:verify-email|reset)/([^/\s]+)/([^/\s]+)/")


def link_parts(message) -> dict:
    uid, token = LINK_RE.search(message.body).groups()
    return {"uid": uid, "token": token}


@override_settings(APP_BASE_URL="https://care.example")
class TokenApiTestCase(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox.clear()

    def post(self, url, body=None, client=None, **extra):
        return (client or self.client).post(url, body or {}, content_type=JSON, **extra)

    def audit_actions(self, user):
        rows = fetch_all(
            "SELECT ACTION_TYPE FROM GSC_AUDIT_LOG WHERE ENTITY_KEY = %s ORDER BY AUDIT_ID",
            [f"user={user.id}"],
        )
        return [r["ACTION_TYPE"] for r in rows]


class EmailVerificationTests(TokenApiTestCase):
    def register(self):
        response = self.post(
            "/api/auth/register/",
            {
                "username": "lena", "email": "lena@example.test", "first_name": "Lena",
                "last_name": "Park", "password": PASSWORD, "password_confirm": PASSWORD,
            },
        )
        self.assertEqual(response.status_code, 201)
        return User.objects.get(username="lena")

    def test_registration_emails_a_link_that_verifies(self):
        user = self.register()
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["lena@example.test"])
        self.assertIn("https://care.example/accounts/verify-email/", message.body)

        response = self.post("/api/auth/verify-email/", link_parts(message))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"email_verified": True})
        user.refresh_from_db()
        self.assertTrue(user.email_verified)
        self.assertEqual(self.audit_actions(user), ["ACCOUNT_REGISTERED", "EMAIL_VERIFIED"])

        # Clicking the link again is harmless.
        again = self.post("/api/auth/verify-email/", link_parts(message))
        self.assertEqual(again.status_code, 200)
        self.assertEqual(self.audit_actions(user).count("EMAIL_VERIFIED"), 1)

    def test_bad_links_get_one_generic_error(self):
        user = self.register()
        parts = link_parts(mail.outbox[0])
        for body in [
            {**parts, "token": "bad-token"},
            {**parts, "uid": "bm9wZQ"},  # base64 of "nope"
            {**parts, "uid": "!!!"},
        ]:
            response = self.post("/api/auth/verify-email/", body)
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json()["error"]["code"], "invalid_token")
        user.refresh_from_db()
        self.assertFalse(user.email_verified)

    def test_reset_token_cannot_be_used_for_verification(self):
        user = self.register()
        self.post("/api/auth/password-reset/", {"email": "lena@example.test"})
        reset_parts = link_parts(mail.outbox[-1])
        response = self.post("/api/auth/verify-email/", reset_parts)
        self.assertEqual(response.status_code, 400)
        user.refresh_from_db()
        self.assertFalse(user.email_verified)

    def test_resend_requires_login_and_only_sends_when_unverified(self):
        self.assertEqual(self.post("/api/auth/verify-email/resend/").status_code, 401)
        user = self.register()
        self.client.force_login(user)
        mail.outbox.clear()
        self.assertEqual(self.post("/api/auth/verify-email/resend/").status_code, 202)
        self.assertEqual(len(mail.outbox), 1)
        user.email_verified = True
        user.save()
        self.assertEqual(self.post("/api/auth/verify-email/resend/").status_code, 200)
        self.assertEqual(len(mail.outbox), 1)

    def test_unverified_customer_can_still_log_in(self):
        self.register()
        response = self.post("/api/auth/login/", {"login": "lena", "password": PASSWORD})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["user"]["email_verified"])


class PasswordResetTests(TokenApiTestCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user("maya", "maya@example.test", PASSWORD)

    def request_reset(self, email="maya@example.test", **extra):
        response = self.post("/api/auth/password-reset/", {"email": email}, **extra)
        self.assertEqual(response.status_code, 202)
        return response

    def confirm(self, parts, password=NEW_PASSWORD, **extra):
        return self.post(
            "/api/auth/password-reset/confirm/",
            {**parts, "new_password": password, "new_password_confirm": password},
            **extra,
        )

    def test_full_reset_flow(self):
        self.request_reset("MAYA@example.test")
        self.assertEqual(len(mail.outbox), 1)
        response = self.confirm(link_parts(mail.outbox[0]))
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PASSWORD))
        self.assertFalse(self.user.check_password(PASSWORD))
        self.assertTrue(self.user.email_verified)  # the link proved inbox ownership
        self.assertEqual(self.audit_actions(self.user), ["PASSWORD_RESET"])

    def test_response_does_not_reveal_whether_the_account_exists(self):
        known = self.request_reset("maya@example.test").json()
        unknown = self.request_reset("nobody@example.test").json()
        self.assertEqual(known, unknown)
        self.assertEqual(len(mail.outbox), 1)

    def test_disabled_accounts_get_no_email(self):
        self.user.is_active = False
        self.user.save()
        self.request_reset()
        self.assertEqual(len(mail.outbox), 0)

    def test_forged_host_header_is_rejected(self):
        response = self.post(
            "/api/auth/password-reset/", {"email": "maya@example.test"}, HTTP_HOST="evil.example"
        )
        self.assertEqual(response.status_code, 400)  # ALLOWED_HOSTS
        self.assertEqual(len(mail.outbox), 0)

    @override_settings(ALLOWED_HOSTS=["*"])  # worst case: a server that accepts any Host
    def test_link_uses_configured_base_url_not_the_host_header(self):
        self.request_reset(HTTP_HOST="evil.example")
        body = mail.outbox[0].body
        self.assertIn("https://care.example/accounts/reset/", body)
        self.assertNotIn("evil.example", body)

    def test_token_works_only_once(self):
        self.request_reset()
        parts = link_parts(mail.outbox[0])
        self.assertEqual(self.confirm(parts).status_code, 200)
        second = self.confirm(parts, password="Another-Pass-2028!")
        self.assertEqual(second.status_code, 400)
        self.assertEqual(second.json()["error"]["code"], "invalid_token")

    def test_token_expires(self):
        self.request_reset()
        parts = link_parts(mail.outbox[0])
        later = datetime.datetime.now() + datetime.timedelta(hours=2)
        with mock.patch.object(PasswordResetTokenGenerator, "_now", return_value=later):
            response = self.confirm(parts)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "invalid_token")

    def test_new_password_is_validated(self):
        self.request_reset()
        parts = link_parts(mail.outbox[0])
        weak = self.confirm(parts, password="password")
        self.assertEqual(weak.status_code, 400)
        self.assertIn("new_password", weak.json()["error"]["fields"])
        mismatch = self.post(
            "/api/auth/password-reset/confirm/",
            {**parts, "new_password": NEW_PASSWORD, "new_password_confirm": "nope-Nope-123"},
        )
        self.assertIn("new_password_confirm", mismatch.json()["error"]["fields"])
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))  # unchanged

    def test_reset_signs_out_existing_sessions(self):
        other_device = Client()
        other_device.force_login(self.user)
        self.assertEqual(other_device.get("/api/auth/me/", HTTP_ACCEPT=JSON).status_code, 200)
        self.request_reset()
        self.confirm(link_parts(mail.outbox[0]))
        self.assertEqual(other_device.get("/api/auth/me/", HTTP_ACCEPT=JSON).status_code, 401)

    def test_reset_requests_are_rate_limited(self):
        for _ in range(5):
            self.request_reset()
        response = self.post("/api/auth/password-reset/", {"email": "maya@example.test"})
        self.assertEqual(response.status_code, 429)
