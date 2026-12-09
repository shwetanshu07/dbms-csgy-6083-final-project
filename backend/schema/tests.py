"""Structure checks for the SQL-managed schema (roadmap DB-03, docs/02 D1-D5).

The test database is built by the same migrations as the real one, so these assert that
01_schema.sql was applied completely and with the agreed keys and constraints.
"""

from django.db import IntegrityError, connection, transaction
from django.test import TestCase

DOMAIN_TABLES = {
    "GSC_ACTIVITY_TYPE", "GSC_ACTIVITY_UNIT", "GSC_AUDIT_LOG", "GSC_GROUP_MEMBER",
    "GSC_MEAL_TYPE", "GSC_PASSENGER", "GSC_PASSENGER_PKG", "GSC_PAYMENT", "GSC_PKG",
    "GSC_PKG_RESTAURANT", "GSC_PORT", "GSC_RESTAURANT", "GSC_RESTAURANT_MEAL",
    "GSC_ROOM_ASSIGNMENT", "GSC_SHIP_SIDE", "GSC_STANDARD_STATEROOM_PRICE", "GSC_STATEROOM",
    "GSC_STATEROOM_TYPE", "GSC_TRIP", "GSC_TRIP_GROUP", "GSC_TRIP_PORT_STOP",
    "GSC_TRIP_STATEROOM_PRICE",
}

ORIGINAL_CHECKS = {
    "GSC_CK_PKG_PRICE", "GSC_CK_PKG_CHARGE_BASIS", "GSC_CK_PKG_MIN_AGE", "GSC_CK_PORT_PARKING",
    "GSC_CK_REST_FLOOR", "GSC_CK_REST_HOURS", "GSC_CK_TYPE_SIZE", "GSC_CK_TYPE_BEDS",
    "GSC_CK_TYPE_BATHROOMS", "GSC_CK_TYPE_BALCONIES", "GSC_CK_PASS_GENDER", "GSC_CK_PASS_EMAIL",
    "GSC_CK_PASS_PHONE", "GSC_CK_PASS_DOB", "GSC_CK_UNIT_FLOOR", "GSC_CK_ROOM_FLOOR",
    "GSC_CK_STOP_SEQ", "GSC_CK_STOP_DEP_AFTER_ARR", "GSC_CK_PRICE", "GSC_CK_PAY_AMOUNT",
    "GSC_CK_PAY_METHOD",
}
PART2_CHECKS = {
    "GSC_CK_TRIP_STATUS", "GSC_CK_BOOKING_STATUS", "GSC_CK_BOOKING_CANCEL_DT", "GSC_CK_STD_PRICE",
}


def query(sql, params=()):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchall()


class SchemaStructureTests(TestCase):
    def test_all_22_domain_tables_exist(self):
        tables = {
            row[0]
            for row in query(
                "SELECT TABLE_NAME FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME LIKE 'GSC\\_%%' "
                "AND TABLE_NAME NOT LIKE 'GSC\\_USER%%'"
            )
        }
        self.assertEqual(tables, DOMAIN_TABLES)

    def test_original_and_part2_checks_exist(self):
        checks = {
            row[0]
            for row in query(
                "SELECT CONSTRAINT_NAME FROM information_schema.CHECK_CONSTRAINTS "
                "WHERE CONSTRAINT_SCHEMA = DATABASE() AND CONSTRAINT_NAME LIKE 'GSC\\_CK\\_%%'"
            )
        }
        self.assertLessEqual(ORIGINAL_CHECKS, checks)
        self.assertLessEqual(PART2_CHECKS, checks)

    def test_foreign_keys(self):
        rows = query(
            "SELECT TABLE_NAME, REFERENCED_TABLE_NAME FROM information_schema.REFERENTIAL_CONSTRAINTS "
            "WHERE CONSTRAINT_SCHEMA = DATABASE() AND TABLE_NAME IN %s",
            [tuple(DOMAIN_TABLES)],
        )
        # 20 original + 4 ownership/audit FKs to GSC_USER + 2 on the standard-price table.
        self.assertEqual(len(rows), 26)
        to_user = sorted(table for table, parent in rows if parent == "GSC_USER")
        self.assertEqual(
            to_user,
            ["GSC_AUDIT_LOG", "GSC_PASSENGER", "GSC_STANDARD_STATEROOM_PRICE", "GSC_TRIP_GROUP"],
        )

    def test_composite_foreign_keys_use_both_columns_in_order(self):
        rows = query(
            "SELECT COLUMN_NAME, REFERENCED_COLUMN_NAME FROM information_schema.KEY_COLUMN_USAGE "
            "WHERE CONSTRAINT_SCHEMA = DATABASE() AND CONSTRAINT_NAME = 'GSC_PAYMENT_GSC_TRIP_GROUP_FK' "
            "ORDER BY ORDINAL_POSITION"
        )
        self.assertEqual(list(rows), [("GROUP_NO", "GROUP_NO"), ("TRIP_ID", "TRIP_ID")])

    def test_auto_increment_columns(self):
        auto = {
            (table, column)
            for table, column in query(
                "SELECT TABLE_NAME, COLUMN_NAME FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND EXTRA LIKE '%%auto_increment%%' "
                "AND TABLE_NAME IN %s",
                [tuple(DOMAIN_TABLES)],
            )
        }
        self.assertEqual(
            auto,
            {
                ("GSC_TRIP", "TRIP_ID"),
                ("GSC_PASSENGER", "PASSENGER_ID"),
                ("GSC_PORT", "PORT_ID"),
                ("GSC_PAYMENT", "PAYMENT_ID"),
                ("GSC_AUDIT_LOG", "AUDIT_ID"),
            },
        )  # GROUP_NO deliberately absent: per-trip MAX()+1 under the trip lock.

    def test_primary_key_column_order_is_preserved(self):
        rows = query(
            "SELECT COLUMN_NAME FROM information_schema.KEY_COLUMN_USAGE "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'GSC_TRIP_GROUP' "
            "AND CONSTRAINT_NAME = 'PRIMARY' ORDER BY ORDINAL_POSITION"
        )
        self.assertEqual([r[0] for r in rows], ["GROUP_NO", "TRIP_ID"])


class SchemaBehaviourTests(TestCase):
    PASSENGER_SQL = (
        "INSERT INTO GSC_PASSENGER (FIRST_NAME, LAST_NAME, DOB, GENDER, NATIONALITY, "
        "STREET_ADDRESS, CITY, STATE, POSTAL_CODE, COUNTRY_CODE, EMAIL) "
        "VALUES ('Ana', 'Ruiz', '1990-04-02', 'F', 'US', '1 Main St', 'Miami', 'FL', '33101', 'US', %s)"
    )

    def test_auto_increment_assigns_passenger_id(self):
        with connection.cursor() as cursor:
            cursor.execute(self.PASSENGER_SQL, ["ana@example.test"])
            self.assertGreater(cursor.lastrowid, 0)

    def test_regexp_email_check_rejects_bad_email(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(self.PASSENGER_SQL, ["not-an-email"])

    def test_foreign_key_rejects_unknown_owner(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO GSC_TRIP (TRIP_NAME) VALUES ('FK probe')"
                )
                trip_id = cursor.lastrowid
                cursor.execute(
                    "INSERT INTO GSC_TRIP_GROUP (TRIP_ID, GROUP_NO, BOOKED_BY_USER_ID) "
                    "VALUES (%s, 1, %s)",
                    [trip_id, 999999],
                )
