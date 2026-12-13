"""OPS-04: publication under the schedule lock and the trip lifecycle, on real MySQL.

Seed: cruise 101 is OPEN, Jan 11 10:00 to Jan 18 11:00 2027 (UTC), with Maya's
reservation. Drafts here sail in 2030 unless a test needs otherwise.
"""

import datetime
import threading
from decimal import Decimal

from django.contrib.auth import get_user_model

from core.db import execute, fetch_value
from core.errors import BusinessRuleViolation, Conflict
from core.test_transactions import in_thread
from core.transactions import SCHEDULE_LOCK, named_lock

from . import trips
from .test_operations import audit_count, last_audit
from .test_trips import MIAMI, NASSAU, TripTestCase, summary
from .tests import SEED_TRIP

User = get_user_model()

D = Decimal
START = datetime.datetime(2030, 3, 1, 10, 0)


def status(trip_id):
    return fetch_value("SELECT TRIP_STATUS FROM GSC_TRIP WHERE TRIP_ID = %s", [trip_id])


def lock_is_free():
    return fetch_value("SELECT IS_FREE_LOCK(%s)", [SCHEDULE_LOCK]) == 1


class LifecycleTestCase(TripTestCase):
    def ready_draft(self, start=START, nights=3, fares=True, name="Ready draft"):
        """A draft that passes every publication rule: two stops, `nights` nights, fares."""
        end = start + datetime.timedelta(days=nights, hours=-2)
        trip_id = self.draft(name, stops=[(MIAMI, start, start + datetime.timedelta(hours=6)), (NASSAU, end, end + datetime.timedelta(hours=3))])
        if fares:
            trips.load_standard(self.ops.id, trip_id, D("0"), D("0"), False)
        return trip_id

    def assert_not_published(self, code, trip_id, actor=None):
        audits = audit_count()
        with self.assertRaises(BusinessRuleViolation) as ctx:
            trips.publish(actor or self.ops.id, trip_id)
        self.assertEqual(ctx.exception.code, code, ctx.exception.message)
        self.assertEqual(status(trip_id), "DRAFT")
        self.assertEqual(audit_count(), audits)
        self.assertTrue(lock_is_free(), "the schedule lock must be released after a failure")
        return ctx.exception


