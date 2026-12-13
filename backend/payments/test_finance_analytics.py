"""Financial reports Q5, Q6 and the finance charts (ANA-01 Q5-Q6, ANA-02; docs/04 O2, docs/03 F8).

Seed: one published cruise (101) with Maya's CARE-0101-0001: $2,460.00 due, $500.00 paid
in two payments ($300.00 credit, $200.00 debit).
"""

from decimal import Decimal

from bookings import booking
from bookings.test_wizard import INTERNET, WATER
from core.db import execute, fetch_all, fetch_one, fetch_value, insert
from cruises.tests import SEED_TRIP

from . import analytics
from .test_procedure import MAYA_GROUP, PaymentTestCase

ANALYTICS = "/staff/finance/analytics/"


def view_rows() -> dict[tuple[int, int], tuple]:
    return {
        (r["TRIP_ID"], r["GROUP_NO"]): (r["Total_Due"], r["Paid"], r["Outstanding_Balance"], r["Payment_Status"])
        for r in fetch_all(
            "SELECT TRIP_ID, GROUP_NO, Total_Due, Paid, Outstanding_Balance, Payment_Status FROM GSC_V_GROUP_BALANCE"
        )
    }


def q5_rows(trip_id=None) -> list[dict]:
    return analytics.run("Q5_RESERVATION_BALANCES", {"trip_id": trip_id})


def q6_rows(date_from=None, date_to=None) -> list[dict]:
    return analytics.run("Q6_TOP_CRUISES_BY_CASH", {"date_from": date_from, "date_to": date_to})


def add_trip(name: str, status: str) -> int:
    return insert("INSERT INTO GSC_TRIP (TRIP_NAME, TRIP_STATUS) VALUES (%s, %s)", [name, status])


class Q5Tests(PaymentTestCase):
    def test_same_bills_as_the_billing_view_row_for_row(self):
        group = self.lena_group([(self.adult, WATER), (self.adult, INTERNET)])
        self.pay(self.lena, "100.00", group=group)
        self.pay(self.maya, "60.00")
        rows = q5_rows()
        self.assertEqual(
            {(r["Trip_ID"], r["Group_No"]): (r["Total_Due"], r["Paid"], r["Outstanding_Balance"], r["Payment_Status"])
             for r in rows},
            view_rows(),
        )
        balances = [r["Outstanding_Balance"] for r in rows]
        self.assertEqual(balances, sorted(balances, reverse=True))  # collection priority
        maya = next(r for r in rows if r["Group_No"] == MAYA_GROUP)
        self.assertEqual(
            (maya["Reservation"], maya["Customer"], maya["Travelers"], maya["Room_Total"], maya["Package_Total"]),
            ("CARE-0101-0001", "maya", 3, Decimal("1610.00"), Decimal("850.00")),
        )

    def test_invalid_bill_is_flagged_not_zero(self):
        room = fetch_one("SELECT TYPE_ID, SIDE_CODE FROM GSC_STATEROOM WHERE STATEROOM_NO = 901")
        execute("DELETE FROM GSC_TRIP_STATEROOM_PRICE WHERE TRIP_ID = %s AND TYPE_ID = %s AND SIDE_CODE = %s",
                [SEED_TRIP, room["TYPE_ID"], room["SIDE_CODE"]])
        maya = q5_rows()[0]
        self.assertEqual((maya["Total_Due"], maya["Outstanding_Balance"], maya["Payment_Status"]), (None, None, "INVALID"))
        self.assertEqual(view_rows()[(SEED_TRIP, MAYA_GROUP)][3], "INVALID")

    def test_cruise_filter_and_canceled_reservations(self):
        group = self.lena_group()
        booking.cancel_booking(self.lena.id, SEED_TRIP, group)
        self.assertEqual([r["Group_No"] for r in q5_rows(SEED_TRIP)], [MAYA_GROUP])
        self.assertEqual(q5_rows(999), [])


