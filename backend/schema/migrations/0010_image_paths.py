"""Optional photos for cruises and room types (team-approved 2026-12-13; docs/02 D3).

Adds a nullable IMAGE_PATH to GSC_TRIP and GSC_STATEROOM_TYPE. It holds a path relative
to Django's MEDIA_ROOT (e.g. ``trips/101-a3f9c2e1.jpg``), never a full disk path or URL,
so the same row works on every machine and in Docker. The CHECKs refuse anything else
(absolute paths, ``..``, URLs). NULL means no photo. The files themselves live on disk
(backend/media/) and are written only by core/images.py.

01_schema.sql is frozen after DB-03 (docs/02 D5), so this is a separate migration.
"""

from django.db import migrations

FORWARD = [
    "ALTER TABLE GSC_TRIP "
    "ADD COLUMN IMAGE_PATH VARCHAR(255) NULL COMMENT 'Cruise photo, relative to MEDIA_ROOT; NULL = none', "
    r"ADD CONSTRAINT GSC_CK_TRIP_IMAGE_PATH CHECK (IMAGE_PATH REGEXP '^trips/[A-Za-z0-9_-]+\\.(jpg|png)$')",
    "ALTER TABLE GSC_STATEROOM_TYPE "
    "ADD COLUMN IMAGE_PATH VARCHAR(255) NULL COMMENT 'Room type photo, relative to MEDIA_ROOT; NULL = none', "
    r"ADD CONSTRAINT GSC_CK_TYPE_IMAGE_PATH CHECK (IMAGE_PATH REGEXP '^rooms/[A-Za-z0-9_-]+\\.(jpg|png)$')",
]

REVERSE = [
    "ALTER TABLE GSC_STATEROOM_TYPE DROP CHECK GSC_CK_TYPE_IMAGE_PATH, DROP COLUMN IMAGE_PATH",
    "ALTER TABLE GSC_TRIP DROP CHECK GSC_CK_TRIP_IMAGE_PATH, DROP COLUMN IMAGE_PATH",
]


class Migration(migrations.Migration):
    dependencies = [
        ("schema", "0009_standard_prices"),
    ]

    operations = [
        migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE),
    ]
