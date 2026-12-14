"""Operational reports Q1-Q4 and the admin Business analytics page (ANA-01 Q1-Q4, ANA-02;
docs/04 O2, docs/03 F7-F8).

Seed: one published cruise (101, 28 offered rooms) with Maya's reservation: Maya, Daniel and
Lily (3) in room 901 (2 beds); Maya bought packages 1 (per night) and 3 (per cruise),
Daniel package 5 (per night).
"""

from bookings import booking
from bookings.test_wizard import BAR, DINING, INTERNET, WATER
from core.db import execute, fetch_value, insert
from cruises import queries
from cruises.tests import SEED_TRIP
from payments import analytics
from payments.test_procedure import PaymentTestCase

ANALYTICS = "/staff/admin/analytics/"


def q1_rooms(trip_id, min_beds):
    return [r["Room_No"] for r in analytics.run("Q1_AVAILABLE_ROOMS", {"trip_id": trip_id, "min_beds": min_beds})]


def passenger(first_name):
    return fetch_value("SELECT PASSENGER_ID FROM GSC_PASSENGER WHERE FIRST_NAME = %s", [first_name])


def past_trip(name, members, status="COMPLETED", booking_status="RESERVED", packages=()):
    """A finished cruise with one group of ``members``; ``packages``: [(passenger_id, package_id)]."""
    trip_id = insert("INSERT INTO GSC_TRIP (TRIP_NAME, TRIP_STATUS) VALUES (%s, %s)", [name, status])
    canceled = booking_status == "CANCELLED"
    execute(
        "INSERT INTO GSC_TRIP_GROUP (TRIP_ID, GROUP_NO, BOOKING_STATUS, CREATED_AT, CANCELLED_AT) "
        "VALUES (%s, 1, %s, '2025-01-01 00:00:00', %s)",
        [trip_id, booking_status, "2025-01-02 00:00:00" if canceled else None],
    )
    for pid in members:
        execute("INSERT INTO GSC_GROUP_MEMBER (TRIP_ID, PASSENGER_ID, GROUP_NO) VALUES (%s, %s, 1)", [trip_id, pid])
    for pid, package_id in packages:
        execute("INSERT INTO GSC_PASSENGER_PKG (TRIP_ID, PASSENGER_ID, PACKAGE_ID) VALUES (%s, %s, %s)",
                [trip_id, pid, package_id])
    return trip_id


class Q1Tests(PaymentTestCase):
    def test_same_rooms_as_the_booking_query(self):
        booking.cancel_booking(self.lena.id, SEED_TRIP, self.lena_group())  # 902 is free again
        self.book({self.adult: 903})  # takes room 903
        for guests in (1, 4):
            expected = [r["ROOM_NO"] for r in queries.list_available_rooms(SEED_TRIP, guests)]
            self.assertEqual(q1_rooms(SEED_TRIP, guests), expected)
        self.assertNotIn(901, q1_rooms(SEED_TRIP, 1))
        self.assertIn(902, q1_rooms(SEED_TRIP, 1))
        self.assertNotIn(903, q1_rooms(SEED_TRIP, 1))

    def test_nothing_on_a_cruise_not_on_sale(self):
        for status in ("DRAFT", "CLOSED"):
            execute("UPDATE GSC_TRIP SET TRIP_STATUS = %s WHERE TRIP_ID = %s", [status, SEED_TRIP])
            self.assertEqual(q1_rooms(SEED_TRIP, 1), [], status)


class Q2Tests(PaymentTestCase):
    def test_two_completed_cruises_make_a_repeat_guest(self):
        maya, daniel, lily = passenger("Maya"), passenger("Daniel"), passenger("Lily")
        past_trip("Past A", [maya, daniel, lily])
        past_trip("Past B", [maya])
        past_trip("Past C", [daniel], booking_status="CANCELLED")  # canceled: not counted
        past_trip("Past D", [lily], status="CLOSED")  # not completed: not counted
        rows = analytics.run("Q2_REPEAT_GUESTS")
        self.assertEqual([(r["Passenger_ID"], r["Completed_Trips"]) for r in rows], [(maya, 2)])
        self.assertEqual(rows[0]["Passenger"], "Maya Chen")