class Q6Tests(PaymentTestCase):
    def test_top_five_with_zero_payment_cruises_and_ties_by_trip_id(self):
        ids = [add_trip(f"Extra {n}", "COMPLETED" if n % 2 else "OPEN") for n in range(6)]
        draft, canceled = add_trip("Draft", "DRAFT"), add_trip("Canceled", "CANCELLED")
        rows = q6_rows()
        self.assertEqual([r["Trip_ID"] for r in rows], [SEED_TRIP] + ids[:4])
        self.assertEqual(rows[0]["Cash_Collected"], Decimal("500.00"))
        self.assertEqual((rows[0]["Reservations"], rows[0]["Payment_Transactions"]), (1, 2))
        self.assertTrue(all(r["Cash_Collected"] == 0 for r in rows[1:]))
        self.assertNotIn(draft, [r["Trip_ID"] for r in rows])
        self.assertNotIn(canceled, [r["Trip_ID"] for r in rows])

    def test_date_window_keeps_cruises_with_no_payments_in_it(self):
        execute("UPDATE GSC_PAYMENT SET PAYMENT_DATE = '2026-03-01 12:00:00'")
        inside = q6_rows("2026-03-01", "2026-03-01")[0]
        self.assertEqual((inside["Cash_Collected"], inside["Payment_Transactions"]), (Decimal("500.00"), 2))
        outside = q6_rows("2026-04-01", None)[0]
        self.assertEqual((outside["Trip_ID"], outside["Cash_Collected"], outside["Payment_Transactions"]),
                         (SEED_TRIP, Decimal("0.00"), 0))


class ChartQueryTests(PaymentTestCase):
    def test_monthly_cash_adds_up_to_the_ledger(self):
        first, second = [r["PAYMENT_ID"] for r in fetch_all("SELECT PAYMENT_ID FROM GSC_PAYMENT ORDER BY PAYMENT_ID")]
        execute("UPDATE GSC_PAYMENT SET PAYMENT_DATE = '2026-03-15 09:00:00' WHERE PAYMENT_ID = %s", [first])
        execute("UPDATE GSC_PAYMENT SET PAYMENT_DATE = '2026-04-02 09:00:00' WHERE PAYMENT_ID = %s", [second])
        self.pay(self.finance, "40.00", method="CASH")
        rows = analytics.run("FIN_MONTHLY_CASH", {"date_from": None, "date_to": None})
        self.assertEqual([(r["Month"], r["Cash_Collected"]) for r in rows[:2]],
                         [("2026-03", Decimal("300.00")), ("2026-04", Decimal("200.00"))])
        self.assertEqual(sum(r["Cash_Collected"] for r in rows), fetch_value("SELECT SUM(PAYMENT_AMOUNT) FROM GSC_PAYMENT"))
        march = analytics.run("FIN_MONTHLY_CASH", {"date_from": "2026-03-01", "date_to": "2026-03-31"})
        self.assertEqual([r["Month"] for r in march], ["2026-03"])

    def test_payment_status_counts(self):
        self.lena_group()
        rows = analytics.run("FIN_PAYMENT_STATUS", {"trip_id": None})
        self.assertEqual([(r["Payment_Status"], r["Reservations"]) for r in rows], [("UNPAID", 1), ("PARTIAL", 1)])
        self.assertEqual(rows[1]["Outstanding"], Decimal("1960.00"))


class ReportFileTests(PaymentTestCase):
    def test_every_report_parses_without_placeholders(self):
        names = set(analytics.queries())
        self.assertTrue({"Q5_RESERVATION_BALANCES", "Q6_TOP_CRUISES_BY_CASH", "FIN_MONTHLY_CASH",
                         "FIN_PAYMENT_STATUS"} <= names)
        self.assertTrue(all("%" not in sql and not sql.endswith(";") for sql in analytics.queries().values()))
        self.assertTrue(analytics.sql("Q5_RESERVATION_BALANCES").startswith("WITH room_charges AS ("))

    def test_parser_rules(self):
        self.assertEqual(analytics.parse("-- name: A\n-- note\nSELECT 1\nFROM DUAL;\n"), {"A": "SELECT 1\nFROM DUAL"})
        with self.assertRaises(ValueError):
            analytics.parse("-- name: A\nSELECT 'x' LIKE '10%';\n")
        with self.assertRaises(ValueError):
            analytics.parse("-- name: A\nSELECT 1\n")
        with self.assertRaises(ValueError):
            analytics.run("Q5_RESERVATION_BALANCES", {"trip_id = 1; DROP TABLE x; --": None})


