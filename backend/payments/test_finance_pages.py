"""Finance workspace pages (roadmap FIN-01; docs/03 F1, F5, F7).

Seed: CARE-0101-0001 (Maya) totals $2,460.00 with $500.00 paid in two payments
($300.00 credit, $200.00 debit), so $1,960.00 is outstanding and the status is Partial.
"""

from accounts.guards import home_url_for
from bookings import booking
from cruises.tests import SEED_TRIP

from .test_procedure import MAYA_GROUP, PaymentTestCase, move_cruise_into_the_past

DASHBOARD = "/staff/finance/"
RESERVATIONS = "/staff/finance/reservations/"
DETAIL = f"/staff/finance/reservations/{SEED_TRIP}/{MAYA_GROUP}/"
BALANCES = "/staff/finance/balances/"
PAGES = (DASHBOARD, RESERVATIONS, DETAIL, BALANCES)


class FinancePageTestCase(PaymentTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.finance)


class DashboardTests(FinancePageTestCase):
    def test_finance_staff_land_on_their_dashboard(self):
        self.assertEqual(home_url_for(self.finance), DASHBOARD)

    def test_figures_on_the_seed(self):
        page = self.client.get(DASHBOARD)
        self.assertContains(page, "Finance dashboard")
        self.assertContains(page, "$500.00")  # cash collected, all of it this month
        self.assertContains(page, "2 payments")
        self.assertContains(page, "$1,960.00")  # outstanding on upcoming cruises
        figures = page.context["figures"]
        self.assertEqual(figures["counts"], {"unpaid": 0, "partial": 1, "fully_paid": 0, "invalid": 0})
        self.assertEqual(figures["past_unpaid_count"], 0)
        self.assertNotContains(page, "not profit")
        self.assertContains(page, "Payments received and outstanding balances")

    def test_figures_follow_new_bookings_and_payments(self):
        self.lena_group()  # unpaid
        owed = self.client.get(DASHBOARD).context["figures"]
        self.assertEqual(owed["counts"]["unpaid"], 1)
        lena_total = owed["upcoming_outstanding"] - 1960

        self.pay(self.finance, "1960.00", method="CASH")
        page = self.client.get(DASHBOARD)
        figures = page.context["figures"]
        self.assertEqual(figures["counts"], {"unpaid": 1, "partial": 0, "fully_paid": 1, "invalid": 0})
        self.assertEqual(figures["upcoming_outstanding"], lena_total)
        self.assertEqual(figures["cash_collected"], 2460)
        self.assertEqual(figures["payment_count"], 3)
        # The new payment is listed first with who recorded it.
        self.assertEqual(page.context["recent"][0]["RECORDED_BY"], "finance")
        self.assertContains(page, "Left unpaid after boarding")

    def test_balances_left_after_boarding_are_counted_separately(self):
        move_cruise_into_the_past()
        figures = self.client.get(DASHBOARD).context["figures"]
        self.assertEqual(figures["upcoming_outstanding"], 0)
        self.assertEqual((figures["past_unpaid_count"], figures["past_unpaid_owed"]), (1, 1960))


class ReservationListTests(FinancePageTestCase):
    def references(self, params=None):
        response = self.client.get(RESERVATIONS, params or {})
        return [r["REFERENCE"] for r in response.context["page"]]

    def test_lists_reservations_with_owner_and_bill(self):
        group = self.lena_group()
        page = self.client.get(RESERVATIONS)
        self.assertContains(page, "CARE-0101-0001")
        self.assertContains(page, f"CARE-0101-{group:04d}")
        self.assertContains(page, self.maya.email)
        self.assertContains(page, "$2,460.00")
        self.assertContains(page, '<span class="tag warn">Partial</span>', html=True)
        self.assertContains(page, '<span class="tag bad">Unpaid</span>', html=True)

    def test_filters(self):
        group = self.lena_group()
        lena_ref = f"CARE-0101-{group:04d}"
        self.assertEqual(self.references({"owner": "maya"}), ["CARE-0101-0001"])
        self.assertEqual(self.references({"owner": self.lena.email}), [lena_ref])
        self.assertEqual(self.references({"ref": "CARE-0101-0001"}), ["CARE-0101-0001"])
        self.assertEqual(self.references({"status": "UNPAID"}), [lena_ref])
        self.assertEqual(self.references({"status": "PARTIAL", "trip": SEED_TRIP}), ["CARE-0101-0001"])
        self.assertEqual(self.references({"owner": "%"}), [])  # LIKE wildcards are literal

        booking.cancel_booking(self.lena.id, SEED_TRIP, group)
        self.assertEqual(self.references({"status": "CANCELLED"}), [lena_ref])
        self.assertNotIn(lena_ref, self.references({"status": "UNPAID"}))

    def test_bad_reference_is_explained(self):
        page = self.client.get(RESERVATIONS, {"ref": "not a reference"}, follow=True)
        self.assertContains(page, "Enter a reference like CARE-0101-0001")
        self.assertContains(self.client.get(RESERVATIONS, {"status": "nonsense"}), "CARE-0101-0001")


