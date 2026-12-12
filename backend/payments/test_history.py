"""Customer payment history page (roadmap PAY-02; docs/03 F3, F5, docs/05 T4).

Seed: Maya's reservation CARE-0101-0001 has two payments, $300.00 credit and $200.00 debit.
"""

import re

from django.contrib.auth import get_user_model

from bookings.test_booking import make_traveler
from core.db import execute, fetch_value
from cruises.tests import SEED_TRIP

from .queries import HISTORY_PAGE_SIZE
from .test_procedure import MAYA_GROUP, PaymentTestCase

User = get_user_model()
HISTORY = "/my/payments/"


def receipt_links(response) -> list[str]:
    return re.findall(r'href="/my/payments/(\d+)/"', response.content.decode())


class HistoryTests(PaymentTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.maya)

    def lena_two_reservations(self):
        """Lena's groups: A = her adult and baby (paid $100), B = another adult (paid $40)."""
        group_a = self.lena_group()
        leo = make_traveler(self.lena, "Leo", 45)
        group_b = self.book({leo: 903})["GROUP_NO"]
        self.pay(self.lena, "100.00", group=group_a)
        self.pay(self.lena, "40.00", group=group_b)
        return group_a, group_b

    def test_lists_own_payments_newest_first_with_total_and_links(self):
        newest = self.pay(self.maya, "75.00", method="DEBIT_CARD")["PAYMENT_ID"]
        response = self.client.get(HISTORY)
        self.assertContains(response, "Payment history")
        self.assertContains(response, "3 payments")
        self.assertContains(response, "total $575.00")
        self.assertContains(response, "CARE-0101-0001")
        self.assertContains(response, "Credit card")
        self.assertContains(response, '<span class="tag warn">Partial</span>', html=True)
        self.assertContains(response, f"/my/reservations/{SEED_TRIP}/{MAYA_GROUP}/")
        links = receipt_links(response)
        self.assertEqual(len(links), 3)
        self.assertEqual(int(links[0]), newest)

    def test_only_the_signed_in_customers_payments(self):
        group_a, _ = self.lena_two_reservations()
        maya_page = self.client.get(HISTORY)
        self.assertNotContains(maya_page, f"CARE-0101-{group_a:04d}")
        self.assertNotContains(maya_page, "$100.00")

        self.client.force_login(self.lena)
        lena_page = self.client.get(HISTORY)
        self.assertNotContains(lena_page, "CARE-0101-0001")
        self.assertContains(lena_page, "2 payments")
        # Maya's reservation is not one of Lena's choices, so it can't be used as a filter.
        probe = self.client.get(HISTORY, {"reservation": f"{SEED_TRIP}-{MAYA_GROUP}"})
        self.assertContains(probe, "Select a valid choice")
        self.assertNotContains(probe, "CARE-0101-0001")

    def test_filter_by_reservation(self):
        group_a, group_b = self.lena_two_reservations()
        self.client.force_login(self.lena)
        response = self.client.get(HISTORY, {"reservation": f"{SEED_TRIP}-{group_b}"})
        self.assertContains(response, "1 payment matching these filters")
        self.assertContains(response, "$40.00")
        self.assertNotContains(response, "$100.00")
        self.assertContains(response, "Clear")

    def test_filter_by_dates_includes_both_end_days(self):
        execute(
            "UPDATE GSC_PAYMENT SET PAYMENT_DATE = CASE PAYMENT_METHOD "
            "  WHEN 'CREDIT_CARD' THEN '2026-03-01 23:30:00' ELSE '2026-03-05 08:00:00' END "
            "WHERE TRIP_ID = %s AND GROUP_NO = %s",
            [SEED_TRIP, MAYA_GROUP],
        )
        march_first = self.client.get(HISTORY, {"date_from": "2026-03-01", "date_to": "2026-03-01"})
        self.assertContains(march_first, "1 payment matching")
        self.assertContains(march_first, "$300.00")
        from_second = self.client.get(HISTORY, {"date_from": "2026-03-02"})
        self.assertContains(from_second, "$200.00")
        self.assertNotContains(from_second, "$300.00")
        nothing = self.client.get(HISTORY, {"date_to": "2026-02-28"})
        self.assertContains(nothing, "No payments match these filters.")

    def test_bad_filters_are_explained_and_ignored(self):
        backwards = self.client.get(HISTORY, {"date_from": "2026-03-05", "date_to": "2026-03-01"})
        self.assertContains(backwards, "The start date must be on or before the end date.")
        self.assertContains(backwards, "2 payments")
        self.assertContains(self.client.get(HISTORY, {"date_from": "soon"}), "Enter a valid date.")

    def test_empty_state(self):
        newcomer = User.objects.create_user("nina", "nina@example.test", "Sea-Breeze-2026!", email_verified=True)
        self.client.force_login(newcomer)
        response = self.client.get(HISTORY)
        self.assertContains(response, "No payments yet.")
        self.assertContains(response, "/my/reservations/")

    def test_pages_of_25_and_totals_cover_every_page(self):
        for _ in range(HISTORY_PAGE_SIZE + 3):  # 28 more, 30 in all
            execute(
                "INSERT INTO GSC_PAYMENT (TRIP_ID, GROUP_NO, PAYMENT_DATE, PAYMENT_AMOUNT, PAYMENT_METHOD, REQUEST_KEY) "
                "VALUES (%s, %s, UTC_TIMESTAMP(), 1.00, 'CREDIT_CARD', UUID())",
                [SEED_TRIP, MAYA_GROUP],
            )
        first = self.client.get(HISTORY)
        self.assertEqual(len(receipt_links(first)), HISTORY_PAGE_SIZE)
        self.assertContains(first, "Page 1 of 2")
        self.assertContains(first, "30 payments")
        self.assertContains(first, "total $528.00")
        self.assertEqual(len(receipt_links(self.client.get(HISTORY, {"page": 2}))), 5)

    def test_menu_and_dashboard_link_to_the_history(self):
        self.assertContains(self.client.get("/my/dashboard/"), f'href="{HISTORY}"')
        menu = self.client.get(HISTORY)
        self.assertContains(menu, "Payment history")

    def test_guests_and_staff_are_refused(self):
        self.client.logout()
        response = self.client.get(HISTORY)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/?next=/my/payments/", response["Location"])
        for staff in (self.finance, self.ops, self.admin):
            self.client.force_login(staff)
            self.assertEqual(self.client.get(HISTORY).status_code, 403)
        self.assertEqual(fetch_value("SELECT COUNT(*) FROM GSC_PAYMENT"), 2)
