"""Standard pricing (roadmap ADM-02; docs/01 B4, docs/02 D4, docs/03 F7, docs/04 O5-O6).

Seed: 7 room types x 4 sides of standard rates (Haven Suite 330/345/360/375 ... Studio
90/105/120/135), stamped by the demo admin; cruise 101 is published with a copy.
"""

import threading
from decimal import Decimal

from django.db import transaction

from core.db import execute, fetch_all, fetch_value
from core.errors import BusinessRuleViolation, Conflict, ValidationFailed
from core.test_transactions import in_thread
from cruises import trips
from cruises.test_operations import audit_count, last_audit
from cruises.tests import SEED_TRIP

from . import pricing
from .test_dashboard_users import AdminTestCase

D = Decimal
HAVEN, STUDIO = 1, 7
PAGE = "/staff/admin/standard-prices/"


def standard_rows() -> dict:
    return {
        (r["TYPE_ID"], r["SIDE_CODE"]): r
        for r in fetch_all(
            "SELECT TYPE_ID, SIDE_CODE, PRICE, UPDATED_BY_USER_ID, UPDATED_AT FROM GSC_STANDARD_STATEROOM_PRICE"
        )
    }


def trip_fares(trip_id: int) -> dict:
    return {
        (r["TYPE_ID"], r["SIDE_CODE"]): r["PRICE"]
        for r in fetch_all("SELECT TYPE_ID, SIDE_CODE, PRICE FROM GSC_TRIP_STATEROOM_PRICE WHERE TRIP_ID = %s", [trip_id])
    }


class StandardPriceTestCase(AdminTestCase):
    def with_changes(self, **cells) -> dict:
        """The current matrix with some cells changed: with_changes(**{"1:FWD": "331"})."""
        prices = pricing.current_prices()
        for cell, price in cells.items():
            type_id, side = cell.split(":")
            prices[(int(type_id), side)] = D(price)
        return prices

    def save(self, actor=None, version=None, **cells):
        return pricing.save_standard_prices((actor or self.admin).id, self.with_changes(**cells), version)

    def assert_refused(self, error, code, call):
        before, audits = standard_rows(), audit_count()
        with self.assertRaises(error) as ctx:
            call()
        self.assertEqual(ctx.exception.code, code, ctx.exception.message)
        self.assertEqual(standard_rows(), before)
        self.assertEqual(audit_count(), audits)
        return ctx.exception


class SaveTests(StandardPriceTestCase):
    def test_saves_only_the_changed_cells_stamped_and_audited(self):
        execute("UPDATE GSC_STANDARD_STATEROOM_PRICE SET UPDATED_BY_USER_ID = NULL")  # system-stamped
        self.assertTrue(self.save(**{"1:FWD": "335", "7:STBD": "140.5"}))
        rows = standard_rows()
        self.assertEqual(len(rows), 28)
        self.assertEqual((rows[(HAVEN, "FWD")]["PRICE"], rows[(STUDIO, "STBD")]["PRICE"]), (D("335.00"), D("140.50")))
        self.assertEqual(rows[(HAVEN, "FWD")]["UPDATED_BY_USER_ID"], self.admin.id)
        self.assertIsNone(rows[(HAVEN, "AFT")]["UPDATED_BY_USER_ID"])  # untouched cells keep their stamp

        audit = last_audit("STANDARD_PRICES_UPDATE")
        self.assertEqual(
            (audit["ACTOR_USER_ID"], audit["ENTITY_TYPE"], audit["ENTITY_KEY"]),
            (self.admin.id, "STANDARD_PRICES", "matrix=standard"),
        )
        self.assertEqual(audit["OLD_VALUES"], {"prices": {"1:FWD": "330.00", "7:STBD": "135.00"}})
        self.assertEqual(audit["NEW_VALUES"], {"prices": {"1:FWD": "335.00", "7:STBD": "140.50"}})

    def test_nothing_changed_writes_nothing(self):
        before, audits = standard_rows(), audit_count()
        self.assertFalse(self.save())
        self.assertEqual((standard_rows(), audit_count()), (before, audits))

    def test_no_retroactive_change_to_any_cruise(self):
        draft = trips.create_draft(self.ops.id, "Loaded before the change")
        trips.load_standard(self.ops.id, draft, D("0"), D("0"), False)
        published, drafted = trip_fares(SEED_TRIP), trip_fares(draft)

        self.save(**{"1:FWD": "300", "1:AFT": "320"})
        self.assertEqual(trip_fares(SEED_TRIP), published)
        self.assertEqual(trip_fares(draft), drafted)
        self.assertEqual(drafted[(HAVEN, "FWD")], D("330.00"))

        # A draft that loads (or reloads) afterwards gets the new rates.
        trips.load_standard(self.ops.id, draft, D("0"), D("0"), True)
        self.assertEqual(trip_fares(draft)[(HAVEN, "FWD")], D("300.00"))

    def test_side_order_is_checked_by_the_database_and_rolls_back(self):
        # Aft must cost more than Forward; the first cell is written, then the check fails.
        error = self.assert_refused(BusinessRuleViolation, "fare_order", lambda: self.save(**{"1:FWD": "350"}))
        self.assertIn("Aft must cost more than Forward", error.message)
        self.assert_refused(BusinessRuleViolation, "fare_order", lambda: self.save(**{"7:STBD": "120"}))  # equal

    def test_every_cell_needs_a_rate(self):
        missing = pricing.current_prices()
        del missing[(STUDIO, "PORT")]
        self.assert_refused(
            ValidationFailed, "standard_incomplete", lambda: pricing.save_standard_prices(self.admin.id, missing, None)
        )
        extra = {**pricing.current_prices(), (99, "FWD"): D("100")}
        self.assert_refused(
            ValidationFailed, "standard_incomplete", lambda: pricing.save_standard_prices(self.admin.id, extra, None)
        )

    def test_a_missing_row_is_filled_in(self):
        execute("DELETE FROM GSC_STANDARD_STATEROOM_PRICE WHERE TYPE_ID = %s AND SIDE_CODE = 'PORT'", [STUDIO])
        self.assertTrue(self.save(**{"7:PORT": "121"}))
        row = standard_rows()[(STUDIO, "PORT")]
        self.assertEqual((row["PRICE"], row["UPDATED_BY_USER_ID"]), (D("121.00"), self.admin.id))
        self.assertEqual(last_audit("STANDARD_PRICES_UPDATE")["OLD_VALUES"], {"prices": {}})

    def test_rates_must_be_positive_and_fit_decimal_8_2(self):
        self.assert_refused(ValidationFailed, "fare_range", lambda: self.save(**{"7:FWD": "0"}))
        self.assert_refused(ValidationFailed, "fare_range", lambda: self.save(**{"1:STBD": "1000000"}))

    def test_only_an_active_administrator(self):
        self.assert_refused(BusinessRuleViolation, "not_allowed", lambda: self.save(actor=self.ops, **{"1:FWD": "331"}))
        self.assert_refused(BusinessRuleViolation, "not_allowed", lambda: self.save(actor=self.finance, **{"1:FWD": "331"}))
        self.admin.is_active = False
        self.admin.save()
        self.assert_refused(BusinessRuleViolation, "not_allowed", lambda: self.save(**{"1:FWD": "331"}))

    def test_a_save_from_an_outdated_page_is_refused(self):
        version = pricing.matrix_version(pricing.current_prices())
        self.assertTrue(self.save(version=version, **{"1:FWD": "331"}))
        self.assert_refused(Conflict, "stale_matrix", lambda: self.save(version=version, **{"1:FWD": "332"}))


