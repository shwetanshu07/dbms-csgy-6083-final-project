"""PUB-01 to PUB-03: public pages against the real development seed (trip 101)."""

from django.contrib.auth import get_user_model

from accounts.roles import ACCOUNT_EMPLOYEE, OPERATIONS_MANAGER
from accounts.services import ensure_employee_groups
from core.db import execute, fetch_value

from .tests import SEED_TRIP, SeededTestCase

User = get_user_model()


class HomeAndCatalogTests(SeededTestCase):
    def test_home_shows_the_open_cruise(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Eastern Caribbean Escape")
        self.assertContains(response, f"/cruises/{SEED_TRIP}/")
        self.assertContains(response, "css/care.css")

    def test_catalog_pages_show_database_rows(self):
        expectations = {
            "/ports/": ("ports", 35),
            "/staterooms/": ("types", 7),
            "/onboard/dining/": ("restaurants", 9),
            "/onboard/packages/": ("packages", 5),
            "/onboard/activities/": ("activities", 13),
        }
        for url, (key, count) in expectations.items():
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertEqual(len(response.context[key]), count, url)

    def test_dining_shows_the_24_hour_cafe(self):
        self.assertContains(self.client.get("/onboard/dining/"), "Open 24 hours")

    def test_activity_age_limits_and_deck_directory(self):
        self.assertContains(self.client.get("/onboard/activities/"), "21+")
        decks = self.client.get("/onboard/decks/").context["decks"]
        self.assertTrue(decks)
        floors = [d["FLOOR_NO"] for d in decks]
        self.assertEqual(floors, sorted(floors))
        self.assertTrue(all(1 <= f <= 11 for f in floors))
        kinds = {item["KIND"] for d in decks for item in d["ITEMS"]}
        self.assertEqual(kinds, {"Staterooms", "Activity", "Restaurant"})

    def test_staff_are_sent_to_their_portal(self):
        groups = ensure_employee_groups()
        ops = User.objects.create_user(
            "ops_page_test", "opspage@example.test", "Sea-Breeze-2026!", account_type=ACCOUNT_EMPLOYEE
        )
        ops.groups.set([groups[OPERATIONS_MANAGER]])
        self.client.force_login(ops)
        for url in ("/", "/cruises/", f"/cruises/{SEED_TRIP}/", "/ports/"):
            self.assertEqual(self.client.get(url).status_code, 302, url)

    def test_no_private_data_on_public_pages(self):
        for url in ("/", "/cruises/", f"/cruises/{SEED_TRIP}/"):
            text = self.client.get(url).content.decode()
            for private in ("maya@", "BOOKED_BY", "PAYMENT_AMOUNT", "PASSENGER_ID"):
                self.assertNotIn(private, text, f"{private} leaked on {url}")


class CruiseSearchTests(SeededTestCase):
    def trips(self, **params):
        response = self.client.get("/cruises/", params)
        self.assertEqual(response.status_code, 200)
        return list(response.context["page"].object_list), response

    def test_no_filters_lists_the_cruise(self):
        trips, _ = self.trips()
        self.assertEqual([t["TRIP_ID"] for t in trips], [SEED_TRIP])
        self.assertEqual(trips[0]["AVAILABLE_ROOMS"], 27)

    def test_port_and_trip_type_filters(self):
        self.assertEqual(len(self.trips(from_port=1)[0]), 1)
        self.assertEqual(len(self.trips(to_port=1)[0]), 1)
        self.assertEqual(len(self.trips(visits=3)[0]), 1)
        self.assertEqual(len(self.trips(trip_type="round")[0]), 1)
        self.assertEqual(len(self.trips(trip_type="oneway")[0]), 0)

    def test_date_and_nights_filters(self):
        sail = fetch_value(
            "SELECT DATE(SAIL_DT) FROM GSC_V_TRIP_SUMMARY WHERE TRIP_ID = %s", [SEED_TRIP]
        )
        self.assertEqual(len(self.trips(sail_from=sail.isoformat(), sail_to=sail.isoformat())[0]), 1)
        self.assertEqual(len(self.trips(min_nights=8)[0]), 0)
        self.assertEqual(len(self.trips(min_nights=7, max_nights=7)[0]), 1)

    def test_fare_filter_counts_only_matching_rooms(self):
        cheapest = fetch_value(
            "SELECT MIN(PRICE) FROM GSC_TRIP_STATEROOM_PRICE WHERE TRIP_ID = %s", [SEED_TRIP]
        )
        trips, _ = self.trips(max_fare=str(cheapest))
        self.assertEqual(len(trips), 1)
        self.assertEqual(trips[0]["MIN_NIGHTLY_FARE"], cheapest)
        self.assertLess(trips[0]["AVAILABLE_ROOMS"], 27)
        self.assertEqual(len(self.trips(max_fare="1.00")[0]), 0)

    def test_room_filters_must_match_the_same_room(self):
        smallest_type, smallest_beds = execute_row(
            "SELECT STATEROOM_TYPE_ID, NUM_BED FROM GSC_STATEROOM_TYPE ORDER BY NUM_BED, STATEROOM_TYPE_ID LIMIT 1"
        )
        most_beds = fetch_value("SELECT MAX(NUM_BED) FROM GSC_STATEROOM_TYPE")
        self.assertLess(smallest_beds, most_beds)
        self.assertEqual(len(self.trips(room_type=smallest_type)[0]), 1)
        self.assertEqual(len(self.trips(beds=most_beds)[0]), 1)
        # Each filter alone matches some room, but no single room matches both.
        self.assertEqual(len(self.trips(room_type=smallest_type, beds=most_beds)[0]), 0)

    def test_bad_input_is_rejected_not_run(self):
        trips, response = self.trips(from_port="1 OR 1=1", beds=99, sort="TRIP_ID;DROP")
        self.assertEqual(len(trips), 1)  # invalid filters are ignored, not executed
        form = response.context["form"]
        self.assertIn("from_port", form.errors)
        self.assertIn("beds", form.errors)
        self.assertIn("sort", form.errors)

    def test_sold_out_cruise_is_listed_without_rooms(self):
        execute(
            "INSERT INTO GSC_TRIP (TRIP_ID, TRIP_NAME, TRIP_STATUS) VALUES (102, 'Fare-less test', 'OPEN')"
        )
        execute(
            "INSERT INTO GSC_TRIP_PORT_STOP (TRIP_ID, STOP_SEQ, PORT_ID, ARRIVAL_DT, DEPARTURE_DT) "
            "SELECT 102, STOP_SEQ, PORT_ID, DATE_ADD(ARRIVAL_DT, INTERVAL 30 DAY), "
            "DATE_ADD(DEPARTURE_DT, INTERVAL 30 DAY) FROM GSC_TRIP_PORT_STOP WHERE TRIP_ID = %s",
            [SEED_TRIP],
        )
        trips, response = self.trips()
        self.assertEqual({t["TRIP_ID"] for t in trips}, {SEED_TRIP, 102})
        self.assertContains(response, "Sold out")
        # With a room filter only cruises with a matching room remain.
        self.assertEqual([t["TRIP_ID"] for t in self.trips(beds=1)[0]], [SEED_TRIP])


def execute_row(sql, params=()):
    from core.db import fetch_one

    row = fetch_one(sql, params)
    return tuple(row.values())


class CruiseDetailTests(SeededTestCase):
    def test_itinerary_fares_and_available_rooms(self):
        response = self.client.get(f"/cruises/{SEED_TRIP}/")
        self.assertEqual(response.status_code, 200)
        trip = response.context["trip"]
        self.assertEqual(len(trip["STOPS"]), 4)
        self.assertContains(response, "Boarding from")
        self.assertContains(response, "Disembark by")
        rooms = response.context["rooms"]
        self.assertEqual(len(rooms), 27)  # Q1: offered rooms minus room 901
        self.assertNotIn(901, [r["ROOM_NO"] for r in rooms])
        fare = trip["FARES"][0]
        self.assertEqual(fare["TRIP_FARE"], fare["NIGHTLY_FARE"] * trip["NIGHTS"])

    def test_bed_filter_uses_q1_and_is_clamped(self):
        most_beds = fetch_value("SELECT MAX(NUM_BED) FROM GSC_STATEROOM_TYPE")
        rooms = self.client.get(f"/cruises/{SEED_TRIP}/?beds={most_beds}").context["rooms"]
        self.assertTrue(rooms)
        self.assertTrue(all(r["BEDS"] >= most_beds for r in rooms))
        self.assertEqual(self.client.get(f"/cruises/{SEED_TRIP}/?beds=99").context["beds"], 6)
        self.assertEqual(self.client.get(f"/cruises/{SEED_TRIP}/?beds=abc").context["beds"], 1)

    def test_guest_is_sent_to_login_and_back(self):
        response = self.client.get(f"/cruises/{SEED_TRIP}/")
        self.assertContains(response, "Sign in to book")
        # Signing in returns the guest straight into the booking wizard (CUS-03).
        self.assertContains(response, f"/accounts/login/?next=/my/book/{SEED_TRIP}/")

    def test_customer_sees_booking_status(self):
        maya = User.objects.get(username="maya")
        self.client.force_login(maya)
        response = self.client.get(f"/cruises/{SEED_TRIP}/")
        self.assertNotContains(response, "Sign in to book")
        if response.context["booking_open"]:
            self.assertContains(response, "Book this cruise")
        else:
            self.assertContains(response, "Online booking for this cruise opens soon")

    def test_draft_and_missing_cruises_are_not_public(self):
        self.assertEqual(self.client.get("/cruises/999999/").status_code, 404)
        # Only OPEN trips are public; every other status hides the detail page and the listing.
        for status in ("DRAFT", "CLOSED", "CANCELLED", "COMPLETED"):
            with self.subTest(status=status):
                execute("UPDATE GSC_TRIP SET TRIP_STATUS = %s WHERE TRIP_ID = %s", [status, SEED_TRIP])
                self.assertEqual(self.client.get(f"/cruises/{SEED_TRIP}/").status_code, 404)
                self.assertEqual(len(self.client.get("/cruises/").context["page"].object_list), 0)
