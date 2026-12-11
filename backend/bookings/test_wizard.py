"""CUS-03: booking wizard (session-only steps and server-side quote), on the seed cruise.

Lena is a fresh verified customer with an adult, a 6-year-old and a 3-year-old. Maya's
three seed travellers are already booked on cruise 101.
"""

import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model

from accounts.roles import ACCOUNT_EMPLOYEE, FINANCE_EMPLOYEE
from accounts.services import ensure_employee_groups
from core.db import execute, fetch_all, fetch_value
from cruises.tests import SEED_TRIP, SeededTestCase

from . import billing, travellers, wizard, wizard_views

User = get_user_model()
PASSWORD = "Sea-Breeze-2026!"
BASE = f"/my/book/{SEED_TRIP}/"
STEP = {name: f"{BASE}{name}/" for name in ("travellers", "rooms", "packages", "review")}
WATER, BAR, INTERNET, DINING = 1, 2, 3, 5

TAMPERED_HTML = wizard_views.TAMPERED.replace("'", "&#x27;")  # as escaped in the page

TABLES_A_BOOKING_WRITES = (
    "GSC_TRIP_GROUP",
    "GSC_GROUP_MEMBER",
    "GSC_ROOM_ASSIGNMENT",
    "GSC_PASSENGER_PKG",
)


class BillingFormulaTests(SeededTestCase):
    def test_documented_example_from_the_spec(self):
        # docs/01 B7: 7 nights, two adults + a 3-year-old at $115, two water packages and
        # one internet package -> room $1,610, packages $710, total $2,320.
        water = {"name": "Water", "price": Decimal("40.00"), "basis": "PER_NIGHT"}
        internet = {"name": "Internet", "price": Decimal("150.00"), "basis": "PER_TRIP"}
        fare = Decimal("115.00")
        result = billing.quote(
            7,
            [
                {"name": "A", "age": 40, "nightly_fare": fare, "packages": [water, internet]},
                {"name": "B", "age": 38, "nightly_fare": fare, "packages": [water]},
                {"name": "C", "age": 3, "nightly_fare": fare, "packages": []},
            ],
        )
        self.assertEqual(result["room_total"], Decimal("1610.00"))
        self.assertEqual(result["package_total"], Decimal("710.00"))
        self.assertEqual(result["total"], Decimal("2320.00"))
        self.assertTrue(result["lines"][2]["free_fare"])

    def test_quote_matches_the_balance_view_for_the_seed_reservation(self):
        """The wizard's Python formula and GSC_V_GROUP_BALANCE give the same bill."""
        members = fetch_all(
            "SELECT gm.PASSENGER_ID, GSC_FN_AGE_AT_DATE(p.DOB, DATE(ts.SAIL_DT)) AS AGE, "
            "       tp.PRICE AS FARE, ts.NIGHTS "
            "FROM GSC_GROUP_MEMBER gm "
            "JOIN GSC_PASSENGER p ON p.PASSENGER_ID = gm.PASSENGER_ID "
            "JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = gm.TRIP_ID "
            "JOIN GSC_ROOM_ASSIGNMENT ra ON ra.TRIP_ID = gm.TRIP_ID AND ra.PASSENGER_ID = gm.PASSENGER_ID "
            "JOIN GSC_STATEROOM r ON r.STATEROOM_NO = ra.STATEROOM_NO "
            "JOIN GSC_TRIP_STATEROOM_PRICE tp ON tp.TRIP_ID = gm.TRIP_ID "
            "     AND tp.TYPE_ID = r.TYPE_ID AND tp.SIDE_CODE = r.SIDE_CODE "
            "WHERE gm.TRIP_ID = %s AND gm.GROUP_NO = 1",
            [SEED_TRIP],
        )
        packages = fetch_all(
            "SELECT pp.PASSENGER_ID, k.PACKAGE_NAME, k.PRICE, k.CHARGE_BASIS FROM GSC_PASSENGER_PKG pp "
            "JOIN GSC_PKG k ON k.PACKAGE_ID = pp.PACKAGE_ID WHERE pp.TRIP_ID = %s",
            [SEED_TRIP],
        )
        result = billing.quote(
            members[0]["NIGHTS"],
            [
                {
                    "name": str(m["PASSENGER_ID"]),
                    "age": m["AGE"],
                    "nightly_fare": m["FARE"],
                    "packages": [
                        {"name": k["PACKAGE_NAME"], "price": k["PRICE"], "basis": k["CHARGE_BASIS"]}
                        for k in packages
                        if k["PASSENGER_ID"] == m["PASSENGER_ID"]
                    ],
                }
                for m in members
            ],
        )
        view = fetch_all(
            "SELECT Room_Total, Package_Total, Total_Due FROM GSC_V_GROUP_BALANCE "
            "WHERE TRIP_ID = %s AND GROUP_NO = 1",
            [SEED_TRIP],
        )[0]
        self.assertEqual(result["room_total"], view["Room_Total"])
        self.assertEqual(result["package_total"], view["Package_Total"])
        self.assertEqual(result["total"], view["Total_Due"])


