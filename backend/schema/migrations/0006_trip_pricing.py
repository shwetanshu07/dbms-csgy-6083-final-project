"""Draft fare routines from database/04_stored_procedures.sql (roadmap OPS-03).

Adds GSC_SP_CHECK_TRIP_MANAGER (actor is an active Administrator or Operations Manager),
GSC_SP_CHECK_TRIP_FARES (side order, used by manual fare saves, the standard loader
and, from OPS-04, publication) and GSC_SP_LOAD_STANDARD_PRICES (copy the standard matrix
into a draft with a % and fixed adjustment).
"""

from django.db import migrations

from schema.sqlfile import definitions

# Helpers first: the loader CALLs them.
PROCEDURES = ["GSC_SP_CHECK_TRIP_MANAGER", "GSC_SP_CHECK_TRIP_FARES", "GSC_SP_LOAD_STANDARD_PRICES"]


def forward_sql():
    defs = definitions("04_stored_procedures.sql")
    return [defs[name] for name in PROCEDURES]


def reverse_sql():
    return [f"DROP PROCEDURE IF EXISTS {name}" for name in reversed(PROCEDURES)]


class Migration(migrations.Migration):
    dependencies = [
        ("schema", "0005_trip_itinerary"),
    ]

    operations = [
        migrations.RunSQL(sql=forward_sql(), reverse_sql=reverse_sql()),
    ]
