"""Reservation changes from database/04_stored_procedures.sql (roadmap CUS-05).

Adds cancel, edit and add-packages, and the shared steps they use. GSC_SP_CREATE_BOOKING (from
0003) is dropped and re-created because its checks moved into the shared
GSC_SP_CHECK_MEMBERS and GSC_SP_CHECK_PACKAGES, so each rule exists once.

Reversing this migration drops everything it created, including GSC_SP_CREATE_BOOKING
(the file only holds the current version). Reverse to 0002 and migrate forward again to
get a working set.
"""

from django.db import migrations

from schema.sqlfile import definitions

FUNCTIONS = ["GSC_FN_GROUP_SNAPSHOT"]
PROCEDURES = [
    "GSC_SP_CHECK_MEMBERS",
    "GSC_SP_CHECK_PACKAGES",
    "GSC_SP_LOCK_OWN_GROUP",
    "GSC_SP_CREATE_BOOKING",
    "GSC_SP_CANCEL_BOOKING",
    "GSC_SP_ADD_PACKAGES",
    "GSC_SP_EDIT_BOOKING",
]


def forward_sql():
    defs = definitions("04_stored_procedures.sql")
    return (
        ["DROP PROCEDURE IF EXISTS GSC_SP_CREATE_BOOKING"]
        + [defs[name] for name in FUNCTIONS + PROCEDURES]
    )


def reverse_sql():
    return [f"DROP PROCEDURE IF EXISTS {name}" for name in reversed(PROCEDURES)] + [
        f"DROP FUNCTION IF EXISTS {name}" for name in FUNCTIONS
    ]


class Migration(migrations.Migration):
    dependencies = [
        ("schema", "0003_booking_procedures"),
    ]

    operations = [
        migrations.RunSQL(sql=forward_sql(), reverse_sql=reverse_sql()),
    ]
