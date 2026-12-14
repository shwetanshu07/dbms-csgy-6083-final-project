"""Offline payment recording by Finance/Admin (roadmap FIN-02; docs/01 B7, docs/03 F5).

The rules are GSC_SP_RECORD_PAYMENT's (test_procedure.py); these tests cover the staff
page: who may use it, all five methods, the "received" confirmation, the session request
key (retry, lost response, new key afterwards) and refusals shown on the form.
Seed: CARE-0101-0001 owes $1,960.00 of $2,460.00.
"""

import re
import uuid

from django.urls import NoReverseMatch, reverse

from bookings import booking
from core.db import fetch_one, fetch_value
from cruises.tests import SEED_TRIP

from .test_procedure import MAYA_GROUP, PaymentTestCase, move_cruise_into_the_past

RECORD = f"/staff/finance/reservations/{SEED_TRIP}/{MAYA_GROUP}/record-payment/"
DETAIL = f"/staff/finance/reservations/{SEED_TRIP}/{MAYA_GROUP}/"


def page_key(response) -> str:
    return re.search(r'name="request_key" value="([0-9a-f-]{36})"', response.content.decode()).group(1)


def payment_count() -> int:
    return fetch_value("SELECT COUNT(*) FROM GSC_PAYMENT")


class RecordTestCase(PaymentTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.finance)

    def submit(self, key, amount="50.00", method="CASH", received=True, url=RECORD):
        data = {"amount": amount, "method": method, "request_key": key}
        if received:
            data["received"] = "on"
        return self.client.post(url, data)


class RecordPaymentTests(RecordTestCase):
    def test_record_cash_then_back_to_the_reservation(self):
        page = self.client.get(RECORD)
        self.assertContains(page, "Record payment")
        self.assertContains(page, "$1,960.00")
        self.assertContains(page, "Don't enter card or bank account numbers")

        response = self.submit(page_key(page))
        self.assertRedirects(response, DETAIL, fetch_redirect_response=False)
        detail = self.client.get(DETAIL)
        self.assertContains(detail, "of $50.00 (Cash) recorded for CARE-0101-0001. Balance now $1,910.00.")
        self.assertContains(detail, "finance")

        row = fetch_one(
            "SELECT p.PAYMENT_METHOD, a.ACTOR_USER_ID, JSON_UNQUOTE(JSON_EXTRACT(a.NEW_VALUES, '$.channel')) AS CHANNEL "
            "FROM GSC_PAYMENT p JOIN GSC_AUDIT_LOG a ON a.ACTION_TYPE = 'PAYMENT_RECORD' "
            " AND CAST(JSON_EXTRACT(a.NEW_VALUES, '$.payment_id') AS UNSIGNED) = p.PAYMENT_ID "
            "ORDER BY p.PAYMENT_ID DESC LIMIT 1"
        )
        self.assertEqual(row, {"PAYMENT_METHOD": "CASH", "ACTOR_USER_ID": self.finance.id, "CHANNEL": "OFFLINE"})

    def test_all_five_methods_for_finance_and_admin(self):
        for user, method in ((self.finance, "CHECK"), (self.finance, "WIRE"), (self.admin, "CREDIT_CARD"),
                             (self.admin, "DEBIT_CARD"), (self.admin, "CASH")):
            self.client.force_login(user)
            key = page_key(self.client.get(RECORD))
            self.assertRedirects(self.submit(key, amount="10.00", method=method), DETAIL, fetch_redirect_response=False)
            self.client.get(DETAIL)  # payment seen: next visit gets a new key
        self.assertEqual(payment_count(), 7)
        self.assertEqual(
            fetch_value("SELECT Paid FROM GSC_V_GROUP_BALANCE WHERE TRIP_ID = %s AND GROUP_NO = %s",
                        [SEED_TRIP, MAYA_GROUP]),
            550,
        )

    def test_receipt_must_be_confirmed(self):
        response = self.submit(page_key(self.client.get(RECORD)), received=False)
        self.assertContains(response, "Confirm that the money has been received")
        self.assertEqual(payment_count(), 2)

    def test_refusals_are_shown_on_the_form_with_the_same_key(self):
        key = page_key(self.client.get(RECORD))
        over = self.submit(key, amount="1960.01")
        self.assertContains(over, "more than the outstanding balance of $1,960.00")
        self.assertContains(over, key)
        self.assertContains(self.submit(key, amount="10.005"), "no more than 2 decimal places")
        self.assertContains(self.submit(key, method="BITCOIN"), "Select a valid choice")
        self.assertEqual(payment_count(), 2)


