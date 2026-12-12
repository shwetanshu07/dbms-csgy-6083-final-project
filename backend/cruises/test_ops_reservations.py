"""OPS-05: room inventory, reservations and the passenger manifest, on real MySQL.

Seed: cruise 101 (OPEN, 28 rooms offered) has reservation CARE-0101-0001: Maya, Daniel
and Lily Chen (Lily is 3 at sailing) in room 901, partly paid, with three packages.
"""

from core.db import execute, fetch_value

from .test_trips import MIAMI, NASSAU, TripTestCase, at
from .tests import SEED_TRIP

REF = "CARE-0101-0001"
PAGES = (
    "/staff/inventory/",
    "/staff/reservations/",
    f"/staff/reservations/{SEED_TRIP}/1/",
    "/staff/manifest/",
)


def pay_in_full():
    due = fetch_value("SELECT Outstanding_Balance FROM GSC_V_GROUP_BALANCE WHERE TRIP_ID = %s AND GROUP_NO = 1", [SEED_TRIP])
    execute(
        "INSERT INTO GSC_PAYMENT (TRIP_ID, GROUP_NO, PAYMENT_DATE, PAYMENT_AMOUNT, PAYMENT_METHOD, REQUEST_KEY) "
        "VALUES (%s, 1, UTC_TIMESTAMP(), %s, 'CASH', UUID())",
        [SEED_TRIP, due],
    )


def add_canceled_group():
    execute(
        "INSERT INTO GSC_TRIP_GROUP (TRIP_ID, GROUP_NO, BOOKED_BY_USER_ID, BOOKING_STATUS, CREATED_AT, CANCELLED_AT) "
        "SELECT %s, 2, BOOKED_BY_USER_ID, 'CANCELLED', CREATED_AT, UTC_TIMESTAMP() FROM GSC_TRIP_GROUP "
        "WHERE TRIP_ID = %s AND GROUP_NO = 1",
        [SEED_TRIP, SEED_TRIP],
    )


class AccessTests(TripTestCase):
    def test_operations_and_admin_only(self):
        for username, status in (("ops", 200), ("admin", 200), ("finance", 403), ("maya", 403)):
            client = self.client_for(username)
            for url in PAGES:
                self.assertEqual(client.get(url).status_code, status, f"{username} {url}")
        for url in PAGES:
            self.assertEqual(self.client_for(None).get(url).status_code, 302, url)

    def test_menu_links_appear(self):
        page = self.client.get("/staff/operations/")
        for url in ("/staff/inventory/", "/staff/reservations/", "/staff/manifest/"):
            self.assertContains(page, f'href="{url}"')

    def test_no_money_on_any_page(self):
        for url in PAGES:
            response = self.client.get(url)
            self.assertNotContains(response, "$", msg_prefix=url)
            self.assertNotContains(response, "Balance", msg_prefix=url)


class InventoryTests(TripTestCase):
    def test_seed_cruise(self):
        response = self.client.get("/staff/inventory/")
        self.assertEqual(response.context["sailing"]["TRIP_ID"], SEED_TRIP)
        summary = response.context["summary"]
        beds = fetch_value("SELECT SUM(rt.NUM_BED) FROM GSC_STATEROOM r JOIN GSC_STATEROOM_TYPE rt ON rt.STATEROOM_TYPE_ID = r.TYPE_ID")
        self.assertEqual(
            (summary["rooms"], summary["offered"], summary["occupied"], summary["available"], summary["used"], summary["beds"]),
            (28, 28, 1, 27, 2, beds),  # Lily (3) does not use a paying bed
        )
        self.assertEqual(summary["occupancy"], round(100 / 28))
        room = next(r for r in response.context["rooms"] if r["STATEROOM_NO"] == 901)
        self.assertEqual((room["STATE"], room["REFERENCE"], room["GUESTS"], room["USED_BEDS"]), ("OCCUPIED", REF, 3, 2))

    def test_state_filter_and_unoffered_rooms(self):
        occupied = self.client.get("/staff/inventory/", {"trip": SEED_TRIP, "state": "OCCUPIED"}).context["rooms"]
        self.assertEqual([r["STATEROOM_NO"] for r in occupied], [901])
        execute("DELETE FROM GSC_TRIP_STATEROOM_PRICE WHERE TRIP_ID = %s AND TYPE_ID = 7 AND SIDE_CODE = 'STBD'", [SEED_TRIP])
        response = self.client.get("/staff/inventory/", {"trip": SEED_TRIP, "state": "NOT_OFFERED"})
        self.assertEqual(len(response.context["rooms"]), 1)
        self.assertEqual(response.context["summary"]["offered"], 27)

    def test_unknown_or_draft_cruise_is_404(self):
        self.assertEqual(self.client.get("/staff/inventory/", {"trip": "99999"}).status_code, 404)
        self.assertEqual(self.client.get("/staff/inventory/", {"trip": "abc"}).status_code, 404)
        draft = self.draft()
        self.assertEqual(self.client.get("/staff/inventory/", {"trip": draft}).status_code, 404)


