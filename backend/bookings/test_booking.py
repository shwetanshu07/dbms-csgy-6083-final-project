"""CUS-04: atomic booking confirmation through GSC_SP_CREATE_BOOKING, on real MySQL.

Includes the graded concurrency cases (docs/05 T5): two customers racing for the same
room on independent connections, and two bookings on different rooms of the same trip
getting distinct group numbers. Seed: cruise 101 already has Maya's group 1 in room 901.
"""

import datetime
import threading
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client

from accounts.roles import ACCOUNT_EMPLOYEE, FINANCE_EMPLOYEE
from accounts.services import ensure_employee_groups
from core.db import call_procedure, execute, fetch_all, fetch_one, fetch_value
from core.errors import BusinessRuleViolation
from core.test_transactions import in_thread
from core.transactions import lock_trips, run_transaction
from cruises.tests import SEED_TRIP

from . import booking, travelers
from .test_wizard import BASE, STEP, WATER, BAR, INTERNET, WizardTestCase

User = get_user_model()
PASSWORD = "Sea-Breeze-2026!"


def make_traveler(owner, name, age):
    sail = fetch_value("SELECT DATE(SAIL_DT) FROM GSC_V_TRIP_SUMMARY WHERE TRIP_ID = %s", [SEED_TRIP])
    dob = sail.replace(year=sail.year - age) - datetime.timedelta(days=1)
    return travelers.create_traveler(
        owner.id,
        {
            "first_name": name, "middle_name": None, "last_name": "Test", "dob": dob,
            "gender": "O", "nationality": "US", "street_address": "1 Main St", "city": "Boston",
            "state": "MA", "postal_code": "02101", "country_code": "US", "email": None, "phone": None,
        },
    )


class BookingTestCase(WizardTestCase):
    def book(self, members, packages=(), actor=None):
        """members: {passenger_id: room_no}; packages: [(passenger_id, package_id)]."""
        return booking.create_booking(
            (actor or self.lena).id,
            SEED_TRIP,
            [{"passenger_id": p, "room_no": r} for p, r in members.items()],
            [{"passenger_id": p, "package_id": k} for p, k in packages],
        )

    def assert_rejected(self, code, members, packages=(), actor=None):
        before = self.booking_rows()
        audits = fetch_value("SELECT COUNT(*) FROM GSC_AUDIT_LOG")
        with self.assertRaises(BusinessRuleViolation) as ctx:
            self.book(members, packages, actor)
        self.assertEqual(ctx.exception.code, code, ctx.exception.message)
        self.assertEqual(self.booking_rows(), before, "a rejected booking must leave no rows")
        self.assertEqual(fetch_value("SELECT COUNT(*) FROM GSC_AUDIT_LOG"), audits)
        return ctx.exception


