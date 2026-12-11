from django.db import connection, transaction
from django.test import TestCase, TransactionTestCase

from .db import (
    call_procedure,
    execute,
    fetch_all,
    fetch_one,
    fetch_value,
    insert,
    safe_order_by,
)
from .errors import BusinessRuleViolation, Conflict, ValidationFailed

PORT_INSERT = (
    "INSERT INTO GSC_PORT (PORT_NAME, STREET_ADDRESS, CITY, STATE, POSTAL_CODE, COUNTRY, "
    "NEAREST_AIRPORT, PARKING_SPOTS) VALUES (%s, '1 Dock St', 'Miami', 'FL', '33101', 'US', 'MIA', %s)"
)


class ParameterizedQueryTests(TestCase):
    def test_sql_injection_string_is_stored_as_plain_text(self):
        evil = "Robert'); DROP TABLE GSC_PORT; --"
        port_id = insert(PORT_INSERT, [evil, 10])
        self.assertEqual(
            fetch_value("SELECT PORT_NAME FROM GSC_PORT WHERE PORT_ID = %s", [port_id]), evil
        )
        self.assertEqual(
            fetch_value(
                "SELECT COUNT(*) FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'GSC_PORT'"
            ),
            1,
        )

    def test_preformatted_string_params_are_rejected(self):
        with self.assertRaises(TypeError):
            fetch_all("SELECT %s", "1")  # a string is not a parameter list
        with self.assertRaises(TypeError):
            execute("DELETE FROM GSC_PORT WHERE PORT_ID = %s", b"1")

    def test_rows_are_dicts_keyed_by_alias(self):
        self.assertEqual(fetch_all("SELECT 1 AS one, %s AS two", [2]), [{"one": 1, "two": 2}])
        self.assertIsNone(fetch_one("SELECT 1 FROM GSC_PORT WHERE PORT_ID = %s", [-1]))

    def test_fetch_one_rejects_multiple_rows(self):
        with self.assertRaises(ValueError):
            fetch_one("SELECT 1 UNION ALL SELECT 2")

    def test_insert_returns_auto_increment_id(self):
        first = insert(PORT_INSERT, ["Port A", 1])
        second = insert(PORT_INSERT, ["Port B", 1])
        self.assertEqual(second, first + 1)


class SafeOrderByTests(TestCase):
    ALLOWED = {"name": "PORT_NAME ASC", "-name": "PORT_NAME DESC"}

    def test_maps_known_keys_and_default(self):
        self.assertEqual(safe_order_by("-name", self.ALLOWED, "name"), "PORT_NAME DESC")
        self.assertEqual(safe_order_by(None, self.ALLOWED, "name"), "PORT_NAME ASC")

    def test_rejects_anything_else(self):
        for attack in ["PORT_ID", "name; DROP TABLE GSC_PORT", "1=1", "name desc"]:
            with self.assertRaises(ValidationFailed):
                safe_order_by(attack, self.ALLOWED, "name")


class ErrorTranslationTests(TestCase):
    def test_duplicate_key_is_conflict(self):
        execute("INSERT INTO GSC_SHIP_SIDE VALUES ('FWD', 'Forward', 1)")
        with self.assertRaises(Conflict) as ctx, transaction.atomic():
            execute("INSERT INTO GSC_SHIP_SIDE VALUES ('FWD', 'Forward again', 2)")
        self.assertEqual(ctx.exception.code, "duplicate")

    def test_missing_parent_is_conflict(self):
        with self.assertRaises(Conflict) as ctx, transaction.atomic():
            execute(
                "INSERT INTO GSC_STATEROOM (STATEROOM_NO, TYPE_ID, SIDE_CODE, FLOOR_NO) "
                "VALUES (1, 999, 'FWD', 1)"
            )
        self.assertEqual(ctx.exception.code, "reference")

    def test_check_violation_is_validation_error(self):
        with self.assertRaises(ValidationFailed), transaction.atomic():
            insert(PORT_INSERT, ["Negative parking", -1])

    def test_raw_mysql_text_is_not_in_the_user_message(self):
        with self.assertRaises(ValidationFailed) as ctx, transaction.atomic():
            insert(PORT_INSERT, ["Negative parking", -1])
        self.assertNotIn("GSC_CK_PORT_PARKING", ctx.exception.message)

    def test_procedure_name_is_validated(self):
        for bad in ["DROP_TABLE", "GSC_SP_X; DROP TABLE GSC_PORT", "gsc_sp_lower"]:
            with self.assertRaises(ValueError):
                call_procedure(bad)


class StoredProcedureTests(TransactionTestCase):
    """CREATE PROCEDURE commits implicitly, so these run outside a test transaction."""

    def setUp(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "CREATE PROCEDURE GSC_SP_TEST_MULTI(IN p_n INT) SQL SECURITY INVOKER "
                "BEGIN SELECT p_n AS n; SELECT p_n * 2 AS doubled; END"
            )
            cursor.execute(
                "CREATE PROCEDURE GSC_SP_TEST_SIGNAL() SQL SECURITY INVOKER "
                "BEGIN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Room 901 is no longer available.'; END"
            )
            cursor.execute(
                "CREATE PROCEDURE GSC_SP_TEST_SIGNAL_CODE() SQL SECURITY INVOKER "
                "BEGIN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'room_taken: Room 901 was just booked.'; END"
            )

    def tearDown(self):
        with connection.cursor() as cursor:
            cursor.execute("DROP PROCEDURE IF EXISTS GSC_SP_TEST_MULTI")
            cursor.execute("DROP PROCEDURE IF EXISTS GSC_SP_TEST_SIGNAL")
            cursor.execute("DROP PROCEDURE IF EXISTS GSC_SP_TEST_SIGNAL_CODE")

    def test_all_result_sets_are_returned_and_drained(self):
        self.assertEqual(call_procedure("GSC_SP_TEST_MULTI", [21]), [[{"n": 21}], [{"doubled": 42}]])
        # The connection is still in sync for the next statement.
        self.assertEqual(fetch_value("SELECT 1"), 1)

    def test_signal_becomes_business_rule_violation(self):
        with self.assertRaises(BusinessRuleViolation) as ctx:
            call_procedure("GSC_SP_TEST_SIGNAL")
        self.assertEqual(ctx.exception.message, "Room 901 is no longer available.")
        self.assertEqual(ctx.exception.status_code, 409)

    def test_signal_code_prefix_becomes_the_error_code(self):
        with self.assertRaises(BusinessRuleViolation) as ctx:
            call_procedure("GSC_SP_TEST_SIGNAL_CODE")
        self.assertEqual(ctx.exception.code, "room_taken")
        self.assertEqual(ctx.exception.message, "Room 901 was just booked.")