class WizardTestCase(SeededTestCase):
    def setUp(self):
        super().setUp()
        self.lena = User.objects.create_user(
            "lena", "lena@example.test", PASSWORD, first_name="Lena", email_verified=True
        )
        sail = fetch_value("SELECT DATE(SAIL_DT) FROM GSC_V_TRIP_SUMMARY WHERE TRIP_ID = %s", [SEED_TRIP])
        self.adult = self.traveller("Lena", sail, 40)
        self.kid = self.traveller("Kai", sail, 6)
        self.baby = self.traveller("Bea", sail, 3)
        self.client.force_login(self.lena)

    def traveller(self, name, sail, age):
        # Born the day before the sailing date `age` years earlier: exactly `age` at sailing.
        dob = sail.replace(year=sail.year - age) - datetime.timedelta(days=1)
        return travellers.create_traveller(
            self.lena.id,
            {
                "first_name": name, "middle_name": None, "last_name": "Park", "dob": dob,
                "gender": "F", "nationality": "US", "street_address": "5 Elm St", "city": "Austin",
                "state": "TX", "postal_code": "73301", "country_code": "US", "email": None, "phone": None,
            },
        )

    def booking_rows(self):
        return {t: fetch_value(f"SELECT COUNT(*) FROM {t}") for t in TABLES_A_BOOKING_WRITES}

    def choose(self, *pids):
        return self.client.post(STEP["travellers"], {"traveller": [str(p) for p in pids]})

    def assign(self, rooms):
        return self.client.post(STEP["rooms"], {f"room_{p}": str(r) for p, r in rooms.items()})

    def draft(self):
        return self.client.session[wizard.SESSION_KEY][str(SEED_TRIP)]