class CreateBookingTests(BookingTestCase):
    def test_creates_header_members_rooms_packages_and_audit(self):
        result = self.book(
            {self.adult: 902, self.kid: 902, self.baby: 902},
            [(self.adult, WATER), (self.adult, INTERNET), (self.kid, WATER)],
        )
        self.assertEqual((result["TRIP_ID"], result["GROUP_NO"]), (SEED_TRIP, 2))  # seed has group 1

        header = fetch_one("SELECT * FROM GSC_TRIP_GROUP WHERE TRIP_ID = %s AND GROUP_NO = 2", [SEED_TRIP])
        self.assertEqual(header["BOOKED_BY_USER_ID"], self.lena.id)
        self.assertEqual(header["BOOKING_STATUS"], "RESERVED")
        self.assertIsNotNone(header["CREATED_AT"])
        self.assertEqual(
            fetch_value("SELECT COUNT(*) FROM GSC_GROUP_MEMBER WHERE TRIP_ID = %s AND GROUP_NO = 2", [SEED_TRIP]), 3
        )
        rooms = fetch_all(
            "SELECT STATEROOM_NO FROM GSC_ROOM_ASSIGNMENT WHERE TRIP_ID = %s AND PASSENGER_ID IN (%s, %s, %s)",
            [SEED_TRIP, self.adult, self.kid, self.baby],
        )
        self.assertEqual({r["STATEROOM_NO"] for r in rooms}, {902})
        self.assertEqual(
            fetch_value(
                "SELECT COUNT(*) FROM GSC_PASSENGER_PKG WHERE TRIP_ID = %s AND PASSENGER_ID IN (%s, %s)",
                [SEED_TRIP, self.adult, self.kid],
            ),
            3,
        )
        # Total equals the balance view, the one billing formula; nothing paid yet.
        bill = fetch_one("SELECT * FROM GSC_V_GROUP_BALANCE WHERE TRIP_ID = %s AND GROUP_NO = 2", [SEED_TRIP])
        self.assertEqual(result["TOTAL_DUE"], bill["Total_Due"])
        self.assertEqual(bill["Payment_Status"], "UNPAID")

        audit = fetch_one(
            "SELECT ACTOR_USER_ID, ACTION_TYPE, NEW_VALUES->>'$.total_due' AS TOTAL FROM GSC_AUDIT_LOG "
            "WHERE ENTITY_TYPE = 'TRIP_GROUP' AND ENTITY_KEY = %s",
            [f"trip={SEED_TRIP};group=2"],
        )
        self.assertEqual((audit["ACTOR_USER_ID"], audit["ACTION_TYPE"]), (self.lena.id, "BOOKING_CREATE"))
        self.assertEqual(audit["TOTAL"], str(result["TOTAL_DUE"]))

    def test_group_numbers_continue_after_canceled_headers(self):
        execute(
            "INSERT INTO GSC_TRIP_GROUP (TRIP_ID, GROUP_NO, BOOKED_BY_USER_ID, BOOKING_STATUS, CREATED_AT, CANCELLED_AT) "
            "VALUES (%s, 2, %s, 'CANCELLED', UTC_TIMESTAMP(), UTC_TIMESTAMP())",
            [SEED_TRIP, self.lena.id],
        )
        self.assertEqual(self.book({self.adult: 902})["GROUP_NO"], 3)  # 2 is never reused

    def test_group_number_limit_is_9999(self):
        execute(
            "INSERT INTO GSC_TRIP_GROUP (TRIP_ID, GROUP_NO, BOOKED_BY_USER_ID, BOOKING_STATUS, CREATED_AT, CANCELLED_AT) "
            "VALUES (%s, 9999, %s, 'CANCELLED', UTC_TIMESTAMP(), UTC_TIMESTAMP())",
            [SEED_TRIP, self.lena.id],
        )
        self.assert_rejected("group_numbers_exhausted", {self.adult: 902})

    def test_rollback_when_the_caller_fails_after_the_procedure(self):
        """The procedure never commits: if anything later in the same unit fails, its rows go too."""
        before = self.booking_rows()

        def work():
            call_procedure("GSC_SP_CREATE_BOOKING", [self.lena.id, SEED_TRIP, f'[{{"passenger_id": {self.adult}, "room_no": 902}}]', "[]"])
            raise RuntimeError("injected failure after the booking was inserted")

        with self.assertRaises(RuntimeError):
            run_transaction(work)
        self.assertEqual(self.booking_rows(), before)


class RejectionTests(BookingTestCase):
    def test_travelers_must_be_own_adult_present_and_not_repeated(self):
        self.assert_rejected("not_your_traveler", {self.adult: 902, 1: 902})  # Maya's passenger
        self.assert_rejected("no_adult", {self.kid: 902, self.baby: 902})
        self.assert_rejected("no_members", {})
        before = self.booking_rows()
        with self.assertRaises(BusinessRuleViolation) as ctx:
            booking.create_booking(
                self.lena.id, SEED_TRIP,
                [{"passenger_id": self.adult, "room_no": 902}, {"passenger_id": self.adult, "room_no": 903}], [],
            )
        self.assertEqual(ctx.exception.code, "duplicate_member")
        self.assertEqual(self.booking_rows(), before)

    def test_traveler_already_on_the_cruise(self):
        self.book({self.adult: 902})
        error = self.assert_rejected("already_on_trip", {self.adult: 903})
        self.assertIn("Lena Park is already booked on this cruise.", error.message)

    def test_rooms_must_be_free_offered_and_big_enough(self):
        error = self.assert_rejected("room_taken", {self.adult: 901})  # Maya's group
        self.assertIn("Room 901", error.message)
        self.assert_rejected("room_capacity", {self.adult: 1001, self.kid: 1001})  # 1 bed, two aged 5+
        self.book({self.adult: 1001, self.baby: 1001})  # an under-5 needs no bed
        execute(
            "DELETE tp FROM GSC_TRIP_STATEROOM_PRICE tp JOIN GSC_STATEROOM r "
            "ON r.TYPE_ID = tp.TYPE_ID AND r.SIDE_CODE = tp.SIDE_CODE "
            "WHERE tp.TRIP_ID = %s AND r.STATEROOM_NO = 903",
            [SEED_TRIP],
        )
        # The adult is booked above, so use a new one for the "not offered" case.
        self.assert_rejected("room_not_offered", {make_traveler(self.lena, "Ada", 30): 903})

    def test_package_rules(self):
        self.assert_rejected("package_age", {self.adult: 902, self.kid: 902}, [(self.kid, BAR)])
        self.assert_rejected("package_age", {self.adult: 902, self.baby: 902}, [(self.baby, WATER)])
        self.assert_rejected("duplicate_package", {self.adult: 902}, [(self.adult, WATER), (self.adult, WATER)])
        self.assert_rejected("package_not_member", {self.adult: 902}, [(self.kid, WATER)])
        self.assert_rejected("package_not_found", {self.adult: 902}, [(self.adult, 99)])
        self.book({self.adult: 902}, [(self.adult, BAR)])  # 40-year-old may buy the bar package

    def test_only_open_trips_and_verified_customers(self):
        self.lena.email_verified = False
        self.lena.save(update_fields=["email_verified"])
        self.assert_rejected("not_allowed", {self.adult: 902})
        groups = ensure_employee_groups()
        staff = User.objects.create_user("fin_book", "finbook@example.test", PASSWORD, account_type=ACCOUNT_EMPLOYEE)
        staff.groups.set([groups[FINANCE_EMPLOYEE]])
        self.assert_rejected("not_allowed", {self.adult: 902}, actor=staff)

        self.lena.email_verified = True
        self.lena.save(update_fields=["email_verified"])
        execute("UPDATE GSC_TRIP SET TRIP_STATUS = 'CLOSED' WHERE TRIP_ID = %s", [SEED_TRIP])
        self.assert_rejected("trip_not_open", {self.adult: 902})

    def test_malformed_member_list(self):
        before = self.booking_rows()
        with self.assertRaises(BusinessRuleViolation) as ctx:
            booking.create_booking(self.lena.id, SEED_TRIP, [{"passenger_id": self.adult}], [])
        self.assertEqual(ctx.exception.code, "bad_request")
        self.assertEqual(self.booking_rows(), before)


