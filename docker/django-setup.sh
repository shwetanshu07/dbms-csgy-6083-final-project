#!/bin/sh
# One-shot "setup" service: brings the database up to date as care_migrator, then exits.
# Safe on every `docker compose up`: migrations only apply what is new, and the demo
# accounts and seed are loaded only into a database that has none yet.
# Per-table grants for care_app are applied afterwards by the "grants" service (root).
set -eu

python manage.py migrate --noinput

if python manage.py shell -c "from django.contrib.auth import get_user_model; raise SystemExit(0 if get_user_model().objects.exists() else 1)"; then
    echo "Accounts already exist; skipping demo accounts."
else
    python manage.py create_demo_data
fi

if python manage.py shell -c "from django.db import connection; c = connection.cursor(); c.execute('SELECT COUNT(*) FROM GSC_SHIP_SIDE'); raise SystemExit(0 if c.fetchone()[0] else 1)"; then
    echo "Seed already loaded; skipping."
else
    python manage.py load_seed
    # Sample cruises, customers, bookings and payments on top of the seed (fresh database only).
    python manage.py load_sample_data
fi
