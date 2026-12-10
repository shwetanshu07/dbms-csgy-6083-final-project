"""Test helpers.

Django's TransactionTestCase only flushes tables that belong to managed models, so rows
committed to the SQL-managed GSC_ tables survive between tests. Tests that commit data
(locking/concurrency tests, seed-based tests) call ``delete_domain_rows`` in tearDown.
"""

from django.db import connection

# Children before parents so every DELETE satisfies the foreign keys. Fixed names only.
DOMAIN_TABLES_CHILD_FIRST = (
    "GSC_AUDIT_LOG",
    "GSC_STANDARD_STATEROOM_PRICE",
    "GSC_PAYMENT",
    "GSC_ROOM_ASSIGNMENT",
    "GSC_PASSENGER_PKG",
    "GSC_GROUP_MEMBER",
    "GSC_TRIP_STATEROOM_PRICE",
    "GSC_TRIP_PORT_STOP",
    "GSC_TRIP_GROUP",
    "GSC_STATEROOM",
    "GSC_RESTAURANT_MEAL",
    "GSC_PKG_RESTAURANT",
    "GSC_ACTIVITY_UNIT",
    "GSC_PASSENGER",
    "GSC_TRIP",
    "GSC_STATEROOM_TYPE",
    "GSC_SHIP_SIDE",
    "GSC_RESTAURANT",
    "GSC_PORT",
    "GSC_PKG",
    "GSC_MEAL_TYPE",
    "GSC_ACTIVITY_TYPE",
)


def delete_domain_rows() -> None:
    with connection.cursor() as cursor:
        for table in DOMAIN_TABLES_CHILD_FIRST:
            cursor.execute(f"DELETE FROM {table}")
