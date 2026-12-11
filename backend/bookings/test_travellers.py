"""CUS-02: traveller profiles, against the development seed.

Maya manages passengers 1-3, all members of reservation 101/1, so their dates of birth
are locked and they cannot be deleted.
"""

import datetime
import threading

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client

from accounts.roles import ACCOUNT_EMPLOYEE, OPERATIONS_MANAGER
from accounts.services import ensure_employee_groups
from core.db import execute, fetch_one, fetch_value
from core.errors import NotFound, ValidationFailed
from core.test_transactions import in_thread
from core.transactions import lock_passengers
from cruises.tests import SEED_TRIP, SeededTestCase

from . import travellers

User = get_user_model()
LIST = "/my/travellers/"
ADD = "/my/travellers/add/"
PASSWORD = "Sea-Breeze-2026!"

VALID = {
    "first_name": "Ana",
    "middle_name": "",
    "last_name": "Ruiz",
    "dob": "1995-06-01",
    "gender": "F",
    "nationality": "es",  # lower case is accepted and stored upper case
    "street_address": "1 Harbour Road",
    "city": "Valencia",
    "state": "Valencia",
    "postal_code": "46001",
    "country_code": "es",
    "email": "",
    "phone": "",
}


def edit_url(pid):
    return f"/my/travellers/{pid}/edit/"


def delete_url(pid):
    return f"/my/travellers/{pid}/delete/"


class TravellerTestCase(SeededTestCase):
    def setUp(self):
        super().setUp()
        self.maya = User.objects.get(username="maya")
        self.client.force_login(self.maya)

    def add(self, **changes):
        return self.client.post(ADD, {**VALID, **changes})

    def passenger(self, **where):
        return fetch_one(
            "SELECT * FROM GSC_PASSENGER WHERE FIRST_NAME = %s AND LAST_NAME = %s",
            [where.get("first", "Ana"), where.get("last", "Ruiz")],
        )

    def new_traveller(self) -> int:
        self.assertEqual(self.add().status_code, 302)
        return self.passenger()["PASSENGER_ID"]


class ListTests(TravellerTestCase):
    def test_lists_own_travellers_with_age_and_reservations(self):
        response = self.client.get(LIST)
        self.assertEqual(response.status_code, 200)
        rows = list(response.context["page"])
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(r["RESERVATION_COUNT"] == 1 for r in rows))
        self.assertContains(response, "Maya Chen")
        # Booked travellers get no Delete button.
        self.assertNotContains(response, delete_url(rows[0]["PASSENGER_ID"]))

    def test_other_customer_sees_an_empty_list(self):
        lena = User.objects.create_user("lena", "lena@example.test", PASSWORD)
        self.client.force_login(lena)
        response = self.client.get(LIST)
        self.assertEqual(response.context["total"], 0)
        self.assertContains(response, "You haven't saved any travellers yet.")
        self.assertNotContains(response, "Maya Chen")


class AddTests(TravellerTestCase):
    def test_valid_profile_is_saved_for_this_customer_with_audit(self):
        response = self.add()
        self.assertRedirects(response, LIST, fetch_redirect_response=False)
        row = self.passenger()
        self.assertEqual(row["MANAGED_BY_USER_ID"], self.maya.id)
        self.assertEqual((row["NATIONALITY"], row["COUNTRY_CODE"]), ("ES", "ES"))
        self.assertIsNone(row["MIDDLE_NAME"])  # blank optional fields are NULL
        self.assertIsNone(row["EMAIL"])
        audit = fetch_one(
            "SELECT ACTOR_USER_ID, ACTION_TYPE, NEW_VALUES FROM GSC_AUDIT_LOG WHERE ENTITY_KEY = %s",
            [f"passenger={row['PASSENGER_ID']}"],
        )
        self.assertEqual((audit["ACTOR_USER_ID"], audit["ACTION_TYPE"]), (self.maya.id, "TRAVELLER_CREATE"))
        self.assertNotIn("Ruiz", audit["NEW_VALUES"])  # field names only, no personal data

    def test_owner_and_id_in_the_post_are_ignored(self):
        lena = User.objects.create_user("lena", "lena@example.test", PASSWORD)
        self.add(managed_by_user_id=lena.id, MANAGED_BY_USER_ID=lena.id, passenger_id=99)
        row = self.passenger()
        self.assertEqual(row["MANAGED_BY_USER_ID"], self.maya.id)
        self.assertNotEqual(row["PASSENGER_ID"], 99)

    def test_invalid_values_are_rejected_with_field_errors(self):
        cases = {
            "dob": "2999-01-01",
            "email": "ana@localhost",  # the database CHECK needs a dot in the domain
            "phone": "12",
            "nationality": "E1",
            "country_code": "ESP",
            "gender": "X",
            "first_name": "",
            "postal_code": "12345678901",
        }
        for field, value in cases.items():
            with self.subTest(field=field):
                response = self.add(**{field: value})
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context["form"].errors)
        self.assertIsNone(self.passenger())

    def test_optional_contact_details_are_kept(self):
        self.add(email="ana@example.com", phone="+34 600 123 456", middle_name="Lucia")
        row = self.passenger()
        self.assertEqual((row["EMAIL"], row["PHONE"], row["MIDDLE_NAME"]), ("ana@example.com", "+34 600 123 456", "Lucia"))

    def test_returns_to_a_safe_next_page_only(self):
        response = self.client.post(f"{ADD}?next=/my/dashboard/", VALID)
        self.assertRedirects(response, "/my/dashboard/", fetch_redirect_response=False)
        for bad in ("https://evil.example/", "//evil.example/", "/accounts/logout/"):
            response = self.client.post(ADD, {**VALID, "first_name": "Bo", "next": bad})
            self.assertRedirects(response, LIST, fetch_redirect_response=False)

    def test_script_in_a_name_is_escaped(self):
        self.add(first_name="<script>alert(1)</script>")
        response = self.client.get(LIST)
        self.assertNotContains(response, "<script>alert(1)</script>")
        self.assertContains(response, "&lt;script&gt;")