class PublishTests(LifecycleTestCase):
    def test_publish_opens_sales_and_audits(self):
        trip_id = self.ready_draft()
        trips.publish(self.ops.id, trip_id)
        self.assertEqual(status(trip_id), "OPEN")
        audit = last_audit("TRIP_PUBLISH")
        self.assertEqual((audit["ACTOR_USER_ID"], audit["ENTITY_KEY"]), (self.ops.id, f"trip={trip_id}"))
        self.assertEqual(audit["OLD_VALUES"], {"status": "DRAFT"})
        self.assertEqual((audit["NEW_VALUES"]["status"], audit["NEW_VALUES"]["stops"], audit["NEW_VALUES"]["fares"]), ("OPEN", 2, 28))
        self.assertEqual(audit["NEW_VALUES"]["nights"], 3)
        self.assertTrue(lock_is_free())
        # Published means fixed (docs/01 B4) and visible to the public search.
        with self.assertRaises(Conflict):
            trips.add_stop(self.ops.id, trip_id, MIAMI, START + datetime.timedelta(days=9), START + datetime.timedelta(days=10))
        with self.assertRaises(Conflict):
            trips.save_fares(self.ops.id, trip_id, {})
        self.assertContains(self.client_for(None).get("/cruises/"), "Ready draft")

    def test_itinerary_rules(self):
        one_stop = self.draft(stops=[(MIAMI, START, START + datetime.timedelta(hours=6))])
        trips.load_standard(self.ops.id, one_stop, D("0"), D("0"), False)
        self.assert_not_published("too_few_stops", one_stop)

        same_day = self.draft(
            stops=[(MIAMI, START, START + datetime.timedelta(hours=2)), (NASSAU, START + datetime.timedelta(hours=8), START + datetime.timedelta(hours=10))]
        )
        trips.load_standard(self.ops.id, same_day, D("0"), D("0"), False)
        self.assert_not_published("no_nights", same_day)

        past = self.ready_draft(start=datetime.datetime(2020, 1, 1, 10))
        self.assert_not_published("boarding_past", past)

    def test_fare_rules(self):
        self.assert_not_published("no_fares", self.ready_draft(fares=False))

        # Side order is re-checked at publication even if bad rows got in some other way.
        trip_id = self.ready_draft(fares=False)
        execute(
            "INSERT INTO GSC_TRIP_STATEROOM_PRICE (TRIP_ID, TYPE_ID, SIDE_CODE, PRICE) VALUES (%s, 1, 'FWD', 400), (%s, 1, 'AFT', 300)",
            [trip_id, trip_id],
        )
        self.assert_not_published("fare_order", trip_id)

    def test_schedule_overlap_and_shared_boundary(self):
        seed = summary(SEED_TRIP)
        overlapping = self.ready_draft(start=seed["DISEMBARK_END"] - datetime.timedelta(hours=1), name="Overlap")
        error = self.assert_not_published("schedule_overlap", overlapping)
        self.assertIn(f"cruise {SEED_TRIP}", error.message)

        # Boarding exactly when the previous cruise's last guests leave is allowed.
        back_to_back = self.ready_draft(start=seed["DISEMBARK_END"], name="Back to back")
        trips.publish(self.ops.id, back_to_back)
        self.assertEqual(status(back_to_back), "OPEN")

        # Drafts and canceled cruises never block.
        trips.cancel(self.ops.id, back_to_back)
        again = self.ready_draft(start=seed["DISEMBARK_END"] + datetime.timedelta(hours=1), name="Again")
        self.ready_draft(start=seed["DISEMBARK_END"] + datetime.timedelta(hours=1), name="Other draft")
        trips.publish(self.ops.id, again)
        self.assertEqual(status(again), "OPEN")

    def test_only_drafts_and_trip_managers(self):
        with self.assertRaises(BusinessRuleViolation) as ctx:
            trips.publish(self.ops.id, SEED_TRIP)
        self.assertEqual(ctx.exception.code, "not_draft")
        trip_id = self.ready_draft()
        for username in ("finance", "maya"):
            self.assert_not_published("not_allowed", trip_id, actor=User.objects.get(username=username).id)
        trips.publish(User.objects.get(username="admin").id, trip_id)
        self.assertEqual(status(trip_id), "OPEN")

    def test_two_overlapping_publications_race_only_one_wins(self):
        """docs/04 O4 demo: two sessions publish overlapping drafts at the same moment."""
        first = self.ready_draft(name="Race A")
        second = self.ready_draft(start=START + datetime.timedelta(days=1), name="Race B")
        barrier = threading.Barrier(2)

        def publisher(trip_id):
            def go():
                barrier.wait(5)
                trips.publish(self.ops.id, trip_id)

            return go

        threads = [in_thread(publisher(first)), in_thread(publisher(second))]
        for thread, _ in threads:
            thread.join(30)
        errors = [e for _, errs in threads for e in errs]
        self.assertEqual(sorted([status(first), status(second)]), ["DRAFT", "OPEN"])
        self.assertEqual(len(errors), 1, errors)
        self.assertIsInstance(errors[0], BusinessRuleViolation)
        self.assertEqual(errors[0].code, "schedule_overlap")
        self.assertTrue(lock_is_free())

    def test_publish_waits_for_the_schedule_lock(self):
        trip_id = self.ready_draft()
        holding, release = threading.Event(), threading.Event()

        def holder():
            with named_lock(SCHEDULE_LOCK):
                holding.set()
                release.wait(5)

        holder_thread, holder_errors = in_thread(holder)
        self.assertTrue(holding.wait(5))
        publisher, publish_errors = in_thread(lambda: trips.publish(self.ops.id, trip_id))
        publisher.join(0.5)
        self.assertTrue(publisher.is_alive(), "publication should wait for the schedule lock")
        self.assertEqual(status(trip_id), "DRAFT")
        release.set()
        holder_thread.join(5)
        publisher.join(15)
        self.assertEqual(holder_errors + publish_errors, [])
        self.assertEqual(status(trip_id), "OPEN")


