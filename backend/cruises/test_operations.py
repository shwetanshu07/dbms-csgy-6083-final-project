"""OPS-01: operations dashboard, port management and catalog metadata, on real MySQL.

Seed: 35 ports (Miami, port 1, is on cruise 101's itinerary), 9 restaurants, 13 activities,
and the demo accounts ops (Operations Manager), finance, admin and maya.
"""

import json

from django.contrib.auth import get_user_model
from django.test import Client

from core.db import fetch_all, fetch_one, fetch_value
from core.errors import Conflict

from . import catalog_admin
from .tests import SEED_TRIP, SeededTestCase

User = get_user_model()

MIAMI = 1  # on cruise 101's itinerary
NEW_PORT = {
    "port_name": "Test Harbor",
    "street_address": "1 Pier Road",
    "city": "Testville",
    "state": "Florida",
    "postal_code": "32920",
    "country": "US",
    "nearest_airport": "Orlando International",
    "parking_spots": "1200",
}


def last_audit(action):
    row = fetch_one(
        "SELECT ACTOR_USER_ID, ENTITY_TYPE, ENTITY_KEY, OLD_VALUES, NEW_VALUES FROM GSC_AUDIT_LOG "
        "WHERE ACTION_TYPE = %s ORDER BY AUDIT_ID DESC LIMIT 1",
        [action],
    )
    if row:
        for key in ("OLD_VALUES", "NEW_VALUES"):
            row[key] = json.loads(row[key]) if row[key] else None
    return row


def audit_count():
    return fetch_value("SELECT COUNT(*) FROM GSC_AUDIT_LOG")


class OperationsTestCase(SeededTestCase):
    def setUp(self):
        super().setUp()
        self.ops = User.objects.get(username="ops")
        self.client.force_login(self.ops)

    def client_for(self, username):
        client = Client()
        if username:
            client.force_login(User.objects.get(username=username))
        return client


class AccessTests(OperationsTestCase):
    PAGES = (
        "/staff/operations/",
        "/staff/ports/",
        "/staff/ports/add/",
        f"/staff/ports/{MIAMI}/edit/",
        "/staff/catalogs/",
        "/staff/catalogs/dining/1/edit/",
        "/staff/catalogs/activities/1/edit/",
    )

    def test_operations_and_admin_get_every_page(self):
        for username in ("ops", "admin"):
            client = self.client_for(username)
            for url in self.PAGES:
                self.assertEqual(client.get(url).status_code, 200, f"{username} {url}")

    def test_other_roles_are_refused_and_guests_sent_to_login(self):
        for username in ("finance", "maya"):
            client = self.client_for(username)
            for url in self.PAGES:
                self.assertEqual(client.get(url).status_code, 403, f"{username} {url}")
            self.assertEqual(client.post(f"/staff/ports/{MIAMI}/delete/").status_code, 403)
        guest = self.client_for(None)
        for url in self.PAGES:
            response = guest.get(url)
            self.assertEqual(response.status_code, 302, url)
            self.assertIn("/accounts/login/?next=", response["Location"])

    def test_ops_lands_on_dashboard_and_sidebar_has_no_public_links(self):
        response = self.client.get("/", follow=True)
        self.assertEqual(response.request["PATH_INFO"], "/staff/operations/")
        nav = [item["label"] for section in response.context["nav_sections"] for item in section["items"]]
        self.assertIn("Port management", nav)
        for public in ("Home", "Explore cruises", "My travelers"):
            self.assertNotIn(public, nav)

    def test_delete_needs_post_and_csrf(self):
        self.assertEqual(self.client.get(f"/staff/ports/{MIAMI}/delete/").status_code, 405)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.ops)
        self.assertEqual(client.post("/staff/ports/add/", NEW_PORT).status_code, 403)


class DashboardTests(OperationsTestCase):
    def test_upcoming_sailing_figures(self):
        response = self.client.get("/staff/operations/")
        (sailing,) = response.context["sailings"]
        self.assertEqual(sailing["TRIP_ID"], SEED_TRIP)
        self.assertEqual(sailing["RESERVATIONS"], 1)
        self.assertEqual(sailing["TRAVELERS"], 3)
        self.assertEqual(sailing["OCCUPIED_ROOMS"], 1)  # the family shares room 901
        self.assertEqual(sailing["OFFERED_ROOMS"], 28)
        self.assertEqual(response.context["occupancy"], 4)
        # Operations sees no money on its dashboard (docs/03 F6).
        self.assertNotContains(response, "$")


