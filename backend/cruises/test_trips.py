"""OPS-02: draft trips and the itinerary editor, on real MySQL.

Seed: cruise 101 is OPEN (published) with 4 stops and Maya's reservation; drafts made
here get AUTO_INCREMENT ids after it.
"""

import datetime
import json
import threading

from django.contrib.auth import get_user_model

from core.db import call_procedure, execute, fetch_all, fetch_one, fetch_value
from core.errors import BusinessRuleViolation, Conflict, ValidationFailed
from core.test_transactions import in_thread
from core.transactions import lock_trips, run_transaction

from . import trips
from .test_operations import OperationsTestCase, audit_count, last_audit
from .tests import SEED_TRIP

User = get_user_model()

MIAMI, NASSAU, SAN_JUAN = 1, 2, 3
DAY = datetime.datetime(2027, 6, 1)


def at(days, hour):
    return DAY + datetime.timedelta(days=days, hours=hour)


def stops_of(trip_id):
    return [
        (r["STOP_SEQ"], r["PORT_ID"], r["ARRIVAL_DT"], r["DEPARTURE_DT"])
        for r in fetch_all(
            "SELECT STOP_SEQ, PORT_ID, ARRIVAL_DT, DEPARTURE_DT FROM GSC_TRIP_PORT_STOP "
            "WHERE TRIP_ID = %s ORDER BY STOP_SEQ",
            [trip_id],
        )
    ]


def summary(trip_id):
    return fetch_one("SELECT * FROM GSC_V_TRIP_SUMMARY WHERE TRIP_ID = %s", [trip_id])


class TripTestCase(OperationsTestCase):
    def draft(self, name="Test draft", stops=()):
        """A draft trip with the given (port, arrival, departure) stops."""
        trip_id = trips.create_draft(self.ops.id, name)
        for port, arrival, departure in stops:
            trips.add_stop(self.ops.id, trip_id, port, arrival, departure)
        return trip_id

    def three_stop_draft(self):
        return self.draft(
            stops=[
                (MIAMI, at(0, 10), at(0, 16)),
                (NASSAU, at(1, 8), at(1, 17)),
                (MIAMI, at(4, 8), at(4, 11)),
            ]
        )

    def assert_rejected(self, error, code, call, trip_id):
        before, audits = stops_of(trip_id), audit_count()
        with self.assertRaises(error) as ctx:
            call()
        self.assertEqual(ctx.exception.code, code, ctx.exception.message)
        self.assertEqual(stops_of(trip_id), before)
        self.assertEqual(audit_count(), audits)


