"""Customer pay and receipt pages (roadmap PAY-01; docs/03 F5, docs/05 T4).

The pages are thin: rules live in GSC_SP_RECORD_PAYMENT (test_procedure.py). These tests
cover what only the web layer does: guards and 404s, the request key carried in the
session and the form, Post/Redirect/Get, and error display.
"""

import re
import uuid

from django.contrib.auth import get_user_model
from django.test import Client

from bookings import booking
from core.db import fetch_value
from cruises.tests import SEED_TRIP

from .test_procedure import MAYA_GROUP, PaymentTestCase

User = get_user_model()
PAY = f"/my/reservations/{SEED_TRIP}/{MAYA_GROUP}/pay/"
DETAIL = f"/my/reservations/{SEED_TRIP}/{MAYA_GROUP}/"
RECEIPT = re.compile(r"^/my/payments/(\d+)/$")


def page_key(response) -> str:
    return re.search(r'name="request_key" value="([0-9a-f-]{36})"', response.content.decode()).group(1)


def payment_count() -> int:
    return fetch_value("SELECT COUNT(*) FROM GSC_PAYMENT")


class PayPageTestCase(PaymentTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.maya)

    def submit(self, key, amount="100.00", method="CREDIT_CARD", url=PAY):
        return self.client.post(url, {"amount": amount, "method": method, "request_key": key})


class PayFlowTests(PayPageTestCase):
    def test_pay_then_receipt(self):
        page = self.client.get(PAY)
        self.assertContains(page, "Make payment")
        self.assertContains(page, "$1,960.00")  # balance
        self.assertNotContains(page, "simulated")
        self.assertNotContains(page, "card_number")  # no card details are ever collected
        self.assertNotContains(page, "Demo")
        self.assertNotContains(page, 'value="CASH"')  # customers pay by card only

        response = self.submit(page_key(page))
        self.assertEqual(response.status_code, 302)
        self.assertRegex(response["Location"], RECEIPT)
        receipt = self.client.get(response["Location"])
        self.assertContains(receipt, "Payment receipt")
        self.assertContains(receipt, "Payment of $100.00 recorded.")
        self.assertContains(receipt, "$1,860.00")  # balance now
        self.assertNotContains(receipt, page_key(page))  # the key is never shown

    def test_reservation_detail_and_confirmation_link_to_the_pay_page(self):
        self.assertContains(self.client.get(DETAIL), PAY)
        self.client.force_login(self.lena)
        group = self.lena_group()
        confirmed = self.client.get(f"/my/book/{SEED_TRIP}/confirmed/{group}/")
        self.assertContains(confirmed, "Pay now")
        self.assertContains(confirmed, f"/my/reservations/{SEED_TRIP}/{group}/pay/")


class RequestKeyPageTests(PayPageTestCase):
    def test_reloading_the_page_keeps_the_same_key(self):
        self.assertEqual(page_key(self.client.get(PAY)), page_key(self.client.get(PAY)))

    def test_resubmitting_returns_the_original_receipt(self):
        key = page_key(self.client.get(PAY))
        first = self.submit(key)
        before = payment_count()
        again = self.submit(key)
        self.assertEqual(again["Location"], first["Location"])
        self.assertEqual(payment_count(), before)
        self.assertContains(self.client.get(again["Location"]), "already recorded")

    def test_changed_amount_with_the_same_key_is_refused(self):
        key = page_key(self.client.get(PAY))
        self.submit(key)
        before = payment_count()
        self.assertContains(self.submit(key, amount="50.00"), "already used with different details")
        self.assertEqual(payment_count(), before)

    def test_lost_response_then_reload_shows_the_payment_instead_of_a_new_form(self):
        """Pay, the redirect to the receipt never arrives, the customer reloads the pay page."""
        key = page_key(self.client.get(PAY))
        paid = self.submit(key)  # response "lost": the receipt is never opened
        before = payment_count()

        reload = self.client.get(PAY)
        self.assertEqual(reload["Location"], paid["Location"])
        self.assertContains(self.client.get(reload["Location"]), "went through")
        self.assertEqual(payment_count(), before)

    def test_after_seeing_the_receipt_the_next_payment_gets_a_new_key(self):
        key = page_key(self.client.get(PAY))
        self.client.get(self.submit(key)["Location"])  # receipt seen
        new_key = page_key(self.client.get(PAY))
        self.assertNotEqual(new_key, key)
        self.assertRegex(self.submit(new_key)["Location"], RECEIPT)
        self.assertEqual(
            fetch_value("SELECT COUNT(*) FROM GSC_PAYMENT WHERE REQUEST_KEY IN (%s, %s)", [key, new_key]), 2
        )

    def test_malformed_key_starts_over(self):
        response = self.submit("not-a-uuid")
        self.assertRedirects(response, PAY, fetch_redirect_response=False)
        self.assertEqual(payment_count(), 2)  # the seed's two payments only


