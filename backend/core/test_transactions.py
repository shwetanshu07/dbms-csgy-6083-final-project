"""Locking behaviour on real MySQL with independent connections (docs/04 O3-O5, 05 T5).

Each thread gets its own database connection (Django connections are per-thread), which
is how two concurrent requests behave. Threads close their connection when done.
"""

import threading
import time

from django.db import connection, transaction
from django.test import TransactionTestCase

from .db import fetch_all, fetch_value, insert
from .errors import LockTimeout, NotFound
from .testing import delete_domain_rows
from .transactions import (
    SCHEDULE_LOCK,
    lock_group,
    lock_passengers,
    lock_trips,
    named_lock,
    run_transaction,
)


def in_thread(target):
    """Run target in a thread with its own DB connection; return (thread, errors)."""
    errors: list[BaseException] = []

    def runner():
        try:
            target()
        except BaseException as exc:  # noqa: BLE001 - surfaced to the test
            errors.append(exc)
        finally:
            connection.close()

    thread = threading.Thread(target=runner)
    thread.start()
    return thread, errors


class TransactionHelperTests(TransactionTestCase):
    def setUp(self):
        self.trip_a = insert("INSERT INTO GSC_TRIP (TRIP_NAME) VALUES ('Lock test A')")
        self.trip_b = insert("INSERT INTO GSC_TRIP (TRIP_NAME) VALUES ('Lock test B')")

    def tearDown(self):
        with connection.cursor() as cursor:
            cursor.execute("SET SESSION innodb_lock_wait_timeout = 10")
        delete_domain_rows()

    # ---- basic contract

    def test_row_locks_require_a_transaction(self):
        with self.assertRaises(RuntimeError):
            lock_trips([self.trip_a])

    def test_lock_trips_returns_rows_and_rejects_missing(self):
        rows = run_transaction(lambda: lock_trips([self.trip_b, self.trip_a]))
        self.assertEqual(sorted(rows), sorted([self.trip_a, self.trip_b]))
        with self.assertRaises(NotFound):
            run_transaction(lambda: lock_trips([self.trip_a, 999_999]))

    def test_lock_order_is_enforced(self):
        passenger = insert(
            "INSERT INTO GSC_PASSENGER (FIRST_NAME, LAST_NAME, DOB, GENDER, NATIONALITY, "
            "STREET_ADDRESS, CITY, STATE, POSTAL_CODE, COUNTRY_CODE) "
            "VALUES ('Ana', 'Ruiz', '1990-01-01', 'F', 'US', '1 Main', 'Miami', 'FL', '33101', 'US')"
        )

        def passengers_then_trip():
            lock_passengers([passenger])
            lock_trips([self.trip_a])

        with self.assertRaises(RuntimeError):
            run_transaction(passengers_then_trip)
        with self.assertRaises(RuntimeError):  # group before its trip
            run_transaction(lambda: lock_group(self.trip_a, 1))

    def test_failure_rolls_back_everything(self):
        def work():
            insert("INSERT INTO GSC_TRIP (TRIP_NAME) VALUES ('Should vanish')")
            raise ValueError("validation failed after the insert")

        with self.assertRaises(ValueError):
            run_transaction(work)
        self.assertEqual(
            fetch_value("SELECT COUNT(*) FROM GSC_TRIP WHERE TRIP_NAME = 'Should vanish'"), 0
        )

    def test_units_of_work_cannot_be_nested(self):
        with self.assertRaises(RuntimeError):
            run_transaction(lambda: run_transaction(lambda: None))

    # ---- concurrency

    def test_second_transaction_waits_for_the_trip_lock(self):
        holding, release = threading.Event(), threading.Event()

        def holder():
            def work():
                lock_trips([self.trip_a])
                holding.set()
                release.wait(5)

            run_transaction(work)

        thread, errors = in_thread(holder)
        self.assertTrue(holding.wait(5))
        threading.Timer(0.6, release.set).start()
        started = time.monotonic()
        run_transaction(lambda: lock_trips([self.trip_a]))
        waited = time.monotonic() - started
        thread.join(5)
        self.assertEqual(errors, [])
        self.assertGreaterEqual(waited, 0.5)

    def test_lock_wait_timeout_raises_lock_timeout(self):
        holding, release = threading.Event(), threading.Event()

        def holder():
            def work():
                lock_trips([self.trip_a])
                holding.set()
                release.wait(10)

            run_transaction(work)

        thread, errors = in_thread(holder)
        self.assertTrue(holding.wait(5))
        try:
            with connection.cursor() as cursor:  # 1 s instead of 10 to keep the test fast
                cursor.execute("SET SESSION innodb_lock_wait_timeout = 1")
            with self.assertRaises(LockTimeout):
                run_transaction(lambda: lock_trips([self.trip_a]))
        finally:
            release.set()
            thread.join(5)
        self.assertEqual(errors, [])

    def test_deadlock_victim_is_retried_and_both_succeed(self):
        barrier = threading.Barrier(2, timeout=5)
        attempts = {"ab": 0, "ba": 0}

        def worker(name, first, second):
            def work():
                attempts[name] += 1
                # Raw FOR UPDATE in opposite orders on purpose, to force a real deadlock.
                fetch_all("SELECT TRIP_ID FROM GSC_TRIP WHERE TRIP_ID = %s FOR UPDATE", [first])
                if attempts[name] == 1:
                    barrier.wait()
                fetch_all("SELECT TRIP_ID FROM GSC_TRIP WHERE TRIP_ID = %s FOR UPDATE", [second])

            return lambda: run_transaction(work)

        t1, errors1 = in_thread(worker("ab", self.trip_a, self.trip_b))
        t2, errors2 = in_thread(worker("ba", self.trip_b, self.trip_a))
        t1.join(15)
        t2.join(15)
        self.assertEqual(errors1 + errors2, [])
        # InnoDB rolled one back; run_transaction re-ran it once and it then succeeded.
        self.assertEqual(sorted(attempts.values()), [1, 2])

    # ---- named lock

    def test_named_lock_must_be_taken_outside_the_transaction(self):
        with self.assertRaises(RuntimeError), transaction.atomic():
            with named_lock(SCHEDULE_LOCK):
                pass

    def test_named_lock_is_released_after_an_error(self):
        with self.assertRaises(ValueError):
            with named_lock(SCHEDULE_LOCK):
                raise ValueError("publish validation failed")
        self.assertEqual(fetch_value("SELECT IS_FREE_LOCK(%s)", [SCHEDULE_LOCK]), 1)

    def test_named_lock_blocks_a_second_holder(self):
        holding, release = threading.Event(), threading.Event()

        def holder():
            with named_lock(SCHEDULE_LOCK):
                holding.set()
                release.wait(5)

        thread, errors = in_thread(holder)
        self.assertTrue(holding.wait(5))
        try:
            with self.assertRaises(LockTimeout):
                with named_lock(SCHEDULE_LOCK, timeout=1):
                    pass
        finally:
            release.set()
            thread.join(5)
        self.assertEqual(errors, [])

    def test_unknown_named_lock_is_rejected(self):
        with self.assertRaises(ValueError):
            with named_lock("ANYTHING_ELSE"):
                pass