class AnalyticsPageTests(PaymentTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.finance)

    def test_page_shows_results_not_sql(self):
        page = self.client.get(ANALYTICS)
        self.assertContains(page, "Payments received")
        self.assertContains(page, "Top cruises")
        self.assertContains(page, "Largest balances")
        self.assertContains(page, "CARE-0101-0001")
        self.assertContains(page, "$1,960.00")
        self.assertContains(page, "All time")
        for internal in ("SELECT", "SET @", "Business question", "Q5", "Q6", "GSC_", "NULL"):
            self.assertNotContains(page, internal)
        self.assertNotContains(page, "style=")  # docs/07: no inline styles

    def test_charts_get_every_month_and_the_status_counts(self):
        first, second = [r["PAYMENT_ID"] for r in fetch_all("SELECT PAYMENT_ID FROM GSC_PAYMENT ORDER BY PAYMENT_ID")]
        execute("UPDATE GSC_PAYMENT SET PAYMENT_DATE = '2025-11-15 09:00:00' WHERE PAYMENT_ID = %s", [first])
        execute("UPDATE GSC_PAYMENT SET PAYMENT_DATE = '2026-02-02 09:00:00' WHERE PAYMENT_ID = %s", [second])
        page = self.client.get(ANALYTICS)
        monthly = page.context["charts"]["monthly"]
        self.assertEqual(monthly["labels"], ["2025-11", "2025-12", "2026-01", "2026-02"])  # gaps shown as $0
        self.assertEqual(monthly["values"], [300.0, 0.0, 0.0, 200.0])
        self.assertEqual(monthly["payments"], [1, 0, 0, 1])
        self.assertEqual(page.context["monthly_total"], Decimal("500.00"))
        self.assertEqual(page.context["charts"]["status"],
                         {"keys": ["PARTIAL"], "labels": ["Partial"], "counts": [1], "outstanding": [1960.0]})
        self.assertContains(page, 'id="finance-chart-data"')
        self.assertContains(page, 'data-chart="monthly"')
        self.assertContains(page, 'data-chart="status"')
        self.assertContains(page, "js/vendor/chart.umd.min.js")

    def test_largest_balances_owe_money_and_link_to_the_reservation(self):
        lena = self.lena_group()
        rows = self.client.get(ANALYTICS).context["largest"]
        self.assertEqual([r["group_no"] for r in rows], [MAYA_GROUP, lena])  # largest balance first
        self.assertGreater(rows[0]["balance"], rows[1]["balance"])
        self.assertEqual(rows[0]["customer"], self.maya.get_full_name() or self.maya.username)
        self.pay(self.maya, "1960.00")
        page = self.client.get(ANALYTICS)
        self.assertEqual([r["group_no"] for r in page.context["largest"]], [lena])  # paid in full: not listed
        self.assertContains(page, f'href="/staff/finance/reservations/{SEED_TRIP}/{lena}/"')
        self.assertContains(page, 'href="/staff/finance/balances/"')

    def test_each_filter_keeps_the_other(self):
        page = self.client.get(ANALYTICS, {"trip": SEED_TRIP, "date_from": "2026-01-01", "date_to": "2026-12-31"})
        self.assertEqual((page.context["trip_id"], str(page.context["date_from"]), str(page.context["date_to"])),
                         (SEED_TRIP, "2026-01-01", "2026-12-31"))
        self.assertContains(page, "1 Jan 2026 – 31 Dec 2026")
        self.assertContains(page, f'<input type="hidden" name="trip" value="{SEED_TRIP}">', html=True)
        self.assertContains(page, '<input type="hidden" name="date_from" value="2026-01-01">', html=True)
        self.assertContains(page, f'href="{ANALYTICS}?trip={SEED_TRIP}"')  # clear dates, keep cruise
        self.assertContains(page, f'href="{ANALYTICS}?date_from=2026-01-01&amp;date_to=2026-12-31"')  # clear cruise

    def test_bad_inputs_are_explained_and_ignored(self):
        page = self.client.get(ANALYTICS, {"trip": "101 OR 1=1", "date_from": "2026-01-01"})
        self.assertContains(page, "Select a valid choice")
        self.assertEqual((page.context["trip_id"], str(page.context["date_from"])), (None, "2026-01-01"))
        backwards = self.client.get(ANALYTICS, {"trip": SEED_TRIP, "date_from": "2026-03-05", "date_to": "2026-03-01"})
        self.assertContains(backwards, "The start date must be on or before the end date.")
        self.assertEqual((backwards.context["trip_id"], backwards.context["date_from"]), (SEED_TRIP, None))

    def test_charts_have_empty_states(self):
        page = self.client.get(ANALYTICS, {"date_from": "2020-01-01", "date_to": "2020-01-31"})
        self.assertEqual(page.context["charts"]["monthly"], {"labels": [], "values": [], "payments": []})
        self.assertContains(page, "No payments in this period.")
        self.assertNotContains(page, 'data-chart-expand="monthly"')

    def test_finance_and_admin_only(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(ANALYTICS).status_code, 200)
        for user in (self.ops, self.maya):
            self.client.force_login(user)
            self.assertEqual(self.client.get(ANALYTICS).status_code, 403)
        self.client.logout()
        self.assertIn("/accounts/login/?next=", self.client.get(ANALYTICS)["Location"])

    def test_finance_menu_links_to_analytics(self):
        self.assertContains(self.client.get("/staff/finance/"), f'href="{ANALYTICS}"')