class DraftServiceTests(TripTestCase):
    def test_create_draft_gets_a_database_id(self):
        trip_id = self.draft("Bermuda Getaway")
        self.assertGreater(trip_id, SEED_TRIP)
        row = fetch_one("SELECT TRIP_NAME, TRIP_STATUS FROM GSC_TRIP WHERE TRIP_ID = %s", [trip_id])
        self.assertEqual(row, {"TRIP_NAME": "Bermuda Getaway", "TRIP_STATUS": "DRAFT"})
        audit = last_audit("TRIP_CREATE")
        self.assertEqual((audit["ACTOR_USER_ID"], audit["ENTITY_KEY"]), (self.ops.id, f"trip={trip_id}"))

    def test_stops_are_kept_in_time_order_with_derived_summary(self):
        trip_id = self.draft()
        trips.add_stop(self.ops.id, trip_id, MIAMI, at(4, 8), at(4, 11))  # added first, sails last
        trips.add_stop(self.ops.id, trip_id, MIAMI, at(0, 10), at(0, 16))
        trips.add_stop(self.ops.id, trip_id, NASSAU, at(1, 8), at(1, 17))
        self.assertEqual([s[:2] for s in stops_of(trip_id)], [(1, MIAMI), (2, NASSAU), (3, MIAMI)])
        row = summary(trip_id)
        self.assertEqual((row["NIGHTS"], row["BOARDING_START"], row["DISEMBARK_END"]), (4, at(0, 10), at(4, 11)))
        audit = last_audit("ITINERARY_UPDATE")
        self.assertEqual(len(audit["OLD_VALUES"]["stops"]), 2)
        self.assertEqual(len(audit["NEW_VALUES"]["stops"]), 3)

    def test_overlapping_stop_is_refused_by_the_database_check(self):
        trip_id = self.three_stop_draft()
        self.assert_rejected(
            BusinessRuleViolation,
            "stop_order",
            lambda: trips.add_stop(self.ops.id, trip_id, SAN_JUAN, at(1, 12), at(2, 9)),
            trip_id,
        )

    def test_departure_must_follow_arrival(self):
        trip_id = self.draft()
        self.assert_rejected(
            ValidationFailed, "stop_times", lambda: trips.add_stop(self.ops.id, trip_id, MIAMI, at(0, 10), at(0, 10)), trip_id
        )

    def test_check_procedure_catches_gaps_and_bad_times(self):
        """The rules live in GSC_SP_CHECK_ITINERARY; publication will call it too."""
        trip_id = self.draft()

        def gap():
            execute(
                "INSERT INTO GSC_TRIP_PORT_STOP VALUES (%s, 1, %s, %s, %s), (%s, 3, %s, %s, %s)",
                [trip_id, MIAMI, at(0, 1), at(0, 2), trip_id, MIAMI, at(1, 1), at(1, 2)],
            )
            call_procedure("GSC_SP_CHECK_ITINERARY", [trip_id])

        with self.assertRaises(BusinessRuleViolation) as ctx:
            run_transaction(gap)
        self.assertEqual(ctx.exception.code, "stop_sequence")
        self.assertEqual(stops_of(trip_id), [])  # rolled back
        call_procedure("GSC_SP_CHECK_ITINERARY", [SEED_TRIP])  # the seed itinerary is valid

    def test_update_move_and_remove(self):
        trip_id = self.three_stop_draft()
        trips.update_stop(self.ops.id, trip_id, 2, SAN_JUAN, at(2, 8), at(2, 17))
        self.assertEqual(stops_of(trip_id)[1][1:], (SAN_JUAN, at(2, 8), at(2, 17)))

        trips.move_stop(self.ops.id, trip_id, 2, -1)  # swap ports with stop 1, times stay
        self.assertEqual(
            [s[1:3] for s in stops_of(trip_id)],
            [(SAN_JUAN, at(0, 10)), (MIAMI, at(2, 8)), (MIAMI, at(4, 8))],
        )
        with self.assertRaises(ValidationFailed):
            trips.move_stop(self.ops.id, trip_id, 1, -1)

        trips.remove_stop(self.ops.id, trip_id, 1)
        self.assertEqual([s[:2] for s in stops_of(trip_id)], [(1, MIAMI), (2, MIAMI)])
        with self.assertRaises(ValidationFailed):
            trips.remove_stop(self.ops.id, trip_id, 5)

    def test_rename_audits_old_and_new(self):
        trip_id = self.draft("Old name")
        self.assertFalse(trips.rename_draft(self.ops.id, trip_id, "Old name"))
        self.assertTrue(trips.rename_draft(self.ops.id, trip_id, "New name"))
        audit = last_audit("TRIP_UPDATE")
        self.assertEqual((audit["OLD_VALUES"], audit["NEW_VALUES"]), ({"name": "Old name"}, {"name": "New name"}))

    def test_drafts_may_overlap_published_trips(self):
        seed = summary(SEED_TRIP)
        trip_id = self.draft(stops=[(MIAMI, seed["BOARDING_START"], seed["SAIL_DT"]), (MIAMI, seed["DOCK_DT"], seed["DISEMBARK_END"])])
        self.assertEqual(len(stops_of(trip_id)), 2)

    def test_delete_draft_removes_stops_and_fares(self):
        trip_id = self.three_stop_draft()
        execute(
            "INSERT INTO GSC_TRIP_STATEROOM_PRICE (TRIP_ID, TYPE_ID, SIDE_CODE, PRICE) VALUES (%s, 1, 'FWD', 300)",
            [trip_id],
        )
        trips.delete_draft(self.ops.id, trip_id)
        for table in ("GSC_TRIP", "GSC_TRIP_PORT_STOP", "GSC_TRIP_STATEROOM_PRICE"):
            self.assertEqual(fetch_value(f"SELECT COUNT(*) FROM {table} WHERE TRIP_ID = %s", [trip_id]), 0, table)
        audit = last_audit("TRIP_DELETE")
        self.assertEqual((len(audit["OLD_VALUES"]["stops"]), audit["OLD_VALUES"]["fares"]), (3, 1))

    def test_published_trip_cannot_be_edited(self):
        name = fetch_value("SELECT TRIP_NAME FROM GSC_TRIP WHERE TRIP_ID = %s", [SEED_TRIP])
        for call in (
            lambda: trips.rename_draft(self.ops.id, SEED_TRIP, "Changed"),
            lambda: trips.add_stop(self.ops.id, SEED_TRIP, NASSAU, at(400, 1), at(400, 2)),
            lambda: trips.remove_stop(self.ops.id, SEED_TRIP, 2),
            lambda: trips.move_stop(self.ops.id, SEED_TRIP, 2, 1),
            lambda: trips.delete_draft(self.ops.id, SEED_TRIP),
        ):
            self.assert_rejected(Conflict, "not_draft", call, SEED_TRIP)
        self.assertEqual(fetch_value("SELECT TRIP_NAME FROM GSC_TRIP WHERE TRIP_ID = %s", [SEED_TRIP]), name)

    def test_draft_edit_waits_for_the_trip_row_lock(self):
        """Draft edits take the same trip row lock as bookings, so they run one at a time."""
        trip_id = self.draft()
        holding, release = threading.Event(), threading.Event()

        def holder():
            def work():
                lock_trips([trip_id])
                holding.set()
                release.wait(5)

            run_transaction(work)

        holder_thread, holder_errors = in_thread(holder)
        self.assertTrue(holding.wait(5))
        editor, editor_errors = in_thread(lambda: trips.add_stop(self.ops.id, trip_id, MIAMI, at(0, 10), at(0, 16)))
        editor.join(0.5)
        self.assertTrue(editor.is_alive(), "the edit should wait for the trip lock")
        release.set()
        holder_thread.join(5)
        editor.join(10)
        self.assertEqual(holder_errors + editor_errors, [])
        self.assertEqual(len(stops_of(trip_id)), 1)