class ConcurrencyTests(StandardPriceTestCase):
    def test_a_save_waits_for_the_matrix_lock_then_sees_the_new_rates(self):
        """A holds the whole matrix (as a save does) and changes Haven/Forward. B's save,
        started from the old page, waits for A's lock and is then refused as stale."""
        version = pricing.matrix_version(pricing.current_prices())
        inside, release = threading.Event(), threading.Event()

        def holder():
            with transaction.atomic():
                fetch_all("SELECT TYPE_ID FROM GSC_STANDARD_STATEROOM_PRICE ORDER BY TYPE_ID, SIDE_CODE FOR UPDATE")
                inside.set()
                release.wait(5)
                execute("UPDATE GSC_STANDARD_STATEROOM_PRICE SET PRICE = 331 WHERE TYPE_ID = 1 AND SIDE_CODE = 'FWD'")

        outcome = []

        def second():
            try:
                self.save(version=version, **{"1:AFT": "346"})
                outcome.append("saved")
            except Conflict as exc:
                outcome.append(exc.code)

        a = in_thread(holder)
        self.assertTrue(inside.wait(5))
        b = in_thread(second)
        b[0].join(0.5)
        self.assertTrue(b[0].is_alive(), "the second save should wait for the matrix row locks")
        release.set()
        for thread, _ in (a, b):
            thread.join(15)
        self.assertEqual(a[1] + b[1], [])
        self.assertEqual(outcome, ["stale_matrix"])
        rows = standard_rows()
        self.assertEqual((rows[(HAVEN, "FWD")]["PRICE"], rows[(HAVEN, "AFT")]["PRICE"]), (D("331.00"), D("345.00")))

    def test_two_administrators_save_the_same_page_at_once_exactly_one_wins(self):
        version = pricing.matrix_version(pricing.current_prices())
        start = threading.Barrier(2, timeout=5)
        outcomes = []

        def attempt(price):
            def run():
                start.wait()
                try:
                    self.save(version=version, **{"1:FWD": price})
                    outcomes.append(price)
                except Conflict as exc:
                    outcomes.append(exc.code)
            return run

        threads = [in_thread(attempt("331")), in_thread(attempt("332"))]
        for thread, _ in threads:
            thread.join(20)
        self.assertEqual([e for _, errors in threads for e in errors], [])
        self.assertEqual(sorted(outcomes, key=str)[-1], "stale_matrix")
        winner = next(o for o in outcomes if o != "stale_matrix")
        self.assertEqual(standard_rows()[(HAVEN, "FWD")]["PRICE"], D(winner))
        self.assertEqual(
            fetch_value("SELECT COUNT(*) FROM GSC_AUDIT_LOG WHERE ACTION_TYPE = 'STANDARD_PRICES_UPDATE'"), 1
        )