class FormErrorTests(PayPageTestCase):
    def test_errors_are_shown_and_nothing_is_paid(self):
        key = page_key(self.client.get(PAY))
        self.assertContains(self.submit(key, amount="10.005"), "no more than 2 decimal places")
        self.assertContains(self.submit(key, amount="0"), "greater than or equal to 0.01")
        self.assertContains(self.submit(key, method="CASH"), "Select a valid choice")
        over = self.submit(key, amount="5000.00")
        self.assertContains(over, "more than the outstanding balance of $1,960.00")
        self.assertContains(over, key)  # same key kept for the retry
        self.assertEqual(payment_count(), 2)

    def test_unpayable_reservations_send_the_customer_back(self):
        key = page_key(self.client.get(PAY))
        self.client.get(self.submit(key, amount="1960.00")["Location"])
        response = self.client.get(PAY)
        self.assertRedirects(response, DETAIL, fetch_redirect_response=False)
        self.assertContains(self.client.get(DETAIL), "already fully paid")
        self.assertNotContains(self.client.get(DETAIL), PAY)  # no Make payment button

        self.client.force_login(self.lena)
        group = self.lena_group()
        booking.cancel_booking(self.lena.id, SEED_TRIP, group)
        lena_pay = f"/my/reservations/{SEED_TRIP}/{group}/pay/"
        self.assertRedirects(self.client.get(lena_pay), f"/my/reservations/{SEED_TRIP}/{group}/",
                             fetch_redirect_response=False)


class AccessTests(PayPageTestCase):
    def test_guests_sign_in_first(self):
        self.client.logout()
        for url in (PAY, "/my/payments/1/"):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn("/accounts/login/?next=", response["Location"])

    def test_other_customers_get_404_and_cannot_pay(self):
        receipt_url = self.submit(page_key(self.client.get(PAY)))["Location"]
        before = payment_count()
        self.client.force_login(self.lena)
        self.assertEqual(self.client.get(PAY).status_code, 404)
        self.assertEqual(self.client.get(receipt_url).status_code, 404)
        self.assertEqual(self.submit(str(uuid.uuid4())).status_code, 404)
        self.assertEqual(payment_count(), before)

    def test_unverified_customers_and_staff_are_refused(self):
        User.objects.filter(pk=self.maya.pk).update(email_verified=False)
        self.assertEqual(self.client.get(PAY).status_code, 403)
        for staff in (self.finance, self.ops, self.admin):
            self.client.force_login(staff)
            self.assertEqual(self.client.get(PAY).status_code, 403)
            self.assertEqual(self.submit(str(uuid.uuid4()), method="CASH").status_code, 403)
        self.assertEqual(payment_count(), 2)

    def test_csrf_token_is_required(self):
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.maya)
        key = page_key(browser.get(PAY))
        response = browser.post(PAY, {"amount": "10.00", "method": "CREDIT_CARD", "request_key": key})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(payment_count(), 2)