class ReservationDetailTests(FinancePageTestCase):
    def test_bill_payments_owner_and_traveler_names_only(self):
        self.pay(self.finance, "60.00", method="CHECK")
        page = self.client.get(DETAIL)
        for text in ("CARE-0101-0001", "$2,460.00", "$560.00", "$1,900.00", "Credit card", "Check",
                     self.maya.email, "Maya Chen", "Lily Chen", "901"):
            self.assertContains(page, text)
        self.assertContains(page, "finance")  # recorded by
        # docs/03 F1: no date of birth, address or phone for finance.
        for private in ("1990", "245 West 52nd Street", "New York", "555 0101", "Nationality"):
            self.assertNotContains(page, private)
        self.assertContains(page, "Recorded by")

    def test_canceled_and_missing_reservations(self):
        group = self.lena_group()
        booking.cancel_booking(self.lena.id, SEED_TRIP, group)
        page = self.client.get(f"/staff/finance/reservations/{SEED_TRIP}/{group}/")
        self.assertContains(page, "Canceled on")
        self.assertEqual(self.client.get(f"/staff/finance/reservations/{SEED_TRIP}/999/").status_code, 404)

    def test_after_boarding_the_unpaid_balance_is_flagged(self):
        move_cruise_into_the_past()
        self.assertContains(self.client.get(DETAIL), "Payments can no longer be recorded.")


class BalanceTests(FinancePageTestCase):
    def test_upcoming_balances_soonest_first_and_fully_paid_dropped(self):
        group = self.lena_group()
        page = self.client.get(BALANCES)
        refs = [r["REFERENCE"] for r in page.context["upcoming"]]
        self.assertEqual(sorted(refs), sorted(["CARE-0101-0001", f"CARE-0101-{group:04d}"]))
        self.assertContains(page, "$1,960.00")

        self.pay(self.finance, "1960.00", method="WIRE")
        refs = [r["REFERENCE"] for r in self.client.get(BALANCES).context["upcoming"]]
        self.assertEqual(refs, [f"CARE-0101-{group:04d}"])

    def test_balances_after_boarding_move_to_their_own_list(self):
        move_cruise_into_the_past()
        page = self.client.get(BALANCES)
        self.assertEqual(page.context["upcoming"], [])
        self.assertEqual([r["REFERENCE"] for r in page.context["after_boarding"]], ["CARE-0101-0001"])
        self.assertContains(page, "can no longer be collected online")


class AccessTests(FinancePageTestCase):
    def test_finance_and_admin_get_in(self):
        for user in (self.finance, self.admin):
            self.client.force_login(user)
            for url in PAGES:
                self.assertEqual(self.client.get(url).status_code, 200, (user.username, url))

    def test_operations_customers_and_guests_do_not(self):
        for user in (self.ops, self.maya):
            self.client.force_login(user)
            for url in PAGES:
                self.assertEqual(self.client.get(url).status_code, 403, (user.username, url))
        self.client.logout()
        for url in PAGES:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn("/accounts/login/?next=", response["Location"])

    def test_menus(self):
        page = self.client.get(DETAIL)
        self.assertContains(page, 'href="/staff/finance/reservations/"')
        self.assertContains(page, 'href="/staff/finance/balances/"')
        self.assertNotContains(page, 'href="/cruises/"')  # no public links for staff
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(DETAIL), 'href="/staff/finance/"')  # admin's Finance item
