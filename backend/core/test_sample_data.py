"""load_sample_data: the extra cruises, bookings and payments load cleanly on top of the seed.

Runs the real command on the MySQL test database (it calls the booking and payment
procedures, which commit), so this is a TransactionTestCase like the seed tests.
"""

from io import StringIO

from django.core.management import CommandError, call_command

from core.db import fetch_all, fetch_value
from core.management.commands.load_sample_data import CURRENT_BOOKINGS
from cruises.tests import SEED_TRIP, SeededTestCase


class SampleDataTests(SeededTestCase):
    def setUp(self):
        super().setUp()
        self.out = StringIO()
        call_command("load_sample_data", stdout=self.out)

    def test_loads_every_status_and_passes_the_integrity_checks(self):
        self.assertIn("integrity: all 9 checks pass", self.out.getvalue())
        statuses = {
            row["TRIP_STATUS"]: row["n"]
            for row in fetch_all("SELECT TRIP_STATUS, COUNT(*) AS n FROM GSC_TRIP GROUP BY TRIP_STATUS")
        }
        self.assertEqual(statuses, {"COMPLETED": 4, "CLOSED": 1, "OPEN": 4, "DRAFT": 1, "CANCELLED": 1})
        self.assertEqual(
            fetch_value("SELECT COUNT(*) FROM GSC_TRIP_GROUP WHERE BOOKING_STATUS = 'CANCELLED'"), 2
        )
        payment_states = {
            row["Payment_Status"]
            for row in fetch_all("SELECT DISTINCT Payment_Status FROM GSC_V_GROUP_BALANCE")
        }
        self.assertEqual(payment_states, {"FULLY PAID", "PARTIAL", "UNPAID"})

    def test_report_queries_have_something_to_show(self):
        # Q2: travelers with two or more completed cruises.
        repeat = fetch_value(
            "SELECT COUNT(*) FROM (SELECT gm.PASSENGER_ID FROM GSC_GROUP_MEMBER gm "
            "JOIN GSC_TRIP t ON t.TRIP_ID = gm.TRIP_ID WHERE t.TRIP_STATUS = 'COMPLETED' "
            "GROUP BY gm.PASSENGER_ID HAVING COUNT(*) >= 2) x"
        )
        self.assertGreaterEqual(repeat, 10)
        # Q6 needs more than five cruises that collected money.
        self.assertGreater(fetch_value("SELECT COUNT(DISTINCT TRIP_ID) FROM GSC_PAYMENT"), 5)
        # One Haven Suite is left on the seed's cruise for the "last room" demo.
        free_haven = fetch_value(
            "SELECT COUNT(*) FROM GSC_STATEROOM r WHERE r.TYPE_ID = 1 AND NOT EXISTS ("
            "SELECT 1 FROM GSC_ROOM_ASSIGNMENT ra WHERE ra.TRIP_ID = %s AND ra.STATEROOM_NO = r.STATEROOM_NO)",
            [SEED_TRIP],
        )
        self.assertEqual(free_haven, 1)
        # The holiday cruise is nearly sold out.
        holiday_rooms = fetch_value(
            "SELECT COUNT(DISTINCT ra.STATEROOM_NO) FROM GSC_ROOM_ASSIGNMENT ra JOIN GSC_TRIP t "
            "ON t.TRIP_ID = ra.TRIP_ID WHERE t.TRIP_STATUS = 'CLOSED'"
        )
        self.assertEqual(holiday_rooms, 22)

    def test_current_bookings_and_payments_went_through_the_procedures(self):
        actions = {
            row["ACTION_TYPE"]: row["n"]
            for row in fetch_all("SELECT ACTION_TYPE, COUNT(*) AS n FROM GSC_AUDIT_LOG GROUP BY ACTION_TYPE")
        }
        self.assertEqual(actions["BOOKING_CREATE"], len(CURRENT_BOOKINGS))
        self.assertEqual(actions["BOOKING_CANCEL"], 2)
        self.assertEqual(actions["PAYMENT_RECORD"], sum(len(spec[4]) for spec in CURRENT_BOOKINGS))
        self.assertEqual(actions["DATA_LOAD"], 2)  # the seed's row and the history import

    def test_history_is_spread_over_time_and_matches_the_audit_log(self):
        # Current bookings fall on many different days, not all on the day of the load.
        days = fetch_value(
            "SELECT COUNT(DISTINCT DATE(g.CREATED_AT)) FROM GSC_TRIP_GROUP g "
            "JOIN GSC_TRIP t ON t.TRIP_ID = g.TRIP_ID WHERE t.TRIP_STATUS IN ('OPEN', 'CLOSED')"
        )
        self.assertGreater(days, 30)
        # Each booking's audit row carries the booking's own date.
        mismatched = fetch_value(
            "SELECT COUNT(*) FROM GSC_AUDIT_LOG a JOIN GSC_TRIP_GROUP g "
            "ON a.ENTITY_KEY = CONCAT('trip=', g.TRIP_ID, ';group=', g.GROUP_NO) "
            "WHERE a.ACTION_TYPE = 'BOOKING_CREATE' AND a.CREATED_AT <> g.CREATED_AT"
        )
        self.assertEqual(mismatched, 0)
        # No month holds most of the money.
        months = [
            row["cash"] for row in fetch_all(
                "SELECT SUM(PAYMENT_AMOUNT) AS cash FROM GSC_PAYMENT "
                "GROUP BY YEAR(PAYMENT_DATE), MONTH(PAYMENT_DATE)"
            )
        ]
        self.assertLess(max(months), sum(months) / 3)
        # Payments by different customers do not share one timestamp.
        shared = fetch_value(
            "SELECT COUNT(*) FROM (SELECT PAYMENT_DATE FROM GSC_PAYMENT "
            "GROUP BY PAYMENT_DATE HAVING COUNT(*) > 1) x"
        )
        self.assertEqual(shared, 0)

    def test_accounts_look_used(self):
        # Every account has signed in at some point; no long-standing employee is still
        # waiting on a setup link; the extra staff have done real work.
        self.assertEqual(fetch_value("SELECT COUNT(*) FROM GSC_USER WHERE last_login IS NULL"), 0)
        self.assertEqual(fetch_value("SELECT COUNT(*) FROM GSC_USER WHERE LEFT(password, 1) = '!'"), 0)
        for username in ("jrivera", "pnair", "akim"):
            actions = fetch_value(
                "SELECT COUNT(*) FROM GSC_AUDIT_LOG a JOIN GSC_USER u ON u.id = a.ACTOR_USER_ID "
                "WHERE u.username = %s", [username],
            )
            self.assertGreater(actions, 0, username)

    def test_runs_only_once(self):
        with self.assertRaisesMessage(CommandError, "sample data loads only once"):
            call_command("load_sample_data", stdout=StringIO())