class PortTests(OperationsTestCase):
    def test_create_port_with_audit(self):
        before = fetch_value("SELECT COUNT(*) FROM GSC_PORT")
        response = self.client.post("/staff/ports/add/", NEW_PORT)
        self.assertRedirects(response, "/staff/ports/")
        self.assertEqual(fetch_value("SELECT COUNT(*) FROM GSC_PORT"), before + 1)
        row = fetch_one("SELECT * FROM GSC_PORT WHERE PORT_NAME = 'Test Harbor'")
        self.assertGreater(row["PORT_ID"], 35)  # AUTO_INCREMENT continues after the seed
        self.assertEqual(row["PARKING_SPOTS"], 1200)
        audit = last_audit("PORT_CREATE")
        self.assertEqual(audit["ACTOR_USER_ID"], self.ops.id)
        self.assertEqual(audit["ENTITY_KEY"], f"port={row['PORT_ID']}")
        self.assertEqual(audit["NEW_VALUES"]["city"], "Testville")

    def test_invalid_values_are_rejected_on_the_form(self):
        before = fetch_value("SELECT COUNT(*) FROM GSC_PORT")
        for field, value in (("country", "XX"), ("parking_spots", "-1"), ("port_name", ""), ("postal_code", "x" * 11)):
            response = self.client.post("/staff/ports/add/", {**NEW_PORT, field: value})
            self.assertEqual(response.status_code, 200, field)
            self.assertTrue(response.context["form"].errors.get(field), field)
        self.assertEqual(fetch_value("SELECT COUNT(*) FROM GSC_PORT"), before)

    def test_edit_audits_only_changed_fields(self):
        port = fetch_one("SELECT * FROM GSC_PORT WHERE PORT_ID = %s", [MIAMI])
        data = {field: port[column] for field, column in catalog_admin.PORT_COLUMNS.items()}
        audits = audit_count()
        self.client.post(f"/staff/ports/{MIAMI}/edit/", data)  # nothing changed
        self.assertEqual(audit_count(), audits)

        response = self.client.post(f"/staff/ports/{MIAMI}/edit/", {**data, "parking_spots": "750"})
        self.assertRedirects(response, "/staff/ports/")
        self.assertEqual(fetch_value("SELECT PARKING_SPOTS FROM GSC_PORT WHERE PORT_ID = %s", [MIAMI]), 750)
        audit = last_audit("PORT_UPDATE")
        self.assertEqual(audit["OLD_VALUES"], {"parking_spots": port["PARKING_SPOTS"]})
        self.assertEqual(audit["NEW_VALUES"], {"parking_spots": 750})

    def test_delete_unreferenced_port(self):
        port_id = catalog_admin.create_port(self.ops.id, {**NEW_PORT, "parking_spots": 10})
        response = self.client.post(f"/staff/ports/{port_id}/delete/")
        self.assertRedirects(response, "/staff/ports/")
        self.assertIsNone(fetch_one("SELECT PORT_ID FROM GSC_PORT WHERE PORT_ID = %s", [port_id]))
        self.assertEqual(last_audit("PORT_DELETE")["OLD_VALUES"]["port_name"], "Test Harbor")

    def test_port_on_an_itinerary_cannot_be_deleted(self):
        audits = audit_count()
        with self.assertRaises(Conflict):
            catalog_admin.delete_port(self.ops.id, MIAMI)
        response = self.client.post(f"/staff/ports/{MIAMI}/delete/", follow=True)
        self.assertContains(response, catalog_admin.PORT_IN_USE.replace("'", "&#x27;"))
        self.assertIsNotNone(fetch_one("SELECT PORT_ID FROM GSC_PORT WHERE PORT_ID = %s", [MIAMI]))
        self.assertEqual(audit_count(), audits)

    def test_missing_port_is_404(self):
        self.assertEqual(self.client.get("/staff/ports/99999/edit/").status_code, 404)
        self.assertEqual(self.client.post("/staff/ports/99999/delete/").status_code, 404)

    def test_search_ignores_case_and_wildcards(self):
        response = self.client.get("/staff/ports/", {"q": "MIAMI"})
        self.assertIn(MIAMI, [p["PORT_ID"] for p in response.context["page"]])
        self.assertEqual(self.client.get("/staff/ports/", {"q": "%"}).context["total"], 0)

    def test_names_are_escaped(self):
        catalog_admin.create_port(self.ops.id, {**NEW_PORT, "port_name": "<script>x</script>", "parking_spots": 1})
        response = self.client.get("/staff/ports/")
        self.assertNotContains(response, "<script>x</script>")
        self.assertContains(response, "&lt;script&gt;x&lt;/script&gt;")