class EditTests(TravellerTestCase):
    def form_data(self, pid, **changes):
        row = fetch_one("SELECT * FROM GSC_PASSENGER WHERE PASSENGER_ID = %s", [pid])
        data = {field: row[col] or "" for field, col in travellers.COLUMNS.items()}
        data["dob"] = row["DOB"].isoformat()
        return {**data, **changes}

    def test_booked_traveller_name_changes_but_dob_stays(self):
        response = self.client.get(edit_url(1))
        self.assertContains(response, "Locked because this traveller is on a reservation")
        response = self.client.post(edit_url(1), self.form_data(1, first_name="Mai", dob="2000-01-01"))
        self.assertRedirects(response, LIST, fetch_redirect_response=False)
        row = fetch_one("SELECT FIRST_NAME, DOB FROM GSC_PASSENGER WHERE PASSENGER_ID = 1", [])
        self.assertEqual(row["FIRST_NAME"], "Mai")
        self.assertEqual(row["DOB"].isoformat(), "1990-03-20")  # disabled field: post ignored

    def test_service_refuses_dob_change_for_booked_traveller(self):
        data = self.form_data(1)
        data["dob"] = datetime.date(2000, 1, 1)
        with self.assertRaises(ValidationFailed):
            travellers.update_traveller(self.maya.id, 1, data)

    def test_unbooked_traveller_dob_can_change_and_is_audited(self):
        pid = self.new_traveller()
        response = self.client.post(edit_url(pid), self.form_data(pid, dob="1996-07-02"))
        self.assertRedirects(response, LIST, fetch_redirect_response=False)
        self.assertEqual(self.passenger()["DOB"].isoformat(), "1996-07-02")
        self.assertEqual(
            fetch_value(
                "SELECT NEW_VALUES->>'$.changed_fields[0]' FROM GSC_AUDIT_LOG "
                "WHERE ACTION_TYPE = 'TRAVELLER_UPDATE' AND ENTITY_KEY = %s",
                [f"passenger={pid}"],
            ),
            "dob",
        )

    def test_saving_without_changes_writes_nothing(self):
        pid = self.new_traveller()
        before = fetch_value("SELECT COUNT(*) FROM GSC_AUDIT_LOG")
        self.client.post(edit_url(pid), self.form_data(pid))
        self.assertEqual(fetch_value("SELECT COUNT(*) FROM GSC_AUDIT_LOG"), before)


