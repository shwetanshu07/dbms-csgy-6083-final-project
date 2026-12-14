"""GSC_SP_RECORD_PAYMENT rules through payments.services (roadmap PAY-01; docs/01 B7, docs/04 O5).

Runs on MySQL with the seed: Maya's reservation CARE-0101-0001 totals $2,460.00 with
$500.00 already paid ($1,960.00 outstanding). Lena (from the booking tests) books her own
group when a test needs a second, unpaid reservation.
"""

import uuid
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction

from bookings import booking
from bookings.test_reservations import ReservationTestCase
from core.db import call_procedure, execute, fetch_one, fetch_value
from core.errors import BusinessRuleViolation, ValidationFailed
from core.transactions import run_transaction
from cruises.tests import SEED_TRIP

from .services import record_payment

User = get_user_model()
MAYA_GROUP = 1


def key() -> str:
    return str(uuid.uuid4())


def bill(group_no: int) -> dict:
    return fetch_one(
        "SELECT Total_Due, Paid, Outstanding_Balance, Payment_Status FROM GSC_V_GROUP_BALANCE "
        "WHERE TRIP_ID = %s AND GROUP_NO = %s",
        [SEED_TRIP, group_no],
    )


def counts() -> tuple[int, int]:
    return (
        fetch_value("SELECT COUNT(*) FROM GSC_PAYMENT"),
        fetch_value("SELECT COUNT(*) FROM GSC_AUDIT_LOG"),
    )


def move_cruise_into_the_past() -> None:
    """Boarding has started: shift every stop of the seed cruise 400 days back."""
    execute(
        "UPDATE GSC_TRIP_PORT_STOP SET ARRIVAL_DT = ARRIVAL_DT - INTERVAL 400 DAY, "
        "DEPARTURE_DT = DEPARTURE_DT - INTERVAL 400 DAY WHERE TRIP_ID = %s",
        [SEED_TRIP],
    )


class PaymentTestCase(ReservationTestCase):
    def setUp(self):
        super().setUp()
        self.finance = User.objects.get(username="finance")
        self.admin = User.objects.get(username="admin")
        self.ops = User.objects.get(username="ops")

    def pay(self, actor, amount, *, group=MAYA_GROUP, method="CREDIT_CARD", request_key=None):
        return record_payment(
            actor.id, SEED_TRIP, group, Decimal(str(amount)), method, request_key or key()
        )

    def assert_refused(self, code, call):
        before = counts()
        with self.assertRaises(BusinessRuleViolation) as ctx:
            call()
        self.assertEqual(ctx.exception.code, code, ctx.exception.message)
        self.assertEqual(counts(), before, "a refused payment must leave no payment or audit row")
        return ctx.exception


