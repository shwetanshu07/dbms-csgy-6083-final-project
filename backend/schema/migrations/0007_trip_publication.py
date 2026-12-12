"""Trip publication from database/04_stored_procedures.sql (roadmap OPS-04).

Adds GSC_SP_PUBLISH_TRIP, called by cruises/trips.py inside the CARE_SHIP_SCHEDULE named
lock. It reuses GSC_SP_CHECK_TRIP_MANAGER, GSC_SP_CHECK_ITINERARY and
GSC_SP_CHECK_TRIP_FARES from migrations 0005 and 0006.
"""

from django.db import migrations

from schema.sqlfile import definitions

PROCEDURES = ["GSC_SP_PUBLISH_TRIP"]


def forward_sql():
    defs = definitions("04_stored_procedures.sql")
    return [defs[name] for name in PROCEDURES]


def reverse_sql():
    return [f"DROP PROCEDURE IF EXISTS {name}" for name in reversed(PROCEDURES)]


class Migration(migrations.Migration):
    dependencies = [
        ("schema", "0006_trip_pricing"),
    ]

    operations = [
        migrations.RunSQL(sql=forward_sql(), reverse_sql=reverse_sql()),
    ]
