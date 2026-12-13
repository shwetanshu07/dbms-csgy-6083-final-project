"""Audit log pages (roadmap ADM-03; docs/01 B8, docs/02 D4, docs/03 F7).

Seed: one DATA_LOAD row with no actor (system). Each test adds real audited changes
through the services: a staff account (STAFF_CREATE), Maya deactivated and reactivated
(USER_DEACTIVATE, USER_ACTIVATE), a cash payment by Finance (PAYMENT_RECORD) and a
booking for Maya that she then cancels (BOOKING_CREATE, BOOKING_CANCEL).
"""

import json
import re
from decimal import Decimal

from django.db import transaction

from accounts import services
from accounts.roles import FINANCE_EMPLOYEE
from bookings import booking
from bookings.test_booking import make_traveler
from core.audit import write_audit
from core.db import execute, fetch_value
from cruises.tests import SEED_TRIP
from payments.services import new_request_key, record_payment

from .queries import AUDIT_PAGE_SIZE
from .test_dashboard_users import AdminTestCase

AUDIT = "/staff/admin/audit/"


def audit_id(action: str) -> int:
    return fetch_value("SELECT MAX(AUDIT_ID) FROM GSC_AUDIT_LOG WHERE ACTION_TYPE = %s", [action])


class AuditTestCase(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.dana = services.provision_staff(
            self.admin.id, username="dana", email="dana@example.test",
            first_name="Dana", last_name="Reyes", role=FINANCE_EMPLOYEE,
        )
        services.set_active(self.admin.id, self.maya.id, False)
        services.set_active(self.admin.id, self.maya.id, True)
        record_payment(self.finance.id, SEED_TRIP, 1, Decimal("25.00"), "CASH", new_request_key())
        traveler = make_traveler(self.maya, "Theo", 30)
        self.group = booking.create_booking(
            self.maya.id, SEED_TRIP, [{"passenger_id": traveler, "room_no": 902}], []
        )["GROUP_NO"]
        booking.cancel_booking(self.maya.id, SEED_TRIP, self.group)

    def actions(self, params=None) -> list[str]:
        return [a["ACTION_TYPE"] for a in self.client.get(AUDIT, params or {}).context["page"]]


class AuditListTests(AuditTestCase):
    def test_newest_first_with_actor_and_record(self):
        page = self.client.get(AUDIT)
        self.assertContains(page, "Audit logs")
        actions = [a["ACTION_TYPE"] for a in page.context["page"]]
        self.assertEqual(actions[:2], ["BOOKING_CANCEL", "BOOKING_CREATE"])
        self.assertEqual(actions[-1], "DATA_LOAD")
        self.assertContains(page, "system")
        self.assertContains(page, "trip=101;group=1")
        self.assertContains(page, f'href="{AUDIT}{audit_id("PAYMENT_RECORD")}/"')

    def test_filters(self):
        self.assertEqual(self.actions({"actor": "finance"}), ["PAYMENT_RECORD"])
        self.assertEqual(self.actions({"actor": "system"}), ["DATA_LOAD"])
        self.assertEqual(self.actions({"action": "USER_DEACTIVATE"}), ["USER_DEACTIVATE"])
        self.assertEqual(sorted(self.actions({"entity_type": "USER"})),
                         ["STAFF_CREATE", "USER_ACTIVATE", "USER_DEACTIVATE"])
        self.assertEqual(self.actions({"entity_key": f"user={self.maya.id}"}), ["USER_ACTIVATE", "USER_DEACTIVATE"])

    def test_record_key_matches_exactly_or_as_a_composite_prefix(self):
        on_cruise = self.actions({"entity_key": "trip=101"})
        self.assertIn("PAYMENT_RECORD", on_cruise)  # trip=101;group=1
        self.assertIn("BOOKING_CANCEL", on_cruise)
        self.assertNotIn("STAFF_CREATE", on_cruise)
        self.assertEqual(self.actions({"entity_key": "trip=10"}), [])  # not trip=101
        self.assertEqual(self.actions({"entity_key": f"trip=101;group={self.group}"}),
                         ["BOOKING_CANCEL", "BOOKING_CREATE"])

    def test_dates_include_both_end_days(self):
        execute("UPDATE GSC_AUDIT_LOG SET CREATED_AT = '2026-03-01 23:59:59.900000' WHERE AUDIT_ID = %s",
                [audit_id("STAFF_CREATE")])
        self.assertEqual(self.actions({"date_from": "2026-03-01", "date_to": "2026-03-01"}), ["STAFF_CREATE"])
        self.assertNotIn("STAFF_CREATE", self.actions({"date_from": "2026-03-02"}))

    def test_bad_filters_are_explained_and_ignored(self):
        page = self.client.get(AUDIT, {"entity_key": "trip=101' OR 1=1 --"})
        self.assertContains(page, "Enter a record key like trip=101")
        self.assertEqual(page.context["page"].paginator.count, fetch_value("SELECT COUNT(*) FROM GSC_AUDIT_LOG"))
        self.assertContains(self.client.get(AUDIT, {"action": "DROP_TABLE"}), "Select a valid choice")
        self.assertContains(self.client.get(AUDIT, {"date_from": "2026-03-05", "date_to": "2026-03-01"}),
                            "The start date must be on or before the end date.")

    def test_pages_of_25_one_query_per_page(self):
        with transaction.atomic():
            for n in range(AUDIT_PAGE_SIZE):
                write_audit(actor_id=self.admin.id, action_type="TEST_ENTRY", entity_type="TEST",
                            entity_key=f"test={n}")
        total = fetch_value("SELECT COUNT(*) FROM GSC_AUDIT_LOG")
        first = self.client.get(AUDIT)
        self.assertEqual(len(first.context["page"]), AUDIT_PAGE_SIZE)
        self.assertContains(first, f"{total} entries")
        last = self.client.get(AUDIT, {"page": 2})
        self.assertEqual(len(last.context["page"]), total - AUDIT_PAGE_SIZE)
        self.assertEqual(last.context["page"][len(last.context["page"]) - 1]["ACTION_TYPE"], "DATA_LOAD")


class AuditDetailTests(AuditTestCase):
    def test_cancellation_snapshot_keeps_what_was_removed(self):
        page = self.client.get(f"{AUDIT}{audit_id('BOOKING_CANCEL')}/")
        self.assertContains(page, "This reservation was canceled")
        self.assertContains(page, "<h1>Reservation canceled</h1>", html=True)
        self.assertContains(page, "Raw record (JSON")  # stored JSON still available, folded away
        self.assertContains(page, "before it was canceled")
        before = json.loads(re.search(r'<pre class="code">(.*?)</pre>', page.content.decode(), re.S)
                            .group(1).replace("&quot;", '"'))
        self.assertEqual([m["room_no"] for m in before["members"]], [902])
        self.assertIn("total_due", before)
        self.assertContains(page, f'href="/staff/finance/reservations/{SEED_TRIP}/{self.group}/"')

    def test_details_are_a_readable_table_before_the_raw_json(self):
        page = self.client.get(f"{AUDIT}{audit_id('BOOKING_CANCEL')}/")
        html = page.content.decode()
        self.assertLess(html.index("<table"), html.index("<details"))  # readable table first
        self.assertNotIn("_", "".join(r["field"] for r in page.context["rows"]))  # no raw key names
        self.assertNotContains(page, "BOOKING_CANCEL")
        self.assertNotContains(page, "docs/")

    def test_links_to_the_actor_and_the_record(self):
        page = self.client.get(f"{AUDIT}{audit_id('STAFF_CREATE')}/")
        self.assertContains(page, f'href="/staff/admin/users/{self.admin.id}/"')  # who
        self.assertContains(page, f'href="/staff/admin/users/{self.dana.id}/"')  # record
        self.assertContains(page, "Finance Employee")
        payment = self.client.get(f"{AUDIT}{audit_id('PAYMENT_RECORD')}/")
        self.assertContains(payment, f'href="/staff/finance/reservations/{SEED_TRIP}/1/"')

    def test_values_are_escaped(self):
        with transaction.atomic():
            write_audit(actor_id=None, action_type="TEST_ENTRY", entity_type="TEST", entity_key="test=1",
                        new={"note": "<script>alert(1)</script>"})
        page = self.client.get(f"{AUDIT}{audit_id('TEST_ENTRY')}/")
        self.assertNotContains(page, "<script>alert(1)</script>")
        self.assertContains(page, "&lt;script&gt;alert(1)&lt;/script&gt;")

    def test_missing_entry_is_404(self):
        self.assertEqual(self.client.get(f"{AUDIT}999999/").status_code, 404)


class AuditAccessTests(AuditTestCase):
    def test_administrators_only(self):
        detail = f"{AUDIT}{audit_id('DATA_LOAD')}/"
        for user in (self.ops, self.finance, self.maya):
            self.client.force_login(user)
            for url in (AUDIT, detail):
                self.assertEqual(self.client.get(url).status_code, 403, (user.username, url))
        self.client.logout()
        for url in (AUDIT, detail):
            self.assertIn("/accounts/login/?next=", self.client.get(url)["Location"])

    def test_read_only(self):
        before = fetch_value("SELECT COUNT(*) FROM GSC_AUDIT_LOG")
        detail = f"{AUDIT}{audit_id('DATA_LOAD')}/"
        for url in (AUDIT, detail):
            self.assertEqual(self.client.post(url, {"ACTION_TYPE": "X"}).status_code, 405)
            self.assertEqual(self.client.delete(url).status_code, 405)
        self.assertEqual(fetch_value("SELECT COUNT(*) FROM GSC_AUDIT_LOG"), before)

    def test_menu_and_dashboard_link_to_the_log(self):
        dashboard = self.client.get("/staff/admin/")
        self.assertContains(dashboard, f'href="{AUDIT}"')
        self.assertContains(dashboard, "Open the audit log")


class ReadableValueTests(AdminTestCase):
    """How stored audit values read on the entry page (audit_display), using seed rows:
    travelers 1 Maya Chen and 2 Daniel Chen, ports 1 Miami and 2 Nassau, package 1, meals."""

    @staticmethod
    def rows(old, new):
        from .audit_display import change_rows

        return {r["field"]: r for r in change_rows(old, new)}

    def test_ids_read_as_names_and_missing_rows_say_deleted(self):
        rows = self.rows(None, {
            "members": [{"passenger_id": 1, "room_no": 902}, {"passenger_id": 999999, "room_no": 902}],
            "packages": [{"package_id": 1, "passenger_id": 2}],
            "trip_id": SEED_TRIP,
        })
        self.assertEqual(rows["Travelers"]["after"], "Maya Chen, room 902; Traveler #999999 (deleted), room 902")
        self.assertEqual(rows["Packages"]["after"], "Water and Non-Alcoholic for Daniel Chen")
        self.assertEqual(rows["Cruise"]["after"], "Eastern Caribbean Escape")

    def test_stops_meals_dates_and_times_read_naturally(self):
        rows = self.rows(
            {"meal_ids": [1, 2, 3], "open_time": "07:00:00", "stops": []},
            {"meal_ids": [1, 3], "open_time": "06:30:00",
             "stops": [{"port_id": 2, "arrival": "2030-03-01T10:00:00", "departure": "2030-03-01 16:00:00.000000"}]},
        )
        self.assertEqual((rows["Meals"]["before"], rows["Meals"]["after"]), ("Breakfast, Lunch, Dinner", "Breakfast, Dinner"))
        self.assertEqual(rows["Open time"]["after"], "6:30 AM")
        self.assertEqual(rows["Stops"]["after"], "Nassau (arrives Mar 1, 2030, 10:00 AM UTC, departs Mar 1, 2030, 4:00 PM UTC)")

    def test_counts_are_not_money_but_amounts_are(self):
        rows = self.rows({"status": "DRAFT", "paid": 500.0}, {"status": "OPEN", "fares": 28, "stops": 1, "paid": 525.0})
        self.assertEqual(rows["Fares"]["after"], "28 fares")
        self.assertEqual(rows["Stops"]["after"], "1 stop")
        self.assertEqual(rows["Paid"]["after"], "$525.00")

    def test_a_field_recorded_on_one_side_is_not_a_change(self):
        from .audit_display import change_summary

        rows = self.rows({"total_due": 910.0, "packages": []}, {"status": "CANCELLED"})
        self.assertEqual((rows["Total due"]["kind"], rows["Total due"]["after"]), ("removed", ""))
        self.assertEqual((rows["Status"]["kind"], rows["Status"]["before"]), ("added", ""))
        self.assertEqual(change_summary(list(rows.values()))["lines"], ["Status: Canceled"])

    def test_empty_fare_group_is_not_a_separate_row(self):
        rows = self.rows({"fares": None}, {"fares": {"1:FWD": 330.0}, "pct": 0.0, "fixed": 0.0})
        self.assertNotIn("Fares", rows)
        self.assertEqual(rows["Fares › Haven Suite, Forward"]["after"], "$330.00")
        self.assertEqual((rows["Percentage adjustment"]["after"], rows["Fixed adjustment"]["after"]), ("0%", "$0.00"))

    def test_field_names_read_as_words(self):
        rows = self.rows({"is_active": False}, {"is_active": True, "changed_fields": ["first_name", "country_code", "dob"]})
        self.assertEqual(rows["Active"]["after"], "Yes")
        self.assertEqual(rows["Fields changed"]["after"], "First name, Country, Date of birth")