class RecordPaymentTests(PaymentTestCase):
    def test_payment_is_recorded_with_its_audit_row(self):
        k = key()
        receipt = self.pay(self.maya, "100.00", request_key=k)

        self.assertFalse(receipt["REPLAYED"])
        self.assertEqual(receipt["PAYMENT_AMOUNT"], Decimal("100.00"))
        self.assertEqual(receipt["PAYMENT_METHOD"], "CREDIT_CARD")
        self.assertEqual((receipt["TOTAL_DUE"], receipt["PAID"], receipt["BALANCE"]),
                         (Decimal("2460.00"), Decimal("600.00"), Decimal("1860.00")))
        row = fetch_one("SELECT TRIP_ID, GROUP_NO, REQUEST_KEY FROM GSC_PAYMENT WHERE PAYMENT_ID = %s",
                        [receipt["PAYMENT_ID"]])
        self.assertEqual(row, {"TRIP_ID": SEED_TRIP, "GROUP_NO": MAYA_GROUP, "REQUEST_KEY": k})
        self.assertEqual(bill(MAYA_GROUP)["Outstanding_Balance"], Decimal("1860.00"))

        audit = fetch_one(
            "SELECT ACTOR_USER_ID, ENTITY_TYPE, ENTITY_KEY, "
            "       JSON_UNQUOTE(JSON_EXTRACT(OLD_VALUES, '$.balance')) AS OLD_BALANCE, "
            "       JSON_UNQUOTE(JSON_EXTRACT(NEW_VALUES, '$.balance')) AS NEW_BALANCE, "
            "       JSON_EXTRACT(NEW_VALUES, '$.payment_id') AS PAYMENT_ID, "
            "       JSON_UNQUOTE(JSON_EXTRACT(NEW_VALUES, '$.channel')) AS CHANNEL "
            "FROM GSC_AUDIT_LOG WHERE ACTION_TYPE = 'PAYMENT_RECORD'"
        )
        self.assertEqual(audit["ACTOR_USER_ID"], self.maya.id)
        self.assertEqual((audit["ENTITY_TYPE"], audit["ENTITY_KEY"]), ("TRIP_GROUP", "trip=101;group=1"))
        self.assertEqual((Decimal(audit["OLD_BALANCE"]), Decimal(audit["NEW_BALANCE"])),
                         (Decimal("1960.00"), Decimal("1860.00")))
        self.assertEqual(int(audit["PAYMENT_ID"]), receipt["PAYMENT_ID"])
        self.assertEqual(audit["CHANNEL"], "ONLINE")

    def test_installments_until_fully_paid_then_no_more(self):
        self.pay(self.maya, "960.00")
        self.assertEqual(bill(MAYA_GROUP)["Payment_Status"], "PARTIAL")
        receipt = self.pay(self.maya, "1000.00")
        self.assertEqual(receipt["BALANCE"], Decimal("0.00"))
        self.assertEqual(bill(MAYA_GROUP)["Payment_Status"], "FULLY PAID")
        self.assert_refused("already_paid", lambda: self.pay(self.maya, "0.01"))

    def test_second_intentional_payment_of_the_same_amount_is_allowed(self):
        """docs/01 B7: a second $500 with a new key is a new payment, not a duplicate."""
        first = self.pay(self.maya, "500.00")
        second = self.pay(self.maya, "500.00")
        self.assertNotEqual(first["PAYMENT_ID"], second["PAYMENT_ID"])
        self.assertEqual(bill(MAYA_GROUP)["Paid"], Decimal("1500.00"))

    def test_payment_rolls_back_with_its_transaction(self):
        before = counts()

        def work():
            call_procedure("GSC_SP_RECORD_PAYMENT",
                           [self.maya.id, SEED_TRIP, MAYA_GROUP, Decimal("10.00"), "CREDIT_CARD", key()])
            raise RuntimeError("fail after the procedure")

        with self.assertRaises(RuntimeError):
            run_transaction(work)
        self.assertEqual(counts(), before)


class RequestKeyTests(PaymentTestCase):
    def test_same_key_and_details_return_the_original_receipt(self):
        k = key()
        first = self.pay(self.maya, "250.00", request_key=k)
        before = counts()
        again = self.pay(self.maya, "250.00", request_key=k)

        self.assertTrue(again["REPLAYED"])
        self.assertEqual(again["PAYMENT_ID"], first["PAYMENT_ID"])
        self.assertEqual(again["PAYMENT_DATE"], first["PAYMENT_DATE"])
        self.assertEqual(counts(), before, "a replay writes nothing")
        self.assertEqual(bill(MAYA_GROUP)["Paid"], Decimal("750.00"))

    def test_same_key_with_different_details_is_refused(self):
        k = key()
        self.pay(self.maya, "250.00", request_key=k)
        self.assert_refused("request_key_conflict", lambda: self.pay(self.maya, "300.00", request_key=k))
        self.assert_refused(
            "request_key_conflict",
            lambda: self.pay(self.maya, "250.00", method="DEBIT_CARD", request_key=k),
        )
        lena_group = self.lena_group()
        self.assert_refused(
            "request_key_conflict",
            lambda: self.pay(self.lena, "250.00", group=lena_group, request_key=k),
        )

    def test_key_must_be_a_canonical_uuid(self):
        with self.assertRaises(ValidationFailed):
            self.pay(self.maya, "10.00", request_key="not-a-uuid")
        # The procedure checks too, for callers that skip the service.
        upper = key().upper()

        def call():
            run_transaction(lambda: call_procedure(
                "GSC_SP_RECORD_PAYMENT",
                [self.maya.id, SEED_TRIP, MAYA_GROUP, Decimal("10.00"), "CREDIT_CARD", upper],
            ))

        self.assert_refused("invalid_request_key", call)


class AmountAndMethodTests(PaymentTestCase):
    def test_amount_must_be_positive_whole_cents_and_within_the_balance(self):
        self.assert_refused("invalid_amount", lambda: self.pay(self.maya, "0"))
        self.assert_refused("invalid_amount", lambda: self.pay(self.maya, "-5.00"))
        # A DECIMAL(10,2) parameter would have rounded this to 10.01 silently.
        self.assert_refused("invalid_amount", lambda: self.pay(self.maya, "10.005"))
        exc = self.assert_refused("exceeds_balance", lambda: self.pay(self.maya, "1960.01"))
        self.assertIn("$1,960.00", exc.message)
        self.pay(self.maya, "1960.00")  # exactly the balance is fine

    def test_customers_pay_by_card_only(self):
        self.assert_refused("method_not_allowed", lambda: self.pay(self.maya, "10", method="CASH"))
        self.assert_refused("invalid_method", lambda: self.pay(self.maya, "10", method="BITCOIN"))
        self.pay(self.maya, "10", method="DEBIT_CARD")


