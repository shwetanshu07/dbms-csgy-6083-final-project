"""CUS-05: reservation pages, cancel and add packages, on real MySQL.

Seed: cruise 101 has Maya's group 1 (Maya 36, Daniel 38, Lily 3) in room 901, with
payments, so it is "paid": she may add packages but not cancel. Lena (from the wizard
tests) books unpaid groups of her own here.
"""

import threading

from django.contrib.auth import get_user_model
from django.test import Client

from core.db import execute, fetch_one, fetch_value
from core.errors import BusinessRuleViolation
from core.test_transactions import in_thread
from cruises.tests import SEED_TRIP

from . import booking, reservation_views
from .test_booking import BookingTestCase, make_traveler
from .test_wizard import BAR, DINING, INTERNET, PASSWORD, WATER

User = get_user_model()
TAMPERED_HTML = reservation_views.TAMPERED.replace("'", "&#x27;")
MAYA, DANIEL, LILY = 1, 2, 3  # seed passenger ids


def url(group_no, action=""):
    return f"/my/reservations/{SEED_TRIP}/{group_no}/{action + '/' if action else ''}"


def group_row(group_no):
    return fetch_one(
        "SELECT BOOKING_STATUS, CANCELLED_AT FROM GSC_TRIP_GROUP WHERE TRIP_ID = %s AND GROUP_NO = %s",
        [SEED_TRIP, group_no],
    )


def total_due(group_no):
    return fetch_value(
        "SELECT Total_Due FROM GSC_V_GROUP_BALANCE WHERE TRIP_ID = %s AND GROUP_NO = %s", [SEED_TRIP, group_no]
    )


def last_audit(action):
    return fetch_one(
        "SELECT ACTOR_USER_ID, ENTITY_KEY, OLD_VALUES, NEW_VALUES FROM GSC_AUDIT_LOG "
        "WHERE ACTION_TYPE = %s ORDER BY AUDIT_ID DESC LIMIT 1",
        [action],
    )


class ReservationTestCase(BookingTestCase):
    def setUp(self):
        super().setUp()
        self.maya = User.objects.get(username="maya")

    def lena_group(self, packages=()):
        """Lena's unpaid group 2: adult and baby in room 902."""
        return self.book({self.adult: 902, self.baby: 902}, packages)["GROUP_NO"]

    def assert_change_rejected(self, code, call):
        before = self.booking_rows()
        audits = fetch_value("SELECT COUNT(*) FROM GSC_AUDIT_LOG")
        with self.assertRaises(BusinessRuleViolation) as ctx:
            call()
        self.assertEqual(ctx.exception.code, code, ctx.exception.message)
        self.assertEqual(self.booking_rows(), before)
        self.assertEqual(fetch_value("SELECT COUNT(*) FROM GSC_AUDIT_LOG"), audits)


class CancelProcedureTests(ReservationTestCase):
    def test_cancel_keeps_header_removes_children_and_frees_rooms(self):
        group = self.lena_group([(self.adult, WATER)])
        booking.cancel_booking(self.lena.id, SEED_TRIP, group)

        header = group_row(group)
        self.assertEqual(header["BOOKING_STATUS"], "CANCELLED")
        self.assertIsNotNone(header["CANCELLED_AT"])
        for table in ("GSC_GROUP_MEMBER", "GSC_ROOM_ASSIGNMENT", "GSC_PASSENGER_PKG"):
            self.assertEqual(
                fetch_value(
                    f"SELECT COUNT(*) FROM {table} WHERE TRIP_ID = %s AND PASSENGER_ID IN (%s, %s)",
                    [SEED_TRIP, self.adult, self.baby],
                ),
                0,
                table,
            )
        # The audit snapshot keeps who was in which room with which packages (docs/01 B8).
        audit = last_audit("BOOKING_CANCEL")
        self.assertEqual(audit["ACTOR_USER_ID"], self.lena.id)
        self.assertEqual(audit["ENTITY_KEY"], f"trip={SEED_TRIP};group={group}")
        self.assertIn(f'"room_no": 902', audit["OLD_VALUES"])
        self.assertIn(f'"package_id": {WATER}', audit["OLD_VALUES"])
        self.assertIn("total_due", audit["OLD_VALUES"])

        # Rooms are free and the same travelers can book again, under a new number.
        again = self.book({self.adult: 902, self.baby: 902})
        self.assertEqual(again["GROUP_NO"], group + 1)

    def test_paid_reservation_cannot_be_canceled(self):
        self.assert_change_rejected("paid_no_cancel", lambda: booking.cancel_booking(self.maya.id, SEED_TRIP, 1))
        self.assertEqual(group_row(1)["BOOKING_STATUS"], "RESERVED")

    def test_only_the_owner_and_only_once(self):
        group = self.lena_group()
        self.assert_change_rejected(
            "reservation_not_found", lambda: booking.cancel_booking(self.maya.id, SEED_TRIP, group)
        )
        self.assert_change_rejected(
            "reservation_not_found", lambda: booking.cancel_booking(self.lena.id, SEED_TRIP, 77)
        )
        booking.cancel_booking(self.lena.id, SEED_TRIP, group)
        self.assert_change_rejected(
            "reservation_canceled", lambda: booking.cancel_booking(self.lena.id, SEED_TRIP, group)
        )

    def test_closed_sales_still_allow_cancel_but_completed_trips_do_not(self):
        group = self.lena_group()
        execute("UPDATE GSC_TRIP SET TRIP_STATUS = 'COMPLETED' WHERE TRIP_ID = %s", [SEED_TRIP])
        self.assert_change_rejected("changes_closed", lambda: booking.cancel_booking(self.lena.id, SEED_TRIP, group))
        execute("UPDATE GSC_TRIP SET TRIP_STATUS = 'CLOSED' WHERE TRIP_ID = %s", [SEED_TRIP])
        booking.cancel_booking(self.lena.id, SEED_TRIP, group)
        self.assertEqual(group_row(group)["BOOKING_STATUS"], "CANCELLED")