class CatalogTests(OperationsTestCase):
    def restaurant(self, restaurant_id):
        row = fetch_one(
            "SELECT RESTAURANT_NAME, FLOOR_NO, OPEN_TIME, CLOSE_TIME FROM GSC_RESTAURANT WHERE RESTAURANT_ID = %s",
            [restaurant_id],
        )
        row["MEALS"] = [
            r["MEAL_TYPE_ID"]
            for r in fetch_all(
                "SELECT MEAL_TYPE_ID FROM GSC_RESTAURANT_MEAL WHERE RESTAURANT_ID = %s ORDER BY MEAL_TYPE_ID",
                [restaurant_id],
            )
        ]
        return row

    def test_tabs_show_fixed_catalogs_read_only(self):
        for tab in ("rooms", "packages"):
            response = self.client.get("/staff/catalogs/", {"tab": tab})
            self.assertNotContains(response, "/edit/")
        rooms = self.client.get("/staff/catalogs/", {"tab": "rooms"}).context["rooms"]
        self.assertEqual(len(rooms), 28)
        self.assertEqual(self.client.get("/staff/catalogs/", {"tab": "bogus"}).context["tab"], "rooms")

    def test_edit_restaurant_hours_and_meals(self):
        response = self.client.post(
            "/staff/catalogs/dining/1/edit/",
            {"name": "Main Dining Room", "floor": "4", "open_time": "06:30:00", "close_time": "22:00:00", "meal_ids": ["1", "3"]},
        )
        self.assertRedirects(response, "/staff/catalogs/?tab=dining")
        row = self.restaurant(1)
        self.assertEqual((row["RESTAURANT_NAME"], row["FLOOR_NO"], row["MEALS"]), ("Main Dining Room", 4, [1, 3]))
        self.assertEqual(catalog_admin.clock_text(row["OPEN_TIME"]), "06:30:00")
        audit = last_audit("RESTAURANT_UPDATE")
        self.assertEqual(audit["ENTITY_KEY"], "restaurant=1")
        self.assertEqual(audit["NEW_VALUES"]["meal_ids"], [1, 3])

    def test_restaurant_rules(self):
        before = self.restaurant(1)
        audits = audit_count()
        for data in (
            {"open_time": "22:00:00", "close_time": "08:00:00"},  # GSC_CK_REST_HOURS
            {"floor": "12"},  # GSC_CK_REST_FLOOR
            {"meal_ids": ["99"]},
        ):
            payload = {"name": "X", "floor": "3", "open_time": "08:00:00", "close_time": "20:00:00", **data}
            response = self.client.post("/staff/catalogs/dining/1/edit/", payload)
            self.assertEqual(response.status_code, 200, data)
        self.assertEqual(self.restaurant(1), before)
        self.assertEqual(audit_count(), audits)

    def test_24_hour_cafe_keeps_its_hours(self):
        cafe = fetch_one(
            "SELECT RESTAURANT_ID FROM GSC_RESTAURANT WHERE OPEN_TIME = '00:00:00' AND CLOSE_TIME = '23:59:59'"
        )
        response = self.client.get(f"/staff/catalogs/dining/{cafe['RESTAURANT_ID']}/edit/")
        self.assertContains(response, 'value="23:59:59"')

    def test_edit_activity_decks(self):
        response = self.client.post("/staff/catalogs/activities/1/edit/", {"name": "Theater", "floors": ["7", "9"]})
        self.assertRedirects(response, "/staff/catalogs/?tab=activities")
        floors = [r["FLOOR_NO"] for r in fetch_all(
            "SELECT FLOOR_NO FROM GSC_ACTIVITY_UNIT WHERE ACTIVITY_TYPE_ID = 1 ORDER BY FLOOR_NO"
        )]
        self.assertEqual(floors, [7, 9])
        self.assertEqual(last_audit("ACTIVITY_UPDATE")["NEW_VALUES"]["floors"], [7, 9])

    def test_activity_needs_a_deck_and_keeps_its_age(self):
        age = fetch_value("SELECT MIN_AGE FROM GSC_ACTIVITY_TYPE WHERE ACTIVITY_TYPE_ID = 1")
        response = self.client.post("/staff/catalogs/activities/1/edit/", {"name": "Theater", "min_age": "99"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors.get("floors"))
        self.client.post("/staff/catalogs/activities/1/edit/", {"name": "Theater", "floors": ["7"], "min_age": "99"})
        self.assertEqual(fetch_value("SELECT MIN_AGE FROM GSC_ACTIVITY_TYPE WHERE ACTIVITY_TYPE_ID = 1"), age)
