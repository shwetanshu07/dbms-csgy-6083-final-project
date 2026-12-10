"""Load database/02_seed_data.sql once into a fresh database (roadmap DB-04).

Runs every statement on ONE connection, in order, so the seed's session variables
(@customer_id, ...) and its own START TRANSACTION ... COMMIT work as written. Stops at the
first error and rolls back (the equivalent of never using `mysql --force`), and exits
non-zero if the demo accounts are not ready or any table count differs from the seed's
expected counts. The seed is development data and is never a migration.
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection

SEED_FILE = settings.BASE_DIR.parent / "database" / "02_seed_data.sql"


class Command(BaseCommand):
    help = "Load the development seed (database/02_seed_data.sql) into a fresh database."

    def handle(self, *args, **options):
        if connection.in_atomic_block:
            raise CommandError("load_seed manages its own transaction; do not wrap it.")

        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM GSC_SHIP_SIDE")
            if cursor.fetchone()[0]:
                raise CommandError(
                    "The seed is already loaded and cannot be rerun. Use `make reset-db`."
                )

        statements = connection.ops.prepare_sql_script(SEED_FILE.read_text(encoding="utf-8"))
        result_sets = []
        with connection.cursor() as cursor:
            for number, statement in enumerate(statements, start=1):
                try:
                    cursor.execute(statement)
                    if cursor.description:
                        columns = [col[0] for col in cursor.description]
                        result_sets.append([dict(zip(columns, row)) for row in cursor.fetchall()])
                except DatabaseError as exc:
                    cursor.execute("ROLLBACK")
                    preview = " ".join(statement.split())[:120]
                    raise CommandError(
                        f"Seed failed at statement {number}; rolled back.\n  {preview}\n  {exc}"
                    ) from exc

        self._check(result_sets)

    def _check(self, result_sets):
        ready = next((rs[0] for rs in result_sets if rs and "demo_accounts_ready" in rs[0]), None)
        if not ready or ready["demo_accounts_ready"] != 1:
            raise CommandError(
                "Demo accounts were not ready (run create_demo_data first on a fresh database)."
            )

        counts = next(
            (rs for rs in result_sets if rs and {"table_name", "actual_rows", "expected_rows"} <= rs[0].keys()),
            None,
        )
        if counts is None:
            raise CommandError("The seed did not return its row-count check.")

        mismatches = []
        self.stdout.write(f"  {'table':<30} {'actual':>7} {'expected':>9}")
        for row in counts:
            ok = row["actual_rows"] == row["expected_rows"]
            if not ok:
                mismatches.append(row["table_name"])
            self.stdout.write(
                f"  {row['table_name']:<30} {row['actual_rows']:>7} {row['expected_rows']:>9}"
                f"{'' if ok else '  <-- MISMATCH'}"
            )
        total = sum(row["actual_rows"] for row in counts)
        if mismatches:
            raise CommandError(f"Row counts differ for: {', '.join(mismatches)}")
        self.stdout.write(self.style.SUCCESS(f"Seed loaded: {total} SQL-managed rows, all counts match."))