class Q3Tests(PaymentTestCase):
    def test_guests_under_five_do_not_use_a_bed(self):
        rows = analytics.run("Q3_BED_UTILIZATION", {"trip_id": SEED_TRIP})
        self.assertEqual(len(rows), 28)
        first = rows[0]
        self.assertEqual((first["Room_No"], first["Beds"], first["Used_Beds"], str(first["Utilization_Pct"])),
                         (901, 2, 2, "100.00"))  # Maya and Daniel; Lily (3) does not count
        self.assertEqual({r["Used_Beds"] for r in rows[1:]}, {0})

    def test_nothing_for_a_draft(self):
        execute("UPDATE GSC_TRIP SET TRIP_STATUS = 'DRAFT' WHERE TRIP_ID = %s", [SEED_TRIP])
        self.assertEqual(analytics.run("Q3_BED_UTILIZATION", {"trip_id": SEED_TRIP}), [])


class Q4Tests(PaymentTestCase):
    def test_both_package_types_on_the_same_cruise(self):
        daniel = passenger("Daniel")
        past_trip("Past A", [daniel], packages=[(daniel, 3)])  # per cruise here, per night only on 101
        rows = analytics.run("Q4_PACKAGE_CROSS_SELL")
        self.assertEqual([(r["Passenger"], r["Trip_ID"], r["Cruise"]) for r in rows],
                         [("Maya Chen", SEED_TRIP, "Eastern Caribbean Escape")])

    def test_package_sales_list_every_package(self):
        self.assertEqual({r["Package_ID"]: r["Sold"] for r in analytics.run("OPS_PACKAGE_SALES")},
                         {WATER: 1, BAR: 0, INTERNET: 1, 4: 0, DINING: 1})
        group = self.lena_group([(self.adult, WATER), (self.adult, INTERNET)])
        rows = analytics.run("OPS_PACKAGE_SALES")
        self.assertEqual([(r["Package_ID"], r["Sold"]) for r in rows[:2]], [(WATER, 2), (INTERNET, 2)])
        booking.cancel_booking(self.lena.id, SEED_TRIP, group)  # canceled: no longer counted
        self.assertEqual(sum(r["Sold"] for r in analytics.run("OPS_PACKAGE_SALES")), 3)


