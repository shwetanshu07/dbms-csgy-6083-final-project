"""Itinerary check from database/04_stored_procedures.sql (roadmap OPS-02).

Adds GSC_SP_CHECK_ITINERARY, called by draft itinerary edits (cruises/trips.py) and, from
OPS-04, by publication.
"""

from django.db import migrations

from schema.sqlfile import definitions

PROCEDURES = ["GSC_SP_CHECK_ITINERARY"]


def forward_sql():
    defs = definitions("04_stored_procedures.sql")
    return [defs[name] for name in PROCEDURES]


def reverse_sql():
    return [f"DROP PROCEDURE IF EXISTS {name}" for name in reversed(PROCEDURES)]


class Migration(migrations.Migration):
    dependencies = [
        ("schema", "0004_booking_changes"),
    ]

    operations = [
        migrations.RunSQL(sql=forward_sql(), reverse_sql=reverse_sql()),
    ]
