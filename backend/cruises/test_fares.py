"""OPS-03: draft fares, manual edits and the standard-rate loader, on real MySQL.

Seed: 7 room types x 4 sides of standard rates (Haven Suite 330/345/360/375 ... Studio
90/105/120/135); cruise 101 is published with a copy of them.
"""

from decimal import ROUND_HALF_UP, Decimal

from django.contrib.auth import get_user_model

from core.db import call_procedure, fetch_all, fetch_value
from core.errors import BusinessRuleViolation, Conflict, ValidationFailed

from . import trips
from .test_operations import audit_count, last_audit
from .test_trips import TripTestCase
from .tests import SEED_TRIP

User = get_user_model()

HAVEN, STUDIO = 1, 7
STANDARD = 28


def fares_of(trip_id):
    rows = fetch_all(
        "SELECT TYPE_ID, SIDE_CODE, PRICE FROM GSC_TRIP_STATEROOM_PRICE WHERE TRIP_ID = %s", [trip_id]
    )
    return {(r["TYPE_ID"], r["SIDE_CODE"]): r["PRICE"] for r in rows}


def standard(type_id, side):
    return fetch_value(
        "SELECT PRICE FROM GSC_STANDARD_STATEROOM_PRICE WHERE TYPE_ID = %s AND SIDE_CODE = %s", [type_id, side]
    )


D = Decimal


class FareServiceTests(TripTestCase):
    def assert_unchanged(self, error, code, call, trip_id):
        before, audits = fares_of(trip_id), audit_count()
        with self.assertRaises(error) as ctx:
            call()
        self.assertEqual(ctx.exception.code, code, ctx.exception.message)
        self.assertEqual(fares_of(trip_id), before)
        self.assertEqual(audit_count(), audits)
        return ctx.exception

    def test_load_copies_the_complete_standard_matrix(self):
        trip_id = self.draft()
        self.assertEqual(trips.load_standard(self.ops.id, trip_id, D("0"), D("0"), False), STANDARD)
        fares = fares_of(trip_id)
        self.assertEqual(len(fares), STANDARD)
        self.assertEqual(fares[(HAVEN, "FWD")], standard(HAVEN, "FWD"))
        audit = last_audit("TRIP_FARES_LOAD")
        self.assertEqual((audit["ACTOR_USER_ID"], audit["ENTITY_KEY"]), (self.ops.id, f"trip={trip_id}"))
        self.assertIsNone(audit["OLD_VALUES"]["fares"])
        self.assertEqual(len(audit["NEW_VALUES"]["fares"]), STANDARD)

    def test_load_applies_percent_then_fixed_and_rounds(self):
        trip_id = self.draft()
        trips.load_standard(self.admin_id(), trip_id, D("12.5"), D("-3.33"), False)
        for (type_id, side), price in fares_of(trip_id).items():
            # MySQL ROUND on DECIMAL rounds half away from zero (375 -> 418.545 -> 418.55).
            exact = standard(type_id, side) * (1 + D("12.5") / 100) + D("-3.33")
            expected = exact.quantize(D("0.01"), rounding=ROUND_HALF_UP)
            self.assertEqual(price, expected, (type_id, side))
        self.assertEqual(last_audit("TRIP_FARES_LOAD")["NEW_VALUES"]["pct"], 12.5)

    def test_replacing_saved_fares_needs_confirmation(self):
        trip_id = self.draft()
        trips.save_fares(self.ops.id, trip_id, {(HAVEN, "FWD"): D("999")})
        self.assert_unchanged(
            BusinessRuleViolation,
            "confirm_replace",
            lambda: trips.load_standard(self.ops.id, trip_id, D("0"), D("0"), False),
            trip_id,
        )
        trips.load_standard(self.ops.id, trip_id, D("0"), D("0"), True)  # reset to standard
        self.assertEqual(fares_of(trip_id)[(HAVEN, "FWD")], standard(HAVEN, "FWD"))
        self.assertEqual(last_audit("TRIP_FARES_LOAD")["OLD_VALUES"]["fares"], {"1:FWD": 999.0})

    def test_load_refuses_rates_out_of_range_after_rounding(self):
        trip_id = self.draft()
        # Studio forward 90 * 0.01 = 0.90, minus 0.90 = 0.00: not positive.
        self.assert_unchanged(
            BusinessRuleViolation,
            "fare_range",
            lambda: trips.load_standard(self.ops.id, trip_id, D("-99"), D("-0.90"), False),
            trip_id,
        )

    def test_load_checks_role_and_status_in_the_database(self):
        trip_id = self.draft()
        finance = User.objects.get(username="finance").id
        maya = User.objects.get(username="maya").id
        for actor in (finance, maya):
            self.assert_unchanged(
                BusinessRuleViolation,
                "not_allowed",
                lambda actor=actor: trips.load_standard(actor, trip_id, D("0"), D("0"), False),
                trip_id,
            )
        self.assert_unchanged(
            BusinessRuleViolation,
            "not_draft",
            lambda: trips.load_standard(self.ops.id, SEED_TRIP, D("0"), D("0"), True),
            SEED_TRIP,
        )

    def test_manual_save_with_blank_cells(self):
        trip_id = self.draft()
        trips.load_standard(self.ops.id, trip_id, D("0"), D("0"), False)
        fares = fares_of(trip_id)
        del fares[(STUDIO, "STBD")]  # not offered
        fares[(HAVEN, "AFT")] = D("350.50")
        self.assertTrue(trips.save_fares(self.ops.id, trip_id, fares))
        saved = fares_of(trip_id)
        self.assertEqual(len(saved), STANDARD - 1)
        self.assertNotIn((STUDIO, "STBD"), saved)
        self.assertEqual(saved[(HAVEN, "AFT")], D("350.50"))
        audit = last_audit("TRIP_FARES_UPDATE")
        self.assertEqual(audit["OLD_VALUES"]["fares"]["1:AFT"], "345.00")
        self.assertEqual(audit["NEW_VALUES"]["fares"]["1:AFT"], "350.50")
        self.assertNotIn("7:STBD", audit["NEW_VALUES"]["fares"])
        self.assertFalse(trips.save_fares(self.ops.id, trip_id, saved))  # nothing changed

    def test_side_order_is_checked_by_the_database(self):
        trip_id = self.draft()
        trips.load_standard(self.ops.id, trip_id, D("0"), D("0"), False)
        fares = fares_of(trip_id)
        fares[(HAVEN, "PORT")] = fares[(HAVEN, "AFT")]  # equal is not "more"
        error = self.assert_unchanged(
            BusinessRuleViolation, "fare_order", lambda: trips.save_fares(self.ops.id, trip_id, fares), trip_id
        )
        self.assertEqual(error.message, "Haven Suite: Port must cost more than Aft.")

        # Unoffered sides are skipped: Forward 100, (Aft, Port blank), Starboard 101 is fine.
        ok = {(HAVEN, "FWD"): D("100"), (HAVEN, "STBD"): D("101")}
        trips.save_fares(self.ops.id, trip_id, ok)
        self.assertEqual(fares_of(trip_id), ok)
        call_procedure("GSC_SP_CHECK_TRIP_FARES", [SEED_TRIP])  # the seed matrix is valid

    def test_manual_save_rules(self):
        trip_id = self.draft()
        self.assert_unchanged(
            ValidationFailed, "fare_range", lambda: trips.save_fares(self.ops.id, trip_id, {(1, "FWD"): D("0")}), trip_id
        )
        self.assert_unchanged(
            Conflict, "not_draft", lambda: trips.save_fares(self.ops.id, SEED_TRIP, {(1, "FWD"): D("1")}), SEED_TRIP
        )

    def admin_id(self):
        return User.objects.get(username="admin").id


