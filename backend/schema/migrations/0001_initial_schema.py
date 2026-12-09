"""Create the 22 SQL-managed tables from database/01_schema.sql.

Runs after accounts/0001 because the schema has foreign keys to GSC_USER(id). Django
splits the file into statements with sqlparse (comments stripped). MySQL DDL auto-commits,
so a failure part-way leaves a partial schema: reset the database (`make reset-db`).

After the baseline is frozen (docs/02 D5 item 2), never edit 01_schema.sql again; add a
new migration in this app with forward and reverse SQL instead.
"""

from django.conf import settings
from django.db import migrations

SCHEMA_FILE = settings.BASE_DIR.parent / "database" / "01_schema.sql"

# Children before parents, so every DROP satisfies the foreign keys.
TABLES_CHILD_FIRST = [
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
]


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(
            sql=SCHEMA_FILE.read_text(encoding="utf-8"),
            reverse_sql=[f"DROP TABLE {table}" for table in TABLES_CHILD_FIRST],
        ),
    ]