class ReservationTests(TripTestCase):
    def test_list_shows_travelers_rooms_and_clearance(self):
        response = self.client.get("/staff/reservations/")
        self.assertContains(response, REF)
        self.assertContains(response, "Daniel Chen, Lily Chen, Maya Chen")
        self.assertContains(response, "901")
        self.assertContains(response, "Not cleared")
        pay_in_full()
        self.assertContains(self.client.get("/staff/reservations/"), "Cleared")

    def test_reference_and_status_filters(self):
        add_canceled_group()
        for ref in ("care-0101-0001", "CARE-101-1", "101-1"):
            rows = self.client.get("/staff/reservations/", {"ref": ref}).context["page"]
            self.assertEqual([r["REFERENCE"] for r in rows], [REF], ref)
        rows = self.client.get("/staff/reservations/", {"ref": "101"}).context["page"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(self.client.get("/staff/reservations/", {"ref": "CARE-0102-0001"}).context["page"]), 0)
        response = self.client.get("/staff/reservations/", {"ref": "' OR 1=1 --"})
        self.assertContains(response, "Enter a reference like")
        canceled = self.client.get("/staff/reservations/", {"status": "CANCELLED"}).context["page"]
        self.assertEqual([(r["REFERENCE"], r["CLEARANCE"]) for r in canceled], [("CARE-0101-0002", None)])
        active = self.client.get("/staff/reservations/", {"status": "RESERVED", "trip": SEED_TRIP}).context["page"]
        self.assertEqual([r["REFERENCE"] for r in active], [REF])

    def test_detail(self):
        response = self.client.get(f"/staff/reservations/{SEED_TRIP}/1/")
        members = {m["NAME"]: m for m in response.context["members"]}
        self.assertEqual(set(members), {"Maya Chen", "Daniel Chen", "Lily Chen"})
        self.assertEqual(members["Lily Chen"]["AGE"], 3)
        self.assertEqual(members["Maya Chen"]["ROOM_NO"], 901)
        packages = fetch_value(
            "SELECT GROUP_CONCAT(k.PACKAGE_NAME ORDER BY k.PACKAGE_ID SEPARATOR ', ') FROM GSC_PASSENGER_PKG pp "
            "JOIN GSC_PKG k ON k.PACKAGE_ID = pp.PACKAGE_ID WHERE pp.TRIP_ID = %s AND pp.PASSENGER_ID = 1",
            [SEED_TRIP],
        )
        self.assertEqual(members["Maya Chen"]["PACKAGES"], packages)
        self.assertContains(response, "Under 5")
        self.assertContains(response, "Not cleared")
        self.assertEqual(self.client.get(f"/staff/reservations/{SEED_TRIP}/99/").status_code, 404)

    def test_canceled_reservation_detail(self):
        add_canceled_group()
        response = self.client.get(f"/staff/reservations/{SEED_TRIP}/2/")
        self.assertContains(response, "was canceled")
        self.assertEqual(response.context["members"], [])


class ManifestTests(TripTestCase):
    def test_one_row_per_traveler(self):
        add_canceled_group()
        response = self.client.get("/staff/manifest/")
        rows = list(response.context["page"])
        self.assertEqual(len(rows), 3)
        self.assertEqual({r["REFERENCE"] for r in rows}, {REF})
        self.assertEqual((response.context["reservations"], response.context["cleared"], response.context["under_five"]), (1, 0, 1))
        self.assertContains(response, "Not cleared")
        pay_in_full()
        response = self.client.get("/staff/manifest/", {"trip": SEED_TRIP})
        self.assertEqual(response.context["cleared"], 1)
        self.assertContains(response, "Cleared")

    def test_other_cruise_without_travelers(self):
        trip_id = self.draft("Empty sailing", stops=[(MIAMI, at(800, 10), at(800, 16)), (NASSAU, at(802, 8), at(802, 12))])
        execute("UPDATE GSC_TRIP SET TRIP_STATUS = 'OPEN' WHERE TRIP_ID = %s", [trip_id])
        response = self.client.get("/staff/manifest/", {"trip": trip_id})
        self.assertContains(response, "No travelers are booked")
        self.assertEqual(self.client.get("/staff/manifest/", {"trip": 99999}).status_code, 404)