class TripPageTests(TripTestCase):
    def test_guards(self):
        trip_id = self.draft()
        pages = ("/staff/trips/", "/staff/trips/add/", f"/staff/trips/{trip_id}/",
                 f"/staff/trips/{trip_id}/rename/", f"/staff/trips/{trip_id}/stops/add/")
        for username, status in (("ops", 200), ("admin", 200), ("finance", 403), ("maya", 403)):
            client = self.client_for(username)
            for url in pages:
                self.assertEqual(client.get(url).status_code, status, f"{username} {url}")
        self.assertEqual(self.client_for("finance").post(f"/staff/trips/{trip_id}/delete/").status_code, 403)
        self.assertEqual(self.client_for(None).get("/staff/trips/").status_code, 302)
        for action in ("delete", "stops/1/remove", "stops/1/move"):
            self.assertEqual(self.client.get(f"/staff/trips/{trip_id}/{action}/").status_code, 405, action)

    def test_create_and_build_through_pages(self):
        response = self.client.post("/staff/trips/add/", {"name": "Page draft"})
        trip_id = fetch_value("SELECT MAX(TRIP_ID) FROM GSC_TRIP")
        self.assertRedirects(response, f"/staff/trips/{trip_id}/")
        response = self.client.post(
            f"/staff/trips/{trip_id}/stops/add/",
            {"port": MIAMI, "arrival": "2027-06-01T10:00", "departure": "2027-06-01T16:00"},
        )
        self.assertRedirects(response, f"/staff/trips/{trip_id}/")
        self.assertEqual(stops_of(trip_id), [(1, MIAMI, at(0, 10), at(0, 16))])

        response = self.client.post(  # overlaps stop 1: form re-shown with the database's message
            f"/staff/trips/{trip_id}/stops/add/",
            {"port": NASSAU, "arrival": "2027-06-01T12:00", "departure": "2027-06-02T09:00"},
        )
        self.assertContains(response, "must arrive after stop 1 departs")
        self.client.post(f"/staff/trips/{trip_id}/stops/1/move/", {"direction": "sideways"})
        self.assertEqual(len(stops_of(trip_id)), 1)

    def test_published_trip_page_is_read_only(self):
        response = self.client.get(f"/staff/trips/{SEED_TRIP}/")
        self.assertContains(response, "fares can't change")
        self.assertNotContains(response, "/stops/add/")
        self.assertNotContains(response, "Delete draft")
        self.assertRedirects(self.client.get(f"/staff/trips/{SEED_TRIP}/rename/"), f"/staff/trips/{SEED_TRIP}/")
        response = self.client.post(f"/staff/trips/{SEED_TRIP}/stops/1/remove/", follow=True)
        self.assertContains(response, "Only a draft cruise can be changed")
        self.assertEqual(len(stops_of(SEED_TRIP)), 4)

    def test_status_filter_and_missing_trip(self):
        draft = self.draft("Filter me")
        drafts = self.client.get("/staff/trips/", {"status": "DRAFT"}).context["page"]
        self.assertEqual([t["TRIP_ID"] for t in drafts], [draft])
        self.assertEqual(self.client.get("/staff/trips/", {"status": "nope"}).context["status"], "")
        self.assertEqual(self.client.get("/staff/trips/99999/").status_code, 404)
        self.assertEqual(self.client.get(f"/staff/trips/{draft}/stops/9/edit/").status_code, 404)