class RecordRequestKeyTests(RecordTestCase):
    def test_resubmit_records_once(self):
        key = page_key(self.client.get(RECORD))
        self.submit(key)
        again = self.submit(key)
        self.assertRedirects(again, DETAIL, fetch_redirect_response=False)
        self.assertContains(self.client.get(DETAIL), "was already recorded")
        self.assertEqual(payment_count(), 3)
        self.assertContains(self.submit(key, amount="60.00"), "already used with different details")
        self.assertEqual(payment_count(), 3)

    def test_reload_keeps_the_key_and_a_lost_response_shows_the_payment(self):
        key = page_key(self.client.get(RECORD))
        self.assertEqual(page_key(self.client.get(RECORD)), key)
        self.submit(key)  # the redirect is "lost"; the reservation page is never opened
        reload = self.client.get(RECORD)
        self.assertRedirects(reload, DETAIL, fetch_redirect_response=False)
        self.assertContains(self.client.get(DETAIL), "(Cash) was recorded.")
        self.assertNotEqual(page_key(self.client.get(RECORD)), key)  # seen: next payment, new key
        self.assertEqual(payment_count(), 3)

    def test_staff_and_customer_keys_do_not_mix(self):
        """A finance employee's pending key is separate from any customer slot."""
        self.client.get(RECORD)
        self.assertIn("offline_payment_request_keys", self.client.session)
        self.assertNotIn("payment_request_keys", self.client.session)


class NotRecordableTests(RecordTestCase):
    def test_fully_paid_canceled_and_after_boarding(self):
        self.pay(self.maya, "1960.00")
        self.assertRedirects(self.client.get(RECORD), DETAIL, fetch_redirect_response=False)
        self.assertContains(self.client.get(DETAIL), "already fully paid")
        self.assertNotContains(self.client.get(DETAIL), RECORD)  # no Record payment button

        group = self.lena_group()
        booking.cancel_booking(self.lena.id, SEED_TRIP, group)
        lena_record = f"/staff/finance/reservations/{SEED_TRIP}/{group}/record-payment/"
        self.assertRedirects(self.client.get(lena_record), f"/staff/finance/reservations/{SEED_TRIP}/{group}/",
                             fetch_redirect_response=False)

    def test_after_boarding_the_page_and_the_procedure_refuse(self):
        key = page_key(self.client.get(RECORD))
        move_cruise_into_the_past()
        self.assertRedirects(self.client.get(RECORD), DETAIL, fetch_redirect_response=False)
        self.assertContains(self.submit(key), "boarding has started")
        self.assertEqual(payment_count(), 2)

    def test_missing_reservation_is_404(self):
        self.assertEqual(self.client.get(f"/staff/finance/reservations/{SEED_TRIP}/999/record-payment/").status_code, 404)


class RecordAccessTests(RecordTestCase):
    def test_button_for_finance_and_admin_when_a_balance_is_due(self):
        for user in (self.finance, self.admin):
            self.client.force_login(user)
            self.assertContains(self.client.get(DETAIL), f'href="{RECORD}"')

    def test_operations_customers_and_guests_cannot_record(self):
        for user in (self.ops, self.maya):
            self.client.force_login(user)
            self.assertEqual(self.client.get(RECORD).status_code, 403)
            self.assertEqual(self.submit(str(uuid.uuid4())).status_code, 403)
        self.client.logout()
        self.assertIn("/accounts/login/?next=", self.client.get(RECORD)["Location"])
        self.assertIn("/accounts/login/?next=", self.submit(str(uuid.uuid4()))["Location"])
        self.assertEqual(payment_count(), 2)

    def test_there_is_no_way_to_edit_delete_or_refund_a_payment(self):
        for name in ("payment-edit", "payment-delete", "payment-refund", "refund", "void"):
            with self.assertRaises(NoReverseMatch):
                reverse(f"finance:{name}", args=[1])
