"""CUS-01: customer dashboard against the development seed (Maya owns reservation 101/1)."""

from django.contrib.auth import get_user_model

from accounts.roles import ACCOUNT_EMPLOYEE, FINANCE_EMPLOYEE
from accounts.services import ensure_employee_groups
from core.db import execute
from cruises.tests import SEED_TRIP, SeededTestCase

from .queries import reference

User = get_user_model()
URL = "/my/dashboard/"
SEED_REF = "CARE-0101-0001"


class DashboardTests(SeededTestCase):
    def setUp(self):
        super().setUp()
        self.maya = User.objects.get(username="maya")

    def test_reference_is_built_from_both_key_parts(self):
        self.assertEqual(reference(101, 3), "CARE-0101-0003")
        self.assertEqual(reference(123456, 12), "CARE-123456-0012")  # widens, never truncates

    def test_customer_sees_own_reservation_bill_and_counts(self):
        self.client.force_login(self.maya)
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "layouts/customer.html")

        [row] = response.context["upcoming"]
        self.assertEqual(row["REFERENCE"], SEED_REF)
        self.assertEqual(row["MEMBER_COUNT"], 3)
        self.assertEqual(str(row["TOTAL_DUE"]), "2460.00")
        self.assertEqual(str(row["BALANCE"]), "1960.00")
        self.assertEqual(response.context["next_sailing"]["TRIP_ID"], SEED_TRIP)
        self.assertEqual(str(response.context["outstanding"]), "1960.00")
        self.assertEqual(response.context["traveller_count"], 3)
        self.assertEqual(len(response.context["payments"]), 2)

        self.assertContains(response, SEED_REF)
        self.assertContains(response, "$1,960.00")
        self.assertContains(response, '<span class="tag warn">Partial</span>', html=True)
        self.assertContains(response, "Credit card")

    def test_new_customer_sees_empty_state_and_no_one_elses_data(self):
        other = User.objects.create_user("lena", "lena@example.test", "Sea-Breeze-2026!")
        self.client.force_login(other)
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["upcoming"], [])
        self.assertEqual(response.context["history"], [])
        self.assertEqual(response.context["payments"], [])
        self.assertEqual(response.context["traveller_count"], 0)
        self.assertContains(response, "You have no upcoming cruises.")
        self.assertNotContains(response, SEED_REF)
        self.assertNotContains(response, "1,960")

    def test_cancelled_and_past_reservations_move_to_history(self):
        execute(
            "INSERT INTO GSC_TRIP_GROUP "
            "(TRIP_ID, GROUP_NO, BOOKED_BY_USER_ID, BOOKING_STATUS, CREATED_AT, CANCELLED_AT) "
            "VALUES (%s, 2, %s, 'CANCELLED', UTC_TIMESTAMP(), UTC_TIMESTAMP())",
            [SEED_TRIP, self.maya.id],
        )
        self.client.force_login(self.maya)
        context = self.client.get(URL).context
        self.assertEqual([r["GROUP_NO"] for r in context["upcoming"]], [1])
        self.assertEqual([r["TIMEFRAME"] for r in context["history"]], ["CANCELLED"])

        execute("UPDATE GSC_TRIP SET TRIP_STATUS = 'COMPLETED' WHERE TRIP_ID = %s", [SEED_TRIP])
        context = self.client.get(URL).context
        self.assertEqual(context["upcoming"], [])
        self.assertEqual(str(context["outstanding"]), "0.00")  # nothing more can be collected
        self.assertEqual(
            sorted(r["TIMEFRAME"] for r in context["history"]), ["CANCELLED", "PAST"]
        )


class DashboardAccessTests(SeededTestCase):
    def test_guest_is_sent_to_login(self):
        for response in (self.client.get(URL), self.client.post(URL)):
            self.assertEqual(response.status_code, 302)
            self.assertIn(f"/accounts/login/?next={URL}", response["Location"])

    def test_staff_get_403(self):
        groups = ensure_employee_groups()
        finance = User.objects.create_user(
            "fin_dash", "findash@example.test", "Sea-Breeze-2026!", account_type=ACCOUNT_EMPLOYEE
        )
        finance.groups.set([groups[FINANCE_EMPLOYEE]])
        self.client.force_login(finance)
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.assertEqual(self.client.post(URL).status_code, 403)

    def test_customer_lands_on_dashboard_after_login(self):
        User.objects.create_user("lena", "lena@example.test", "Sea-Breeze-2026!")
        response = self.client.post(
            "/accounts/login/", {"login": "lena", "password": "Sea-Breeze-2026!"}
        )
        self.assertRedirects(response, URL, fetch_redirect_response=False)

    def test_dashboard_is_in_the_customer_menu(self):
        maya = User.objects.get(username="maya")
        self.client.force_login(maya)
        self.assertContains(
            self.client.get(URL), f'<a class="nav active" href="{URL}" aria-current="page">Dashboard</a>', html=True
        )
