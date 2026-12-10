"""Catalog/cruise queries and the public JSON API, against the real development seed.

The seed uses its own START TRANSACTION ... COMMIT, so these are TransactionTestCases that
load it fresh for each test and delete the domain rows afterwards.
"""

from io import StringIO

from django.core.management import call_command
from django.test import TransactionTestCase

from core.db import execute, fetch_value
from core.testing import delete_domain_rows

from . import queries

SEED_TRIP = 101


class SeededTestCase(TransactionTestCase):
    def setUp(self):
        call_command("create_demo_data", stdout=StringIO())
        call_command("load_seed", stdout=StringIO())

    def tearDown(self):
        delete_domain_rows()


class CatalogQueryTests(SeededTestCase):
    def test_catalogs_match_the_seed(self):
        self.assertEqual(len(queries.list_ports()), 35)
        types = queries.list_stateroom_types()
        self.assertEqual(len(types), 7)
        self.assertEqual(sum(t["ROOM_COUNT"] for t in types), 28)
        self.assertEqual(len(queries.list_restaurants_with_meals()), 9)

        packages = {p["PACKAGE_NAME"]: p for p in queries.list_packages()}
        self.assertEqual(len(packages), 5)
        with_restaurants = [name for name, p in packages.items() if p["RESTAURANTS"]]
        self.assertEqual(with_restaurants, ["Specialty Dining"])
        self.assertEqual(packages["Specialty Dining"]["RESTAURANTS"].count(","), 4)  # 5 restaurants


class CruiseQueryTests(SeededTestCase):
    def test_open_future_trip_with_availability(self):
        trips = queries.list_open_future_trips()
        self.assertEqual(len(trips), 1)
        trip = trips[0]
        self.assertEqual(trip["TRIP_ID"], SEED_TRIP)
        self.assertEqual(trip["NIGHTS"], 7)
        self.assertIs(trip["IS_ROUND_TRIP"], True)
        # 28 offered rooms, room 901 occupied by Maya's group.
        self.assertEqual(trip["AVAILABLE_ROOMS"], 27)
        self.assertEqual(
            trip["MIN_NIGHTLY_FARE"],
            fetch_value(
                "SELECT MIN(PRICE) FROM GSC_TRIP_STATEROOM_PRICE WHERE TRIP_ID = %s", [SEED_TRIP]
            ),
        )

    def test_trip_detail_itinerary_and_fares(self):
        trip = queries.get_public_trip(SEED_TRIP)
        self.assertEqual([s["STOP_SEQ"] for s in trip["STOPS"]], [1, 2, 3, 4])
        self.assertEqual(len(trip["FARES"]), 28)
        occupied_type = fetch_value(
            "SELECT st.TYPE_NAME FROM GSC_STATEROOM r "
            "JOIN GSC_STATEROOM_TYPE st ON st.STATEROOM_TYPE_ID = r.TYPE_ID WHERE r.STATEROOM_NO = 901"
        )
        rooms_of_that_kind = fetch_value(
            "SELECT COUNT(*) FROM GSC_STATEROOM r JOIN GSC_STATEROOM s901 ON s901.STATEROOM_NO = 901 "
            "WHERE r.TYPE_ID = s901.TYPE_ID AND r.SIDE_CODE = s901.SIDE_CODE"
        )
        fare = next(
            f for f in trip["FARES"] if f["TYPE_NAME"] == occupied_type and f["SIDE_CODE"] == "FWD"
        )
        self.assertEqual(fare["AVAILABLE_ROOMS"], rooms_of_that_kind - 1)

    def test_group_balance_matches_documented_bill(self):
        bill = queries.get_group_balance(SEED_TRIP, 1)
        self.assertEqual(str(bill["Room_Total"]), "1610.00")
        self.assertEqual(str(bill["Package_Total"]), "850.00")
        self.assertEqual(str(bill["Total_Due"]), "2460.00")
        self.assertEqual(str(bill["Paid"]), "500.00")
        self.assertEqual(str(bill["Outstanding_Balance"]), "1960.00")
        self.assertEqual(bill["Payment_Status"], "PARTIAL")
        self.assertIsNone(queries.get_group_balance(SEED_TRIP, 2))

    def test_draft_trips_are_never_public(self):
        execute("UPDATE GSC_TRIP SET TRIP_STATUS = 'DRAFT' WHERE TRIP_ID = %s", [SEED_TRIP])
        self.assertEqual(queries.list_open_future_trips(), [])
        self.assertIsNone(queries.get_public_trip(SEED_TRIP))


class PublicApiTests(SeededTestCase):
    def test_catalog_endpoints(self):
        for kind, count in [("ports", 35), ("staterooms", 7), ("packages", 5), ("dining", 9)]:
            response = self.client.get(f"/api/catalog/{kind}/", HTTP_ACCEPT="application/json")
            self.assertEqual(response.status_code, 200, kind)
            self.assertEqual(len(response.json()["results"]), count)
        response = self.client.get("/api/catalog/passengers/", HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "not_found")

    def test_cruise_list_and_detail(self):
        body = self.client.get("/api/cruises/", HTTP_ACCEPT="application/json").json()
        trip = body["results"][0]
        self.assertIsInstance(trip["MIN_NIGHTLY_FARE"], str)  # money as string, not float
        self.assertTrue(trip["SAIL_DT"].endswith("Z"))  # UTC
        detail = self.client.get(f"/api/cruises/{SEED_TRIP}/", HTTP_ACCEPT="application/json")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(len(detail.json()["STOPS"]), 4)
        missing = self.client.get("/api/cruises/999999/", HTTP_ACCEPT="application/json")
        self.assertEqual(missing.status_code, 404)

    def test_no_private_data_is_exposed(self):
        for url in ["/api/cruises/", f"/api/cruises/{SEED_TRIP}/"]:
            text = self.client.get(url, HTTP_ACCEPT="application/json").content.decode()
            for private in ["BOOKED_BY_USER_ID", "PASSENGER", "PAYMENT", "Maya", "maya@"]:
                self.assertNotIn(private, text, f"{private} leaked from {url}")

    def test_invalid_sort_is_rejected(self):
        response = self.client.get("/api/cruises/?sort=TRIP_ID;DROP", HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "invalid_sort")

    def test_endpoints_are_read_only(self):
        response = self.client.post("/api/cruises/", {}, HTTP_ACCEPT="application/json")
        self.assertIn(response.status_code, (403, 405))
