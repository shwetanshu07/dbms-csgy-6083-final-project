"""Friendly error pages for DomainError raised by HTML views (core.middleware)."""

from django.test import TestCase, override_settings
from django.urls import path

from .errors import BusinessRuleViolation, LockTimeout


def conflict_view(request):
    raise BusinessRuleViolation("Room 804 was just booked. Choose another room.")


def busy_view(request):
    raise LockTimeout()


urlpatterns = [
    path("conflict/", conflict_view),
    path("busy/", busy_view),
    path("api/conflict/", conflict_view),
]


@override_settings(ROOT_URLCONF=__name__)
class DomainErrorPageTests(TestCase):
    def test_business_rule_shows_its_safe_message(self):
        response = self.client.get("/conflict/")
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, "Room 804 was just booked", status_code=409)
        self.assertContains(response, "css/care.css", status_code=409)

    def test_lock_timeout_is_a_busy_page_not_a_crash(self):
        response = self.client.get("/busy/")
        self.assertEqual(response.status_code, 503)
        self.assertContains(response, "The system is busy", status_code=503)

    def test_api_paths_are_left_to_the_api_error_handler(self):
        with self.assertRaises(BusinessRuleViolation):
            self.client.get("/api/conflict/")