class HappyPathTests(WizardTestCase):
    def test_full_wizard_builds_an_itemized_quote_and_writes_nothing(self):
        before = self.booking_rows()
        self.assertRedirects(self.client.get(BASE), STEP["travellers"], fetch_redirect_response=False)

        page = self.client.get(STEP["travellers"])
        self.assertContains(page, "Free fare")  # the 3-year-old
        self.assertRedirects(self.choose(self.adult, self.kid, self.baby), STEP["rooms"], fetch_redirect_response=False)

        # Room 902 has 2 beds: the adult and the 6-year-old use them; the baby needs none.
        response = self.assign({self.adult: 902, self.kid: 902, self.baby: 902})
        self.assertRedirects(response, STEP["packages"], fetch_redirect_response=False)

        response = self.client.post(
            STEP["packages"], {f"pkg_{self.adult}": [str(WATER), str(INTERNET)], f"pkg_{self.kid}": [str(WATER)]}
        )
        self.assertRedirects(response, STEP["review"], fetch_redirect_response=False)

        review = self.client.get(STEP["review"])
        summary = review.context["summary"]
        nights = review.context["trip"]["NIGHTS"]
        fare = fetch_value(
            "SELECT tp.PRICE FROM GSC_TRIP_STATEROOM_PRICE tp JOIN GSC_STATEROOM r "
            "ON r.TYPE_ID = tp.TYPE_ID AND r.SIDE_CODE = tp.SIDE_CODE WHERE tp.TRIP_ID = %s AND r.STATEROOM_NO = 902",
            [SEED_TRIP],
        )
        self.assertEqual(summary["room_total"], fare * nights * 2)  # baby sails free
        self.assertEqual(summary["package_total"], Decimal("40.00") * nights * 2 + Decimal("150.00"))
        self.assertEqual(summary["total"], summary["room_total"] + summary["package_total"])
        self.assertContains(review, f"${summary['total']:,.2f}")

        self.assertEqual(
            self.draft(),
            {
                "travellers": [self.baby, self.kid, self.adult],  # sorted by name: Bea, Kai, Lena
                "rooms": {str(self.adult): 902, str(self.kid): 902, str(self.baby): 902},
                "packages": {str(self.adult): [WATER, INTERNET], str(self.kid): [WATER]},
            },
        )
        self.assertEqual(self.booking_rows(), before)  # no reservation until CUS-04 confirms

    def test_back_keeps_choices_and_dropping_a_traveller_drops_their_room(self):
        self.choose(self.adult, self.kid)
        self.assign({self.adult: 902, self.kid: 903})
        self.client.post(STEP["packages"], {f"pkg_{self.kid}": [str(WATER)]})

        page = self.client.get(STEP["travellers"])
        self.assertEqual(sorted(page.context["selected"]), sorted([self.adult, self.kid]))
        self.choose(self.adult)
        self.assertEqual(self.draft()["rooms"], {str(self.adult): 902})
        self.assertEqual(self.draft()["packages"], {})

    def test_add_traveller_from_the_wizard_returns_to_the_step(self):
        page = self.client.get(STEP["travellers"])
        self.assertContains(page, "/my/travellers/add/?next=%2Fmy%2Fbook%2F101%2Ftravellers%2F")


