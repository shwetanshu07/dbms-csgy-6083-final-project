"""Booking stored procedures from database/04_stored_procedures.sql (roadmap CUS-04).

Applies only the procedures listed below, one statement each (see 0002 for the pattern).
To change a procedure later, add a new migration that drops and re-creates it; never edit
this one once it is on dev.
"""

from django.db import migrations

from schema.sqlfile import definitions

PROCEDURES = ["GSC_SP_CREATE_BOOKING"]


def forward_sql():
    defs = definitions("04_stored_procedures.sql")
    return [defs[name] for name in PROCEDURES]


class Migration(migrations.Migration):
    dependencies = [
        ("schema", "0002_views_and_functions"),
    ]

    operations = [
        migrations.RunSQL(
            sql=forward_sql(),
            reverse_sql=[f"DROP PROCEDURE IF EXISTS {name}" for name in reversed(PROCEDURES)],
        ),
    ]
