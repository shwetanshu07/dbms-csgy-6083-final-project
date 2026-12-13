"""Finance payment ledger and CSV export (roadmap FIN-01; docs/03 F5).

Seed: two payments on CARE-0101-0001 ($300.00 credit, $200.00 debit) with no audit row,
so they show no "recorded by" and match no channel filter. Each test adds:
Maya online $100.00 credit, Finance offline $50.00 cash, Admin offline $25.00 wire, and
Lena online $40.00 debit on her own reservation.
"""

import csv
import io

from core.db import execute, fetch_value
from cruises.tests import SEED_TRIP

from .finance_queries import LEDGER_PAGE_SIZE
from .test_procedure import MAYA_GROUP, PaymentTestCase

LEDGER = "/staff/finance/payments/"
CSV_URL = "/staff/finance/payments.csv"


def csv_rows(response) -> list[list[str]]:
    return list(csv.reader(io.StringIO(response.content.decode("utf-8"))))


class LedgerTestCase(PaymentTestCase):
    def setUp(self):
        super().setUp()
        self.maya_online = self.pay(self.maya, "100.00")["PAYMENT_ID"]
        self.cash = self.pay(self.finance, "50.00", method="CASH")["PAYMENT_ID"]
        self.wire = self.pay(self.admin, "25.00", method="WIRE")["PAYMENT_ID"]
        self.lena_group_no = self.lena_group()
        self.lena_online = self.pay(self.lena, "40.00", group=self.lena_group_no, method="DEBIT_CARD")["PAYMENT_ID"]
        self.client.force_login(self.finance)

    def ids(self, params=None) -> list[int]:
        return [p["PAYMENT_ID"] for p in self.client.get(LEDGER, params or {}).context["page"]]


class LedgerPageTests(LedgerTestCase):
    def test_every_payment_newest_first_with_recorder_and_total(self):
        page = self.client.get(LEDGER)
        self.assertContains(page, "6 payments")
        self.assertContains(page, "$715.00 received")
        self.assertNotContains(page, "not profit")
        self.assertContains(page, "All payments received, newest first.")
        rows = list(page.context["page"])
        self.assertEqual(rows[0]["PAYMENT_ID"], self.lena_online)
        recorded = {r["PAYMENT_ID"]: (r["RECORDED_BY"], r["CHANNEL"]) for r in rows}
        self.assertEqual(recorded[self.cash], ("finance", "OFFLINE"))
        self.assertEqual(recorded[self.wire], ("admin", "OFFLINE"))
        self.assertEqual(recorded[self.maya_online], ("maya", "ONLINE"))
        self.assertEqual(sum(1 for r in rows if r["RECORDED_BY"] is None), 2)  # seed payments
        self.assertContains(page, f'href="/staff/finance/reservations/{SEED_TRIP}/{MAYA_GROUP}/"')

    def test_filters(self):
        self.assertEqual(self.ids({"method": "CASH"}), [self.cash])
        self.assertEqual(self.ids({"channel": "OFFLINE"}), [self.wire, self.cash])
        self.assertEqual(self.ids({"channel": "ONLINE"}), [self.lena_online, self.maya_online])
        self.assertEqual(self.ids({"ref": f"CARE-0101-{self.lena_group_no:04d}"}), [self.lena_online])
        self.assertEqual(len(self.ids({"ref": "CARE-0101-0001"})), 5)
        self.assertEqual(len(self.ids({"trip": SEED_TRIP})), 6)
        self.assertEqual(self.ids({"method": "CASH", "channel": "ONLINE"}), [])
        self.assertContains(self.client.get(LEDGER, {"method": "WIRE"}), "$25.00 received")

    def test_date_range_includes_both_end_days(self):
        execute(
            "UPDATE GSC_PAYMENT SET PAYMENT_DATE = '2026-03-01 23:59:00' WHERE PAYMENT_ID = %s", [self.cash]
        )
        self.assertEqual(self.ids({"date_from": "2026-03-01", "date_to": "2026-03-01"}), [self.cash])
        self.assertNotIn(self.cash, self.ids({"date_from": "2026-03-02"}))
        self.assertContains(self.client.get(LEDGER, {"date_to": "2026-02-28"}), "No payments match these filters.")

    def test_bad_filters_are_explained_and_ignored(self):
        for params, message in (
            ({"ref": "nope"}, "Enter a reference like CARE-0101-0001"),
            ({"date_from": "2026-03-05", "date_to": "2026-03-01"}, "The start date must be on or before the end date."),
            ({"method": "BITCOIN"}, "Select a valid choice"),
            ({"trip": "abc"}, "Select a valid choice"),
        ):
            page = self.client.get(LEDGER, params)
            self.assertContains(page, message)
            self.assertContains(page, "6 payments")

    def test_pages_of_25_and_total_over_all_pages(self):
        for _ in range(LEDGER_PAGE_SIZE):
            execute(
                "INSERT INTO GSC_PAYMENT (TRIP_ID, GROUP_NO, PAYMENT_DATE, PAYMENT_AMOUNT, PAYMENT_METHOD, REQUEST_KEY) "
                "VALUES (%s, %s, UTC_TIMESTAMP(), 1.00, 'CASH', UUID())",
                [SEED_TRIP, MAYA_GROUP],
            )
        first = self.client.get(LEDGER)
        self.assertEqual(len(first.context["page"]), LEDGER_PAGE_SIZE)
        self.assertContains(first, "Page 1 of 2")
        self.assertContains(first, "31 payments")
        self.assertContains(first, "$740.00 received")
        self.assertEqual(len(self.ids({"page": 2})), 6)
        self.assertEqual(len(self.ids({"method": "CASH", "page": 2})), 1)  # filters kept across pages