class AddPackagesProcedureTests(ReservationTestCase):
    def test_paid_reservation_can_add_packages(self):
        before = total_due(1)
        result = booking.add_packages(self.maya.id, SEED_TRIP, 1, [{"passenger_id": DANIEL, "package_id": WATER}])
        self.assertEqual(result["TOTAL_DUE"], before + 280)  # $40 x 7 nights
        self.assertEqual(total_due(1), result["TOTAL_DUE"])
        audit = last_audit("PACKAGE_ADD")
        self.assertEqual(audit["ACTOR_USER_ID"], self.maya.id)
        self.assertIn(f'"package_id": {WATER}', audit["NEW_VALUES"])

    def test_package_rules(self):
        add = lambda pid, pkg, actor=None: booking.add_packages(  # noqa: E731
            (actor or self.maya).id, SEED_TRIP, 1, [{"passenger_id": pid, "package_id": pkg}]
        )
        self.assert_change_rejected("package_owned", lambda: add(DANIEL, DINING))  # seed has it
        self.assert_change_rejected("package_age", lambda: add(LILY, WATER))  # 3 years old
        self.assert_change_rejected("package_not_member", lambda: add(self.adult, WATER))
        self.assert_change_rejected("package_not_found", lambda: add(DANIEL, 99))
        self.assert_change_rejected(
            "no_packages", lambda: booking.add_packages(self.maya.id, SEED_TRIP, 1, [])
        )
        self.assert_change_rejected("reservation_not_found", lambda: add(DANIEL, WATER, actor=self.lena))

    def test_canceled_reservation_cannot_get_packages(self):
        group = self.lena_group()
        booking.cancel_booking(self.lena.id, SEED_TRIP, group)
        self.assert_change_rejected(
            "reservation_canceled",
            lambda: booking.add_packages(self.lena.id, SEED_TRIP, group, [{"passenger_id": self.adult, "package_id": WATER}]),
        )


class ConcurrencyTests(ReservationTestCase):
    def test_booking_waits_for_a_cancel_then_gets_the_freed_room(self):
        """Lena's cancel holds the trip lock; Omar's booking of the same room waits, then
        sees the room free (it re-checks after the lock) and succeeds."""
        group = self.lena_group()
        omar = User.objects.create_user("omar", "omar@example.test", PASSWORD, email_verified=True)
        omar_adult = make_traveler(omar, "Omar", 35)
        canceled, release = threading.Event(), threading.Event()

        def lena_cancels():
            from django.db import transaction

            from core.db import call_procedure

            with transaction.atomic():
                call_procedure("GSC_SP_CANCEL_BOOKING", [self.lena.id, SEED_TRIP, group])
                canceled.set()
                release.wait(5)

        result = []
        lena_thread, lena_errors = in_thread(lena_cancels)
        self.assertTrue(canceled.wait(5))
        omar_thread, omar_errors = in_thread(lambda: result.append(self.book({omar_adult: 902}, actor=omar)))
        omar_thread.join(0.5)
        self.assertTrue(omar_thread.is_alive(), "Omar should wait for the trip lock")
        release.set()
        lena_thread.join(5)
        omar_thread.join(10)
        self.assertEqual(lena_errors + omar_errors, [])
        self.assertEqual(result[0]["GROUP_NO"], group + 1)

    def test_same_package_added_twice_at_once_only_once(self):
        start = threading.Barrier(2, timeout=5)
        outcomes = []

        def attempt():
            start.wait()
            try:
                booking.add_packages(self.maya.id, SEED_TRIP, 1, [{"passenger_id": DANIEL, "package_id": BAR}])
                outcomes.append("added")
            except BusinessRuleViolation as exc:
                outcomes.append(exc.code)

        threads = [in_thread(attempt), in_thread(attempt)]
        for thread, _ in threads:
            thread.join(15)
        self.assertEqual([e for _, errs in threads for e in errs], [])
        self.assertEqual(sorted(outcomes), ["added", "package_owned"])


