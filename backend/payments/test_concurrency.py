"""Payment races on independent MySQL connections (roadmap PAY-01, QA-01; docs/04 O5).

Each thread has its own connection, like two browsers (or a customer and a finance
employee) acting at the same moment. Deterministic tests hold one transaction open with
an Event so the other provably waits on the row lock, then release it.

What these show:
- Overpayment: two payments that each fit the balance, but not together; one is refused.
- Cancel vs pay: whichever locks first wins; the other re-checks and is refused.
- Request key: the same request sent twice at once records one payment; a key reused on
  another reservation at the same moment is caught by the UNIQUE index and the retry.
"""

import threading
import uuid
from decimal import Decimal

from django.db import transaction

from bookings import booking
from core.db import call_procedure, execute, fetch_value
from core.errors import BusinessRuleViolation
from core.test_transactions import in_thread
from cruises.tests import SEED_TRIP

from .services import record_payment
from .test_procedure import MAYA_GROUP, PaymentTestCase, bill


def key() -> str:
    return str(uuid.uuid4())


def payments_for(group_no: int) -> int:
    return fetch_value(
        "SELECT COUNT(*) FROM GSC_PAYMENT WHERE TRIP_ID = %s AND GROUP_NO = %s", [SEED_TRIP, group_no]
    )