class PageTests(StandardPriceTestCase):
    def form_data(self, **cells) -> dict:
        data = {f"fare_{t}_{s}": str(p) for (t, s), p in self.with_changes(**cells).items()}
        data["version"] = pricing.matrix_version(pricing.current_prices())
        return data

    def test_admin_sees_the_full_matrix_in_the_menu(self):
        page = self.client.get(PAGE)
        self.assertEqual(page.status_code, 200)
        self.assertTemplateUsed(page, "layouts/staff.html")
        self.assertContains(page, "Standard pricing")
        self.assertContains(page, 'name="fare_', count=28)
        self.assertContains(page, 'name="version"')
        self.assertContains(page, 'value="330.00"')
        self.assertContains(self.client.get("/staff/admin/"), f'href="{PAGE}"')

    def test_only_administrators(self):
        for user in (self.ops, self.finance, self.maya):
            self.client.force_login(user)
            self.assertEqual(self.client.get(PAGE).status_code, 403, user.username)
            self.assertEqual(self.client.post(PAGE, self.form_data(**{"1:FWD": "331"})).status_code, 403, user.username)
        self.assertEqual(standard_rows()[(HAVEN, "FWD")]["PRICE"], D("330.00"))
        self.client.logout()
        self.assertRedirects(self.client.get(PAGE), f"/accounts/login/?next={PAGE}", fetch_redirect_response=False)

    def test_save_redirects_with_a_message_and_shows_who_changed_it(self):
        response = self.client.post(PAGE, self.form_data(**{"1:FWD": "331"}), follow=True)
        self.assertRedirects(response, PAGE)
        self.assertContains(response, "Standard rates saved")
        self.assertContains(response, 'value="331.00"')
        self.assertContains(response, "by Morgan Lee")
        self.assertContains(self.client.post(PAGE, self.form_data(), follow=True), "Nothing changed")

    def test_change_history_link_lists_only_standard_rate_changes(self):
        page = self.client.get(PAGE)
        history = page.context["history_url"]
        self.assertContains(page, f'href="{history}"')
        self.assertEqual(len(self.client.get(history).context["page"].object_list), 0)
        self.save(**{"1:FWD": "331"})
        rows = self.client.get(history).context["page"].object_list
        self.assertEqual([r["ACTION_TYPE"] for r in rows], ["STANDARD_PRICES_UPDATE"])

    def test_errors_are_shown_and_nothing_is_saved(self):
        before = standard_rows()
        blank = self.client.post(PAGE, {**self.form_data(), "fare_7_PORT": ""})
        self.assertEqual(blank.status_code, 200)
        self.assertContains(blank, "This field is required")
        order = self.client.post(PAGE, self.form_data(**{"1:FWD": "350"}))
        self.assertContains(order, "Aft must cost more than Forward")
        self.assertContains(order, 'value="350"')  # the admin's input is kept for fixing
        self.assertEqual(standard_rows(), before)

    def test_outdated_page_shows_the_current_rates_instead_of_overwriting(self):
        data = self.form_data(**{"1:AFT": "346"})
        self.save(**{"1:FWD": "331"})  # another administrator, after the page was loaded
        response = self.client.post(PAGE, data, follow=True)
        self.assertContains(response, "Another administrator changed the standard rates")
        self.assertContains(response, 'value="331.00"')
        self.assertEqual(standard_rows()[(HAVEN, "AFT")]["PRICE"], D("345.00"))

    def test_operations_see_the_new_rates_on_the_loader_page(self):
        self.save(**{"1:FWD": "331"})
        self.client.force_login(self.ops)
        draft = trips.create_draft(self.ops.id, "Rates check")
        page = self.client.get(f"/staff/trips/{draft}/fares/standard/")
        self.assertContains(page, "$331.00")
        self.assertContains(page, "by Morgan Lee")


class AuditDisplayTests(StandardPriceTestCase):
    def test_rate_change_reads_as_room_type_and_side(self):
        self.save(**{"1:FWD": "331"})
        audit_id = fetch_value("SELECT MAX(AUDIT_ID) FROM GSC_AUDIT_LOG WHERE ACTION_TYPE = 'STANDARD_PRICES_UPDATE'")
        page = self.client.get(f"/staff/admin/audit/{audit_id}/")
        self.assertContains(page, "<h1>Standard rates changed</h1>", html=True)
        self.assertContains(page, "<h2>What changed</h2>", html=True)
        rows = page.context["rows"]
        self.assertEqual(
            [(r["field"], r["before"], r["after"]) for r in rows],
            [("Prices › Haven Suite, Forward", "$330.00", "$331.00")],
        )
        self.assertContains(page, "Haven Suite, Forward: $330.00 → $331.00")