class ConcurrencyTests(BookingTestCase):
    """Independent MySQL connections (one per thread), like two browsers confirming at once."""

    def setUp(self):
        super().setUp()
        self.omar = User.objects.create_user("omar", "omar@example.test", PASSWORD, email_verified=True)
        self.omar_adult = make_traveler(self.omar, "Omar", 35)

    def test_same_room_second_booking_waits_then_is_refused(self):
        """Deterministic version of the classroom demo: Lena's transaction holds the trip
        lock; Omar's booking waits on it; when Lena commits, Omar re-checks and loses."""
        lena_inside, lena_commit = threading.Event(), threading.Event()

        def lena():
            with transaction.atomic():
                call_procedure(
                    "GSC_SP_CREATE_BOOKING",
                    [self.lena.id, SEED_TRIP, f'[{{"passenger_id": {self.adult}, "room_no": 902}}]', "[]"],
                )
                lena_inside.set()
                lena_commit.wait(5)

        omar_result = []

        def omar():
            try:
                self.book({self.omar_adult: 902}, actor=self.omar)
                omar_result.append("booked")
            except BusinessRuleViolation as exc:
                omar_result.append(exc.code)

        lena_thread, lena_errors = in_thread(lena)
        self.assertTrue(lena_inside.wait(5))
        omar_thread, omar_errors = in_thread(omar)
        omar_thread.join(0.5)
        self.assertTrue(omar_thread.is_alive(), "Omar should be waiting for the trip row lock")
        lena_commit.set()
        lena_thread.join(5)
        omar_thread.join(10)

        self.assertEqual(lena_errors + omar_errors, [])
        self.assertEqual(omar_result, ["room_taken"])
        owners = fetch_all(
            "SELECT g.BOOKED_BY_USER_ID FROM GSC_ROOM_ASSIGNMENT ra "
            "JOIN GSC_GROUP_MEMBER gm ON gm.TRIP_ID = ra.TRIP_ID AND gm.PASSENGER_ID = ra.PASSENGER_ID "
            "JOIN GSC_TRIP_GROUP g ON g.TRIP_ID = gm.TRIP_ID AND g.GROUP_NO = gm.GROUP_NO "
            "WHERE ra.TRIP_ID = %s AND ra.STATEROOM_NO = 902",
            [SEED_TRIP],
        )
        self.assertEqual([o["BOOKED_BY_USER_ID"] for o in owners], [self.lena.id])

    def test_same_room_started_together_exactly_one_wins(self):
        start = threading.Barrier(2, timeout=5)
        outcomes = []

        def attempt(actor, passenger):
            def run():
                start.wait()
                try:
                    self.book({passenger: 902}, actor=actor)
                    outcomes.append("booked")
                except BusinessRuleViolation as exc:
                    outcomes.append(exc.code)
            return run

        threads = [in_thread(attempt(self.lena, self.adult)), in_thread(attempt(self.omar, self.omar_adult))]
        for thread, _ in threads:
            thread.join(15)
        self.assertEqual([e for _, errs in threads for e in errs], [])
        self.assertEqual(sorted(outcomes), ["booked", "room_taken"])
        self.assertEqual(
            fetch_value("SELECT COUNT(*) FROM GSC_ROOM_ASSIGNMENT WHERE TRIP_ID = %s AND STATEROOM_NO = 902", [SEED_TRIP]),
            1,
        )

    def test_different_rooms_same_trip_get_distinct_group_numbers(self):
        start = threading.Barrier(2, timeout=5)
        groups = []

        def attempt(actor, passenger, room):
            def run():
                start.wait()
                groups.append(self.book({passenger: room}, actor=actor)["GROUP_NO"])
            return run

        threads = [
            in_thread(attempt(self.lena, self.adult, 902)),
            in_thread(attempt(self.omar, self.omar_adult, 903)),
        ]
        for thread, _ in threads:
            thread.join(15)
        self.assertEqual([e for _, errs in threads for e in errs], [])
        self.assertEqual(sorted(groups), [2, 3])

    def test_booking_waits_for_another_transaction_holding_the_trip(self):
        """Any writer holding the trip row (e.g. a payment or cancellation) delays a booking
        until it finishes; the booking then completes normally."""
        holding, release = threading.Event(), threading.Event()

        def holder():
            def work():
                lock_trips([SEED_TRIP])
                holding.set()
                release.wait(5)
            run_transaction(work)

        holder_thread, holder_errors = in_thread(holder)
        self.assertTrue(holding.wait(5))
        result = []
        booker, booker_errors = in_thread(lambda: result.append(self.book({self.adult: 902})))
        booker.join(0.5)
        self.assertTrue(booker.is_alive())
        release.set()
        holder_thread.join(5)
        booker.join(10)
        self.assertEqual(holder_errors + booker_errors, [])
        self.assertEqual(result[0]["GROUP_NO"], 2)