class FarePageTests(TripTestCase):
    def test_guards(self):
        trip_id = self.draft()
        for username, status in (("ops", 200), ("admin", 200), ("finance", 403), ("maya", 403)):
            response = self.client_for(username).get(f"/staff/trips/{trip_id}/fares/standard/")
            self.assertEqual(response.status_code, status, username)
        self.assertEqual(self.client_for("finance").post(f"/staff/trips/{trip_id}/fares/", {}).status_code, 403)
        self.assertEqual(self.client.get(f"/staff/trips/{trip_id}/fares/").status_code, 405)

    def test_load_then_edit_through_pages(self):
        trip_id = self.draft()
        page = self.client.get(f"/staff/trips/{trip_id}/")
        self.assertContains(page, "Load standard rates")
        self.assertContains(page, 'name="fare_1_FWD"')

        response = self.client.post(f"/staff/trips/{trip_id}/fares/standard/", {"pct": "10", "fixed": "0"})
        self.assertRedirects(response, f"/staff/trips/{trip_id}/#fares", fetch_redirect_response=False)
        self.assertEqual(fares_of(trip_id)[(HAVEN, "FWD")], D("363.00"))

        # Loading again without ticking "replace": the form explains, nothing changes.
        response = self.client.post(f"/staff/trips/{trip_id}/fares/standard/", {"pct": "0", "fixed": "0"})
        self.assertContains(response, "Confirm that they should be replaced")
        self.assertEqual(fares_of(trip_id)[(HAVEN, "FWD")], D("363.00"))

        data = {f"fare_{t}_{s}": str(p) for (t, s), p in fares_of(trip_id).items()}
        data["fare_7_STBD"] = ""
        data["fare_1_FWD"] = "0"  # invalid: shown next to the cell
        response = self.client.post(f"/staff/trips/{trip_id}/fares/", data)
        self.assertContains(response, "greater than or equal to 0.01")
        self.assertEqual(len(fares_of(trip_id)), STANDARD)

        data["fare_1_FWD"] = "9999"  # above Aft: the database's message comes back
        response = self.client.post(f"/staff/trips/{trip_id}/fares/", data)
        self.assertContains(response, "Haven Suite: Aft must cost more than Forward.")

        data["fare_1_FWD"] = "300"
        response = self.client.post(f"/staff/trips/{trip_id}/fares/", data)
        self.assertRedirects(response, f"/staff/trips/{trip_id}/#fares", fetch_redirect_response=False)
        self.assertEqual(len(fares_of(trip_id)), STANDARD - 1)

    def test_unknown_cells_are_ignored(self):
        trip_id = self.draft()
        self.client.post(f"/staff/trips/{trip_id}/fares/", {"fare_99_FWD": "100", "fare_1_XXX": "5"})
        self.assertEqual(fares_of(trip_id), {})

    def test_published_fares_are_read_only(self):
        page = self.client.get(f"/staff/trips/{SEED_TRIP}/")
        self.assertContains(page, "$330.00")
        self.assertNotContains(page, 'name="fare_1_FWD"')
        self.assertNotContains(page, "Load standard rates")
        self.assertRedirects(self.client.get(f"/staff/trips/{SEED_TRIP}/fares/standard/"), f"/staff/trips/{SEED_TRIP}/")
        before = fares_of(SEED_TRIP)
        self.client.post(f"/staff/trips/{SEED_TRIP}/fares/", {"fare_1_FWD": "1"})
        self.assertEqual(fares_of(SEED_TRIP), before)
