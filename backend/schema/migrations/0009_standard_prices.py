"""Standard pricing check from database/04_stored_procedures.sql (roadmap ADM-02).

Adds GSC_SP_CHECK_STANDARD_PRICES, called by administration/pricing.py inside
run_transaction after the administrator's standard matrix is written.
"""

from django.db import migrations

from schema.sqlfile import definitions

PROCEDURES = ["GSC_SP_CHECK_STANDARD_PRICES"]


def forward_sql():
    defs = definitions("04_stored_procedures.sql")
    return [defs[name] for name in PROCEDURES]


def reverse_sql():
    return [f"DROP PROCEDURE IF EXISTS {name}" for name in reversed(PROCEDURES)]


class Migration(migrations.Migration):
    dependencies = [
        ("schema", "0008_payment_procedure"),
    ]

    operations = [
        migrations.RunSQL(sql=forward_sql(), reverse_sql=reverse_sql()),
    ]