class WhoMayPayTests(PaymentTestCase):
    def test_another_customers_reservation_looks_missing(self):
        self.assert_refused("reservation_not_found", lambda: self.pay(self.lena, "10.00"))
        self.assert_refused("reservation_not_found", lambda: self.pay(self.maya, "10.00", group=99))

    def test_unverified_or_inactive_customers_cannot_pay(self):
        group = self.lena_group()
        User.objects.filter(pk=self.lena.pk).update(email_verified=False)
        self.assert_refused("email_not_verified", lambda: self.pay(self.lena, "10.00", group=group))
        User.objects.filter(pk=self.lena.pk).update(email_verified=True, is_active=False)
        self.assert_refused("not_allowed", lambda: self.pay(self.lena, "10.00", group=group))

    def test_finance_and_admin_record_offline_payments_operations_cannot(self):
        cash = self.pay(self.finance, "50.00", method="CASH")
        self.assertFalse(cash["REPLAYED"])
        wire = self.pay(self.admin, "75.00", method="WIRE")
        self.assertEqual(wire["PAID"], Decimal("625.00"))
        channel = fetch_value(
            "SELECT JSON_UNQUOTE(JSON_EXTRACT(NEW_VALUES, '$.channel')) FROM GSC_AUDIT_LOG "
            "WHERE ACTION_TYPE = 'PAYMENT_RECORD' AND ACTOR_USER_ID = %s",
            [self.finance.id],
        )
        self.assertEqual(channel, "OFFLINE")

        self.assert_refused("not_allowed", lambda: self.pay(self.ops, "10.00", method="CASH"))
        User.objects.filter(pk=self.finance.pk).update(is_active=False)
        self.assert_refused("not_allowed", lambda: self.pay(self.finance, "10.00", method="CASH"))


class PayableReservationTests(PaymentTestCase):
    def test_canceled_reservation_cannot_be_paid(self):
        group = self.lena_group()
        booking.cancel_booking(self.lena.id, SEED_TRIP, group)
        self.assert_refused("reservation_canceled", lambda: self.pay(self.lena, "10.00", group=group))

    def test_closed_sales_still_take_payments(self):
        execute("UPDATE GSC_TRIP SET TRIP_STATUS = 'CLOSED' WHERE TRIP_ID = %s", [SEED_TRIP])
        self.assertEqual(self.pay(self.maya, "10.00")["PAID"], Decimal("510.00"))

    def test_no_new_payment_after_boarding_but_a_retry_still_gets_its_receipt(self):
        k = key()
        first = self.pay(self.maya, "100.00", request_key=k)
        move_cruise_into_the_past()

        self.assert_refused("payments_closed", lambda: self.pay(self.maya, "10.00"))
        replay = self.pay(self.maya, "100.00", request_key=k)
        self.assertTrue(replay["REPLAYED"])
        self.assertEqual(replay["PAYMENT_ID"], first["PAYMENT_ID"])

    def test_completed_cruise_cannot_be_paid(self):
        execute("UPDATE GSC_TRIP SET TRIP_STATUS = 'COMPLETED' WHERE TRIP_ID = %s", [SEED_TRIP])
        self.assert_refused("payments_closed", lambda: self.pay(self.maya, "10.00"))

    def test_a_bill_that_cannot_be_calculated_blocks_payment(self):
        """Remove the fare of Maya's room: GSC_V_GROUP_BALANCE reports INVALID, not $0."""
        room = fetch_one("SELECT TYPE_ID, SIDE_CODE FROM GSC_STATEROOM WHERE STATEROOM_NO = 901")
        with transaction.atomic():
            execute(
                "DELETE FROM GSC_TRIP_STATEROOM_PRICE WHERE TRIP_ID = %s AND TYPE_ID = %s AND SIDE_CODE = %s",
                [SEED_TRIP, room["TYPE_ID"], room["SIDE_CODE"]],
            )
        self.assertEqual(bill(MAYA_GROUP)["Payment_Status"], "INVALID")
        self.assert_refused("invalid_bill", lambda: self.pay(self.maya, "10.00"))