class BusinessAnalyticsPageTests(PaymentTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def test_page_shows_results_not_sql(self):
        page = self.client.get(ANALYTICS)
        for label in ("Rooms booked by cruise", "Package sales", "Bed use by room type", "Rooms still available",
                      "Repeat guests", "Maya Chen", "2 of 92 beds used"):
            self.assertContains(page, label)
        for internal in ("SELECT", "SET @", "Business question", "Q1", "Q2", "Q3", "Q4", "GSC_", "NULL", "name:"):
            self.assertNotContains(page, internal)
        self.assertNotContains(page, "style=")  # docs/07: no inline styles
        self.assertContains(page, 'href="/staff/finance/analytics/"')
        self.assertContains(page, f'href="/staff/trips/{SEED_TRIP}/"')
        self.assertContains(page, "js/business_analytics.js")
        self.assertContains(page, "js/vendor/chart.umd.min.js")

    def test_chart_data(self):
        charts = self.client.get(ANALYTICS).context["charts"]
        self.assertEqual(charts["occupancy"]["labels"][0].split(" · ")[0], "Eastern Caribbean Escape")
        self.assertEqual((charts["occupancy"]["booked"][0], charts["occupancy"]["free"][0]), (1, 27))
        self.assertEqual(len(charts["packages"]["labels"]), 5)
        self.assertEqual(sum(charts["packages"]["sold"]), 3)
        self.assertEqual(sum(charts["beds"]["used"]), 2)
        self.assertEqual(sum(charts["beds"]["used"]) + sum(charts["beds"]["empty"]), 92)
        for name in ("occupancy", "packages", "beds"):
            self.assertContains(self.client.get(ANALYTICS), f'data-chart="{name}"')

    def test_guests_filter_narrows_rooms_and_keeps_the_cruise(self):
        everyone = self.client.get(ANALYTICS, {"trip": SEED_TRIP}).context
        four = self.client.get(ANALYTICS, {"trip": SEED_TRIP, "guests": 4})
        self.assertEqual(four.context["rooms_left_count"], len(queries.list_available_rooms(SEED_TRIP, 4)))
        self.assertLess(four.context["rooms_left_count"], everyone["rooms_left_count"])
        self.assertEqual(everyone["rooms_left_count"], 27)
        self.assertTrue(all(r["beds"] >= 4 for r in four.context["rooms_left"]))
        self.assertContains(four, f'<input type="hidden" name="trip" value="{SEED_TRIP}">', html=True)
        self.assertContains(four, '<input type="hidden" name="guests" value="4">', html=True)
        self.assertContains(four, '<option value="4" selected>4 guests</option>', html=True)

    def test_cruise_filter_changes_the_cruise_figures(self):
        other = insert("INSERT INTO GSC_TRIP (TRIP_NAME, TRIP_STATUS) VALUES ('Draft run', 'DRAFT')")
        page = self.client.get(ANALYTICS, {"trip": other})  # drafts are not offered
        self.assertContains(page, "That cruise isn't available.")
        self.assertEqual(page.context["sailing"]["TRIP_ID"], SEED_TRIP)
        execute("UPDATE GSC_TRIP SET TRIP_STATUS = 'CLOSED' WHERE TRIP_ID = %s", [SEED_TRIP])
        closed = self.client.get(ANALYTICS, {"trip": SEED_TRIP, "guests": 2})
        self.assertFalse(closed.context["on_sale"])
        self.assertContains(closed, "Not on sale.")
        self.assertEqual(closed.context["beds_used"], 2)  # bed use still shown for a closed cruise

    def test_bad_inputs_are_explained_and_ignored(self):
        page = self.client.get(ANALYTICS, {"trip": "101 OR 1=1", "guests": 3})
        self.assertContains(page, "That cruise isn't available.")
        self.assertEqual((page.context["trip_id"], page.context["guests"]), (None, 3))
        page = self.client.get(ANALYTICS, {"trip": SEED_TRIP, "guests": 9})
        self.assertContains(page, "Choose 1 to 6 guests.")
        self.assertEqual((page.context["trip_id"], page.context["guests"]), (SEED_TRIP, None))
        self.assertEqual(page.context["rooms_left_count"], 27)

    def test_empty_states(self):
        execute("DELETE FROM GSC_PASSENGER_PKG")
        execute("UPDATE GSC_TRIP SET TRIP_STATUS = 'CLOSED' WHERE TRIP_ID = %s", [SEED_TRIP])
        page = self.client.get(ANALYTICS)
        self.assertContains(page, "No packages sold.")
        self.assertContains(page, "No repeat guests yet.")
        self.assertContains(page, "No guests with both package types.")
        self.assertNotContains(page, 'data-chart-expand="packages"')
        execute("UPDATE GSC_TRIP SET TRIP_STATUS = 'DRAFT' WHERE TRIP_ID = %s", [SEED_TRIP])
        page = self.client.get(ANALYTICS)
        self.assertContains(page, "No upcoming sailings.")
        self.assertContains(page, "No published cruises.")

    def test_admin_only(self):
        self.assertEqual(self.client.get(ANALYTICS).status_code, 200)
        for user in (self.ops, self.finance, self.maya):
            self.client.force_login(user)
            self.assertEqual(self.client.get(ANALYTICS).status_code, 403)
        self.client.logout()
        self.assertIn("/accounts/login/?next=", self.client.get(ANALYTICS)["Location"])

    def test_admin_menu_links_to_business_analytics(self):
        page = self.client.get("/staff/admin/")
        self.assertContains(page, f'href="{ANALYTICS}"')
        self.assertContains(page, "Business analytics")
