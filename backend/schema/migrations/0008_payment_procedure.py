"""Payment procedure from database/04_stored_procedures.sql (roadmap PAY-01).

Adds GSC_SP_RECORD_PAYMENT, called by payments/services.py inside run_transaction for both
customer card payments (PAY-01) and offline payments recorded by Finance/Admin (FIN-02).
"""

from django.db import migrations

from schema.sqlfile import definitions

PROCEDURES = ["GSC_SP_RECORD_PAYMENT"]


def forward_sql():
    defs = definitions("04_stored_procedures.sql")
    return [defs[name] for name in PROCEDURES]


def reverse_sql():
    return [f"DROP PROCEDURE IF EXISTS {name}" for name in reversed(PROCEDURES)]


class Migration(migrations.Migration):
    dependencies = [
        ("schema", "0007_trip_publication"),
    ]

    operations = [
        migrations.RunSQL(sql=forward_sql(), reverse_sql=reverse_sql()),
    ]