class StepRuleTests(WizardTestCase):
    def test_travellers_need_an_adult_and_must_be_your_own(self):
        response = self.choose()
        self.assertContains(response, "Choose at least one traveller.")
        response = self.choose(self.kid, self.baby)
        self.assertContains(response, "at least one traveller aged 18 or over")
        response = self.choose(self.adult, 1)  # Maya's passenger
        self.assertContains(response, TAMPERED_HTML)
        response = self.client.post(STEP["travellers"], {"traveller": ["abc"]})
        self.assertContains(response, TAMPERED_HTML)
        self.assertEqual(self.draft()["travellers"], [])

    def test_travellers_already_on_the_cruise_cannot_be_chosen(self):
        self.client.force_login(User.objects.get(username="maya"))
        page = self.client.get(STEP["travellers"])
        self.assertTrue(all(not c["SELECTABLE"] for c in page.context["state"]["candidates"]))
        self.assertContains(page, "Already booked on this cruise")
        self.assertContains(self.choose(1), TAMPERED_HTML)

    def test_bed_capacity_counts_only_guests_aged_five_and_over(self):
        self.choose(self.adult, self.kid, self.baby)
        response = self.assign({self.adult: 1001, self.kid: 1001, self.baby: 1001})  # 1 bed
        self.assertContains(response, "Room 1001 sleeps 1 guest aged 5 or over; you assigned 2.")
        response = self.assign({self.adult: 1001, self.kid: 902, self.baby: 1001})
        self.assertRedirects(response, STEP["packages"], fetch_redirect_response=False)

    def test_every_traveller_needs_a_free_offered_room(self):
        self.choose(self.adult, self.kid)
        self.assertContains(self.assign({self.adult: 902}), "Choose a stateroom for Kai Park.")
        occupied = self.assign({self.adult: 901, self.kid: 902})  # Maya's group has 901
        self.assertContains(occupied, TAMPERED_HTML)
        self.assertContains(self.assign({self.adult: "x", self.kid: 902}), TAMPERED_HTML)

    def test_packages_respect_minimum_age(self):
        self.choose(self.adult, self.baby)
        self.assign({self.adult: 902, self.baby: 902})
        page = self.client.get(STEP["packages"])
        baby_options = next(p for p in page.context["people"] if p["traveller"]["PASSENGER_ID"] == self.baby)
        self.assertFalse(any(o["eligible"] for o in baby_options["options"]))  # all packages are 5+
        response = self.client.post(STEP["packages"], {f"pkg_{self.baby}": [str(WATER)]})
        self.assertContains(response, TAMPERED_HTML)
        response = self.client.post(STEP["packages"], {f"pkg_{self.adult}": [str(BAR), str(DINING)]})
        self.assertRedirects(response, STEP["review"], fetch_redirect_response=False)

    def test_steps_cannot_be_skipped(self):
        self.assertRedirects(self.client.get(STEP["review"]), STEP["rooms"], fetch_redirect_response=False)
        self.assertRedirects(self.client.get(STEP["rooms"]), STEP["travellers"], fetch_redirect_response=False)
        self.choose(self.adult)
        self.assertRedirects(self.client.get(STEP["packages"]), STEP["rooms"], fetch_redirect_response=False)

    def test_room_booked_by_someone_else_is_dropped_with_a_note(self):
        self.choose(self.adult)
        self.assign({self.adult: 902})
        # Another customer's group takes room 902 before Lena reviews.
        execute(
            "INSERT INTO GSC_TRIP_GROUP (TRIP_ID, GROUP_NO, BOOKED_BY_USER_ID, CREATED_AT) "
            "VALUES (%s, 2, %s, UTC_TIMESTAMP())",
            [SEED_TRIP, User.objects.get(username="maya").id],
        )
        other = self.traveller("Zed", fetch_value("SELECT DATE(SAIL_DT) FROM GSC_V_TRIP_SUMMARY WHERE TRIP_ID = %s", [SEED_TRIP]), 30)
        execute("INSERT INTO GSC_GROUP_MEMBER VALUES (%s, %s, 2)", [SEED_TRIP, other])
        execute("INSERT INTO GSC_ROOM_ASSIGNMENT VALUES (%s, %s, 902)", [SEED_TRIP, other])

        response = self.client.get(STEP["review"], follow=True)
        self.assertEqual(response.redirect_chain[-1][0], STEP["rooms"])
        self.assertContains(response, "Room 902 was just booked by someone else.")
        self.assertEqual(self.draft()["rooms"], {})


class AccessTests(WizardTestCase):
    def test_guest_is_sent_to_login(self):
        self.client.logout()
        for url in (BASE, *STEP.values()):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302, url)
            self.assertIn("/accounts/login/", response["Location"])

    def test_unverified_customer_and_staff_get_403(self):
        self.lena.email_verified = False
        self.lena.save(update_fields=["email_verified"])
        self.assertEqual(self.client.get(STEP["travellers"]).status_code, 403)
        self.assertContains(self.client.get(f"/cruises/{SEED_TRIP}/"), "Confirm your email address before booking.")

        groups = ensure_employee_groups()
        staff = User.objects.create_user("fin_wiz", "finwiz@example.test", PASSWORD, account_type=ACCOUNT_EMPLOYEE)
        staff.groups.set([groups[FINANCE_EMPLOYEE]])
        self.client.force_login(staff)
        for url in (BASE, STEP["travellers"]):
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url).status_code, 403)

    def test_only_open_future_cruises_can_be_booked(self):
        self.assertEqual(self.client.get("/my/book/999999/").status_code, 404)
        for status in ("DRAFT", "CLOSED", "CANCELLED"):
            execute("UPDATE GSC_TRIP SET TRIP_STATUS = %s WHERE TRIP_ID = %s", [status, SEED_TRIP])
            self.assertEqual(self.client.get(STEP["travellers"]).status_code, 404, status)

    def test_cruise_page_book_button_opens_the_wizard(self):
        self.assertContains(self.client.get(f"/cruises/{SEED_TRIP}/"), f'href="{BASE}"')