class LedgerCsvTests(LedgerTestCase):
    def test_csv_matches_the_ledger(self):
        response = self.client.get(CSV_URL)
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertRegex(response["Content-Disposition"], r'^attachment; filename="care-payments-\d{8}-\d{4}\.csv"$')
        rows = csv_rows(response)
        self.assertEqual(rows[0], ["Date (UTC)", "Payment ID", "Reference", "Cruise", "Customer", "Method",
                                   "Channel", "Recorded by", "Amount (USD)"])
        self.assertEqual(len(rows), 7)
        by_id = {int(r[1]): r for r in rows[1:]}
        self.assertEqual(by_id[self.cash][2:], ["CARE-0101-0001", "Eastern Caribbean Escape", by_id[self.cash][4],
                                                "Cash", "offline", "finance", "50.00"])
        self.assertEqual(sum(float(r[8]) for r in rows[1:]), 715.0)

    def test_csv_follows_the_filters_and_leaves_out_request_keys(self):
        rows = csv_rows(self.client.get(CSV_URL, {"channel": "OFFLINE"}))
        self.assertEqual(sorted(int(r[1]) for r in rows[1:]), sorted([self.cash, self.wire]))
        content = self.client.get(CSV_URL).content.decode()
        key = fetch_value("SELECT REQUEST_KEY FROM GSC_PAYMENT WHERE PAYMENT_ID = %s", [self.cash])
        self.assertNotIn(key, content)

    def test_invalid_filters_go_back_to_the_page(self):
        response = self.client.get(CSV_URL, {"ref": "nope"})
        self.assertRedirects(response, f"{LEDGER}?ref=nope", fetch_redirect_response=False)

    def test_spreadsheet_formulas_are_neutralized(self):
        type(self.maya).objects.filter(pk=self.maya.pk).update(first_name='=HYPERLINK("http://x")', last_name="")
        rows = csv_rows(self.client.get(CSV_URL, {"ref": "CARE-0101-0001"}))
        self.assertTrue(all(r[4].startswith("'=HYPERLINK") for r in rows[1:]))


class LedgerAccessTests(LedgerTestCase):
    def test_finance_and_admin_only(self):
        for user in (self.finance, self.admin):
            self.client.force_login(user)
            self.assertEqual(self.client.get(LEDGER).status_code, 200)
            self.assertEqual(self.client.get(CSV_URL).status_code, 200)
        for user in (self.ops, self.maya):
            self.client.force_login(user)
            self.assertEqual(self.client.get(LEDGER).status_code, 403)
            self.assertEqual(self.client.get(CSV_URL).status_code, 403)
        self.client.logout()
        for url in (LEDGER, CSV_URL):
            self.assertIn("/accounts/login/?next=", self.client.get(url)["Location"])

    def test_finance_menu_links_to_the_ledger(self):
        self.assertContains(self.client.get("/staff/finance/"), f'href="{LEDGER}"')
