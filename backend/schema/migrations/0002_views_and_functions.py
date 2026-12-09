"""Shared views and functions from database/03_views_and_functions.sql (roadmap DB-05).

Applies exactly the objects listed below, one statement each (no ';' splitting). Order
matters: GSC_V_GROUP_BALANCE reads GSC_V_TRIP_SUMMARY.
"""

from django.db import migrations

from schema.sqlfile import definitions

OBJECTS = [
    ("VIEW", "GSC_V_TRIP_SUMMARY"),
    ("VIEW", "GSC_V_GROUP_BALANCE"),
    ("FUNCTION", "GSC_FN_AGE_AT_DATE"),
    ("FUNCTION", "GSC_FN_PACKAGE_CHARGE"),
]


def forward_sql():
    defs = definitions("03_views_and_functions.sql")
    return [defs[name] for _, name in OBJECTS]


class Migration(migrations.Migration):
    dependencies = [
        ("schema", "0001_initial_schema"),
    ]

    operations = [
        migrations.RunSQL(
            sql=forward_sql(),
            reverse_sql=[f"DROP {kind} IF EXISTS {name}" for kind, name in reversed(OBJECTS)],
        ),
    ]