class ReservationPageTests(ReservationTestCase):
    def test_list_and_detail_for_the_owner_only(self):
        group = self.lena_group([(self.adult, INTERNET)])
        listing = self.client.get("/my/reservations/")
        self.assertContains(listing, f"CARE-0101-{group:04d}")
        self.assertNotContains(listing, "CARE-0101-0001")  # Maya's

        detail = self.client.get(url(group))
        self.assertContains(detail, "Lena Park")
        self.assertContains(detail, "Cancel reservation")
        self.assertContains(detail, "Add packages")
        # Itemized lines add up to the bill from the view.
        self.assertEqual(detail.context["summary"]["total"], detail.context["reservation"]["TOTAL_DUE"])

        self.assertEqual(self.client.get(url(1)).status_code, 404)
        self.assertEqual(self.client.get(url(1, "cancel")).status_code, 404)
        self.assertEqual(self.client.post(url(1, "packages"), {f"pkg_{DANIEL}": [str(WATER)]}).status_code, 404)

    def test_paid_reservation_offers_add_packages_only(self):
        self.client.force_login(self.maya)
        detail = self.client.get(url(1))
        self.assertEqual(detail.context["summary"]["total"], detail.context["reservation"]["TOTAL_DUE"])
        self.assertIsNone(detail.context["cancel_url"])
        self.assertIsNotNone(detail.context["add_packages_url"])
        self.assertContains(self.client.get(url(1, "cancel")), "Refunds are not offered")

        response = self.client.post(url(1, "cancel"), follow=True)  # a hand-made POST
        self.assertContains(response, "cannot be canceled")
        self.assertEqual(group_row(1)["BOOKING_STATUS"], "RESERVED")

    def test_cancel_flow(self):
        group = self.lena_group()
        self.assertContains(self.client.get(url(group, "cancel")), "Keep reservation")
        response = self.client.post(url(group, "cancel"), follow=True)
        self.assertEqual(response.redirect_chain[-1][0], url(group))
        self.assertContains(response, "is canceled")
        self.assertContains(response, "Canceled on")
        self.assertIsNone(response.context["cancel_url"])
        self.assertIsNone(response.context["add_packages_url"])
        self.assertEqual(self.client.get(url(group, "packages")).status_code, 302)  # back to detail

    def test_add_packages_flow(self):
        self.client.force_login(self.maya)
        page = self.client.get(url(1, "packages"))
        self.assertContains(page, "Already included")
        before = total_due(1)
        response = self.client.post(url(1, "packages"), {f"pkg_{DANIEL}": [str(WATER)], f"pkg_{MAYA}": [str(BAR)]}, follow=True)
        self.assertEqual(response.redirect_chain[-1][0], url(1))
        self.assertContains(response, "Added 2 packages")
        self.assertEqual(total_due(1), before + 280 + 560)

    def test_add_packages_rejects_tampering_and_empty(self):
        self.client.force_login(self.maya)
        before = self.booking_rows()
        self.assertContains(self.client.post(url(1, "packages"), {f"pkg_{LILY}": [str(WATER)]}), TAMPERED_HTML)
        self.assertContains(self.client.post(url(1, "packages"), {f"pkg_{DANIEL}": [str(DINING)]}), TAMPERED_HTML)
        self.assertContains(self.client.post(url(1, "packages"), {f"pkg_{DANIEL}": ["x"]}), TAMPERED_HTML)
        self.assertContains(self.client.post(url(1, "packages"), {}), "Choose at least one package to add.")
        self.assertEqual(self.booking_rows(), before)

    def test_changes_need_csrf_and_login(self):
        group = self.lena_group()
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.lena)
        self.assertEqual(csrf_client.post(url(group, "cancel")).status_code, 403)
        self.client.logout()
        response = self.client.post(url(group, "cancel"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])
        self.assertEqual(group_row(group)["BOOKING_STATUS"], "RESERVED")

    def test_dashboard_and_confirmation_link_to_the_detail(self):
        group = self.lena_group()
        self.assertContains(self.client.get("/my/dashboard/"), url(group))
        self.assertContains(self.client.get(f"/my/book/{SEED_TRIP}/confirmed/{group}/"), "View reservation")