class PaymentConcurrencyTests(PaymentTestCase):
    def outcome(self, results, call):
        """Run call() and record "paid" or the refusal code."""
        try:
            call()
            results.append("paid")
        except BusinessRuleViolation as exc:
            results.append(exc.code)

    def join_all(self, *threads):
        for thread, _ in threads:
            thread.join(20)
        self.assertEqual([e for _, errors in threads for e in errors], [])

    # ------------------------------------------------------------------ overpayment

    def test_two_payments_that_together_overpay_exactly_one_wins(self):
        """Balance $1,960.00. Maya (online) and Finance (offline) each pay $1,176.00 at once."""
        start = threading.Barrier(2, timeout=5)
        results = []

        def attempt(actor, method):
            def run():
                start.wait()
                self.outcome(results, lambda: record_payment(
                    actor.id, SEED_TRIP, MAYA_GROUP, Decimal("1176.00"), method, key()))
            return run

        self.join_all(in_thread(attempt(self.maya, "CREDIT_CARD")), in_thread(attempt(self.finance, "CASH")))
        self.assertEqual(sorted(results), ["exceeds_balance", "paid"])
        self.assertEqual(bill(MAYA_GROUP)["Paid"], Decimal("1676.00"))
        self.assertEqual(bill(MAYA_GROUP)["Payment_Status"], "PARTIAL")

    def test_second_payment_waits_for_the_first_then_sees_the_new_balance(self):
        """Classroom demo: A pays $1,500 and holds its transaction open; B's $1,000 waits on
        the trip/group locks. After A commits, B re-reads the balance ($460) and is refused."""
        inside, commit = threading.Event(), threading.Event()

        def first():
            with transaction.atomic():
                call_procedure("GSC_SP_RECORD_PAYMENT",
                               [self.maya.id, SEED_TRIP, MAYA_GROUP, Decimal("1500.00"), "CREDIT_CARD", key()])
                inside.set()
                commit.wait(5)

        results, messages = [], []

        def second():
            try:
                record_payment(self.finance.id, SEED_TRIP, MAYA_GROUP, Decimal("1000.00"), "CASH", key())
                results.append("paid")
            except BusinessRuleViolation as exc:
                results.append(exc.code)
                messages.append(exc.message)

        a = in_thread(first)
        self.assertTrue(inside.wait(5))
        b = in_thread(second)
        b[0].join(0.5)
        self.assertTrue(b[0].is_alive(), "the second payment should be waiting for the row lock")
        commit.set()
        self.join_all(a, b)

        self.assertEqual(results, ["exceeds_balance"])
        self.assertIn("$460.00", messages[0])
        self.assertEqual(bill(MAYA_GROUP)["Outstanding_Balance"], Decimal("460.00"))

    # ------------------------------------------------------------------ cancel vs pay

    def test_cancel_waits_for_a_payment_then_is_refused(self):
        group = self.lena_group()
        inside, commit = threading.Event(), threading.Event()

        def pay():
            with transaction.atomic():
                call_procedure("GSC_SP_RECORD_PAYMENT",
                               [self.lena.id, SEED_TRIP, group, Decimal("100.00"), "DEBIT_CARD", key()])
                inside.set()
                commit.wait(5)

        results = []
        a = in_thread(pay)
        self.assertTrue(inside.wait(5))
        b = in_thread(lambda: self.outcome(results, lambda: booking.cancel_booking(self.lena.id, SEED_TRIP, group)))
        b[0].join(0.5)
        self.assertTrue(b[0].is_alive(), "the cancel should be waiting for the trip lock")
        commit.set()
        self.join_all(a, b)

        self.assertEqual(results, ["paid_no_cancel"])
        self.assertEqual(
            fetch_value("SELECT BOOKING_STATUS FROM GSC_TRIP_GROUP WHERE TRIP_ID = %s AND GROUP_NO = %s",
                        [SEED_TRIP, group]),
            "RESERVED",
        )
        self.assertEqual(payments_for(group), 1)

    def test_payment_waits_for_a_cancel_then_is_refused(self):
        group = self.lena_group()
        inside, commit = threading.Event(), threading.Event()

        def cancel():
            with transaction.atomic():
                call_procedure("GSC_SP_CANCEL_BOOKING", [self.lena.id, SEED_TRIP, group])
                inside.set()
                commit.wait(5)

        results = []
        a = in_thread(cancel)
        self.assertTrue(inside.wait(5))
        b = in_thread(lambda: self.outcome(results, lambda: record_payment(
            self.lena.id, SEED_TRIP, group, Decimal("100.00"), "DEBIT_CARD", key())))
        b[0].join(0.5)
        self.assertTrue(b[0].is_alive(), "the payment should be waiting for the trip lock")
        commit.set()
        self.join_all(a, b)

        self.assertEqual(results, ["reservation_canceled"])
        self.assertEqual(payments_for(group), 0)

    # ------------------------------------------------------------------ request key

    def test_same_request_sent_twice_at_once_records_one_payment(self):
        """A double click that slipped past the browser: both requests get the same receipt."""
        start = threading.Barrier(2, timeout=5)
        k = key()
        receipts = []

        def attempt():
            start.wait()
            receipts.append(record_payment(self.maya.id, SEED_TRIP, MAYA_GROUP, Decimal("300.00"), "CREDIT_CARD", k))

        self.join_all(in_thread(attempt), in_thread(attempt))
        self.assertEqual(len({r["PAYMENT_ID"] for r in receipts}), 1)
        self.assertEqual(sorted(r["REPLAYED"] for r in receipts), [False, True])
        self.assertEqual(fetch_value("SELECT COUNT(*) FROM GSC_PAYMENT WHERE REQUEST_KEY = %s", [k]), 1)
        self.assertEqual(bill(MAYA_GROUP)["Paid"], Decimal("800.00"))

    def test_key_reused_on_another_reservation_at_the_same_moment_is_caught_by_the_unique_index(self):
        """The row locks don't cover two different reservations, so the UNIQUE index on
        REQUEST_KEY decides. Transaction A has inserted key K for Maya's group but not yet
        committed. Lena's payment with K can't see it, so its INSERT waits on the index entry.
        When A commits, the INSERT fails as a duplicate (MySQL 1062). The service then
        retries once in a fresh transaction, finds K on Maya's group and refuses."""
        group = self.lena_group()
        k = key()
        inside, commit = threading.Event(), threading.Event()

        def other_insert():
            with transaction.atomic():
                execute(
                    "INSERT INTO GSC_PAYMENT (TRIP_ID, GROUP_NO, PAYMENT_DATE, PAYMENT_AMOUNT, PAYMENT_METHOD, REQUEST_KEY) "
                    "VALUES (%s, %s, UTC_TIMESTAMP(), 25.00, 'CREDIT_CARD', %s)",
                    [SEED_TRIP, MAYA_GROUP, k],
                )
                inside.set()
                commit.wait(5)

        results = []
        a = in_thread(other_insert)
        self.assertTrue(inside.wait(5))
        b = in_thread(lambda: self.outcome(results, lambda: record_payment(
            self.lena.id, SEED_TRIP, group, Decimal("25.00"), "CREDIT_CARD", k)))
        b[0].join(0.5)
        self.assertTrue(b[0].is_alive(), "Lena's insert should wait on the unique index entry")
        commit.set()
        self.join_all(a, b)

        self.assertEqual(results, ["request_key_conflict"])
        self.assertEqual(payments_for(group), 0)
        self.assertEqual(fetch_value("SELECT COUNT(*) FROM GSC_PAYMENT WHERE REQUEST_KEY = %s", [k]), 1)