class DeleteTests(TravellerTestCase):
    def test_unbooked_traveller_is_deleted_after_confirmation(self):
        pid = self.new_traveller()
        self.assertContains(self.client.get(delete_url(pid)), "Delete traveller")
        self.assertIsNotNone(self.passenger())  # GET only asks
        response = self.client.post(delete_url(pid))
        self.assertRedirects(response, LIST, fetch_redirect_response=False)
        self.assertIsNone(self.passenger())
        self.assertEqual(
            fetch_value(
                "SELECT COUNT(*) FROM GSC_AUDIT_LOG WHERE ACTION_TYPE = 'TRAVELLER_DELETE' AND ENTITY_KEY = %s",
                [f"passenger={pid}"],
            ),
            1,
        )

    def test_booked_traveller_cannot_be_deleted(self):
        response = self.client.post(delete_url(1), follow=True)
        self.assertEqual([str(m) for m in response.context["messages"]], [travellers.IN_USE])
        self.assertEqual(fetch_value("SELECT COUNT(*) FROM GSC_PASSENGER WHERE PASSENGER_ID = 1"), 1)

    def test_traveller_freed_by_a_cancelled_reservation_can_be_deleted(self):
        # Cancellation removes the members (docs/01 B5); simulate its effect on the seed.
        for table in ("GSC_PASSENGER_PKG", "GSC_ROOM_ASSIGNMENT", "GSC_GROUP_MEMBER"):
            execute(f"DELETE FROM {table} WHERE TRIP_ID = %s AND PASSENGER_ID = 3", [SEED_TRIP])
        response = self.client.post(delete_url(3))
        self.assertRedirects(response, LIST, fetch_redirect_response=False)
        self.assertEqual(fetch_value("SELECT COUNT(*) FROM GSC_PASSENGER WHERE PASSENGER_ID = 3"), 0)


class AccessTests(TravellerTestCase):
    def test_other_customers_get_404_and_change_nothing(self):
        lena = User.objects.create_user("lena", "lena@example.test", PASSWORD)
        self.client.force_login(lena)
        for url in (edit_url(1), delete_url(1), edit_url(999999)):
            self.assertEqual(self.client.get(url).status_code, 404, url)
        self.assertEqual(self.client.post(edit_url(1), {**VALID}).status_code, 404)
        self.assertEqual(self.client.post(delete_url(1)).status_code, 404)
        self.assertEqual(fetch_value("SELECT FIRST_NAME FROM GSC_PASSENGER WHERE PASSENGER_ID = 1"), "Maya")
        with self.assertRaises(NotFound):  # the service checks ownership too
            travellers.delete_traveller(lena.id, 1)

    def test_guests_and_staff_are_kept_out(self):
        self.client.logout()
        for url in (LIST, ADD, edit_url(1), delete_url(1)):
            self.assertEqual(self.client.get(url).status_code, 302, url)
            self.assertEqual(self.client.post(url).status_code, 302, url)
        groups = ensure_employee_groups()
        ops = User.objects.create_user("ops_trav", "opstrav@example.test", PASSWORD, account_type=ACCOUNT_EMPLOYEE)
        ops.groups.set([groups[OPERATIONS_MANAGER]])
        self.client.force_login(ops)
        for url in (LIST, ADD, edit_url(1), delete_url(1)):
            self.assertEqual(self.client.get(url).status_code, 403, url)
            self.assertEqual(self.client.post(url).status_code, 403, url)

    def test_forms_need_a_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.maya)
        self.assertEqual(client.post(ADD, VALID).status_code, 403)


class ConcurrencyTests(TravellerTestCase):
    def test_dob_change_waits_for_a_booking_then_is_refused(self):
        """A booking holds the passenger lock and adds the traveller; the edit waits on the
        lock, then sees the new membership and refuses the date-of-birth change."""
        pid = self.new_traveller()
        holding, release = threading.Event(), threading.Event()

        def booking():
            with transaction.atomic():
                lock_passengers([pid])
                execute(
                    "INSERT INTO GSC_TRIP_GROUP (TRIP_ID, GROUP_NO, BOOKED_BY_USER_ID, CREATED_AT) "
                    "VALUES (%s, 2, %s, UTC_TIMESTAMP())",
                    [SEED_TRIP, self.maya.id],
                )
                execute(
                    "INSERT INTO GSC_GROUP_MEMBER (TRIP_ID, PASSENGER_ID, GROUP_NO) VALUES (%s, %s, 2)",
                    [SEED_TRIP, pid],
                )
                holding.set()
                release.wait(5)

        thread, errors = in_thread(booking)
        self.assertTrue(holding.wait(5))
        data = {field: self.passenger()[col] for field, col in travellers.COLUMNS.items()}
        data["dob"] = datetime.date(1999, 1, 1)
        outcome = []

        def edit():
            try:
                travellers.update_traveller(self.maya.id, pid, data)
                outcome.append("saved")
            except ValidationFailed as exc:
                outcome.append(exc.code)

        edit_thread, edit_errors = in_thread(edit)
        edit_thread.join(0.5)
        self.assertTrue(edit_thread.is_alive())  # blocked on the passenger row lock
        release.set()
        thread.join(5)
        edit_thread.join(10)
        self.assertEqual(errors + edit_errors, [])
        self.assertEqual(outcome, ["dob_locked"])
        self.assertEqual(self.passenger()["DOB"].isoformat(), "1995-06-01")
