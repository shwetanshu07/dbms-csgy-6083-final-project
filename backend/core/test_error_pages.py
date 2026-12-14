"""What visitors see with DEBUG off (production and `make demo`; README "Run the site").

Django shows its own debug pages while DEBUG is on, so these tests switch it off and
check that the site's 404.html / 500.html are used, and that a crash's traceback is
still logged (config/settings.py LOGGING prints it in the server's terminal).
"""

from unittest import mock

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings

User = get_user_model()


@override_settings(DEBUG=False)
class ErrorPageTests(TestCase):
    def test_unknown_address_shows_the_site_404_page(self):
        response = self.client.get("/my/travellers/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "Page not found", status_code=404)
        self.assertContains(response, "Go to your home page", status_code=404)
        self.assertNotContains(response, "URLconf", status_code=404)  # no URL list leaked

    def test_404_keeps_the_signed_in_menu(self):
        user = User.objects.create_user("pat", "pat@example.test", "Sea-Breeze-2026!")
        self.client.force_login(user)
        response = self.client.get("/my/nowhere/")
        self.assertContains(response, "Page not found", status_code=404)
        self.assertContains(response, "My reservations", status_code=404)  # customer menu

    def test_crash_shows_friendly_500_and_logs_the_traceback(self):
        user = User.objects.create_user("pat", "pat@example.test", "Sea-Breeze-2026!")
        client = Client(raise_request_exception=False)
        client.force_login(user)
        with (
            mock.patch("bookings.queries.list_reservations", side_effect=RuntimeError("boom in test")),
            self.assertLogs("django.request", level="ERROR") as logs,
        ):
            response = client.get("/my/dashboard/")
        self.assertEqual(response.status_code, 500)
        self.assertContains(response, "Something went wrong", status_code=500)
        self.assertNotContains(response, "boom in test", status_code=500)  # details stay private
        self.assertIn("boom in test", "\n".join(logs.output))  # ...but reach the terminal