class ConfirmPageTests(BookingTestCase):
    def go_to_review(self):
        self.choose(self.adult, self.baby)
        self.assign({self.adult: 902, self.baby: 902})
        self.client.post(STEP["packages"], {f"pkg_{self.adult}": [str(WATER)]})
        return self.client.get(STEP["review"])

    def test_confirm_creates_the_reservation_and_shows_it(self):
        review = self.go_to_review()
        self.assertContains(review, "Confirm reservation")
        quoted = review.context["summary"]["total"]

        response = self.client.post(f"{BASE}confirm/")
        done_url = f"{BASE}confirmed/2/"
        self.assertRedirects(response, done_url, fetch_redirect_response=False)
        done = self.client.get(done_url)
        self.assertContains(done, "CARE-0101-0002")
        self.assertEqual(done.context["reservation"]["TOTAL_DUE"], quoted)  # quote == saved bill
        self.assertNotIn(str(SEED_TRIP), self.client.session.get("booking_wizard", {}))  # draft cleared

        # A second click (or browser retry) shows the same reservation; nothing new is created.
        before = self.booking_rows()
        self.assertRedirects(self.client.post(f"{BASE}confirm/"), done_url, fetch_redirect_response=False)
        self.assertEqual(self.booking_rows(), before)
        # And it is on the dashboard.
        self.assertContains(self.client.get("/my/dashboard/"), "CARE-0101-0002")

    def test_rejection_sends_the_customer_back_to_the_right_step(self):
        self.go_to_review()
        with mock.patch.object(
            booking, "create_booking",
            side_effect=BusinessRuleViolation("Room 902 was just booked by someone else. Choose another room.", code="room_taken"),
        ):
            response = self.client.post(f"{BASE}confirm/", follow=True)
        self.assertEqual(response.redirect_chain[0][0], STEP["rooms"])
        self.assertContains(response, "Room 902 was just booked by someone else.")

    def test_room_taken_before_confirm_is_caught_and_explained(self):
        self.go_to_review()
        self.book({make_traveler(self.lena, "Other", 30): 902})  # 902 goes to another group first
        response = self.client.post(f"{BASE}confirm/", follow=True)
        self.assertEqual(response.redirect_chain[-1][0], STEP["rooms"])
        self.assertContains(response, "Room 902 was just booked by someone else.")
        self.assertEqual(
            fetch_value("SELECT COUNT(*) FROM GSC_GROUP_MEMBER WHERE TRIP_ID = %s AND PASSENGER_ID = %s", [SEED_TRIP, self.adult]),
            0,
        )

    def test_access_rules(self):
        self.go_to_review()
        self.assertEqual(self.client.get(f"{BASE}confirm/").status_code, 405)  # POST only

        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.lena)
        self.assertEqual(csrf_client.post(f"{BASE}confirm/").status_code, 403)

        self.client.post(f"{BASE}confirm/")
        other = User.objects.create_user("omar", "omar@example.test", PASSWORD, email_verified=True)
        self.client.force_login(other)
        self.assertEqual(self.client.get(f"{BASE}confirmed/2/").status_code, 404)  # not Omar's
        self.assertEqual(self.client.get(f"{BASE}confirmed/1/").status_code, 404)  # Maya's

        self.client.logout()
        response = self.client.post(f"{BASE}confirm/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])