class TransitionTests(LifecycleTestCase):
    def published(self, **kwargs):
        trip_id = self.ready_draft(**kwargs)
        trips.publish(self.ops.id, trip_id)
        return trip_id

    def assert_refused(self, call, code, trip_id):
        before, audits = status(trip_id), audit_count()
        with self.assertRaises(Conflict) as ctx:
            call()
        self.assertEqual(ctx.exception.code, code, ctx.exception.message)
        self.assertEqual(status(trip_id), before)
        self.assertEqual(audit_count(), audits)
        self.assertTrue(lock_is_free())

    def test_close_then_complete_after_disembarkation(self):
        trip_id = self.published()
        trips.close_sales(self.ops.id, trip_id)
        self.assertEqual(status(trip_id), "CLOSED")
        self.assertEqual(last_audit("TRIP_CLOSE")["NEW_VALUES"], {"status": "CLOSED"})
        self.assert_refused(lambda: trips.close_sales(self.ops.id, trip_id), "bad_status", trip_id)
        self.assert_refused(lambda: trips.complete(self.ops.id, trip_id), "not_finished", trip_id)

        # A cruise whose last guests have left (built in the past, then closed directly).
        past = self.ready_draft(start=datetime.datetime(2024, 5, 1, 10), name="Sailed")
        execute("UPDATE GSC_TRIP SET TRIP_STATUS = 'CLOSED' WHERE TRIP_ID = %s", [past])
        trips.complete(self.ops.id, past)
        self.assertEqual(status(past), "COMPLETED")
        self.assertEqual(last_audit("TRIP_COMPLETE")["OLD_VALUES"], {"status": "CLOSED"})
        self.assert_refused(lambda: trips.cancel(self.ops.id, past), "bad_status", past)

    def test_open_cruise_must_be_closed_before_completing(self):
        trip_id = self.published()
        self.assert_refused(lambda: trips.complete(self.ops.id, trip_id), "bad_status", trip_id)

    def test_cancel_only_without_active_reservations(self):
        self.assert_refused(lambda: trips.cancel(self.ops.id, SEED_TRIP), "has_reservations", SEED_TRIP)
        for trip_id in (self.published(), self.ready_draft(name="Draft to cancel")):
            trips.cancel(self.ops.id, trip_id)
            self.assertEqual(status(trip_id), "CANCELLED")
            self.assertEqual(fetch_value("SELECT COUNT(*) FROM GSC_TRIP_PORT_STOP WHERE TRIP_ID = %s", [trip_id]), 2)
        self.assertEqual(last_audit("TRIP_CANCEL")["OLD_VALUES"], {"status": "DRAFT"})
        self.assert_refused(lambda: trips.cancel(self.ops.id, trip_id), "bad_status", trip_id)

    def test_canceled_reservations_do_not_block(self):
        execute("UPDATE GSC_TRIP_GROUP SET BOOKING_STATUS = 'CANCELLED', CANCELLED_AT = UTC_TIMESTAMP() WHERE TRIP_ID = %s", [SEED_TRIP])
        trips.cancel(self.ops.id, SEED_TRIP)
        self.assertEqual(status(SEED_TRIP), "CANCELLED")


class LifecyclePageTests(LifecycleTestCase):
    def test_guards(self):
        trip_id = self.ready_draft()
        for action in ("publish", "close", "complete", "cancel"):
            url = f"/staff/trips/{trip_id}/{action}/"
            self.assertEqual(self.client.get(url).status_code, 405, action)
            for username in ("finance", "maya"):
                self.assertEqual(self.client_for(username).post(url).status_code, 403, f"{username} {action}")
            self.assertEqual(self.client_for(None).post(url).status_code, 302)
        self.assertEqual(status(trip_id), "DRAFT")
        self.assertEqual(self.client.post("/staff/trips/99999/publish/").status_code, 404)

    def test_publish_through_the_page(self):
        trip_id = self.ready_draft(fares=False)
        page = self.client.get(f"/staff/trips/{trip_id}/")
        self.assertContains(page, "Publish cruise")
        self.assertContains(page, "To do")

        response = self.client.post(f"/staff/trips/{trip_id}/publish/", follow=True)
        self.assertContains(response, "Offer at least one room type and side")
        self.assertEqual(status(trip_id), "DRAFT")

        trips.load_standard(self.ops.id, trip_id, D("0"), D("0"), False)
        response = self.client.post(f"/staff/trips/{trip_id}/publish/", follow=True)
        self.assertContains(response, "Cruise published")
        self.assertContains(response, "Close sales")
        self.assertNotContains(response, "Publish cruise")

        response = self.client.post(f"/staff/trips/{trip_id}/close/", follow=True)
        self.assertContains(response, "Sales closed")
        self.assertEqual(status(trip_id), "CLOSED")

    def test_seed_trip_with_reservations_offers_no_cancel(self):
        page = self.client.get(f"/staff/trips/{SEED_TRIP}/")
        self.assertContains(page, "Cruises with active reservations can't be canceled.")
        self.assertNotContains(page, "Cancel cruise")
        response = self.client.post(f"/staff/trips/{SEED_TRIP}/cancel/", follow=True)
        self.assertContains(response, "active reservation")
        self.assertEqual(status(SEED_TRIP), "OPEN")
