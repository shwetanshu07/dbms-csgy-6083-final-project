"""Confirm a booking: the one place a reservation is created (CUS-04; docs/04 O3, O6).

Django owns the transaction; the stored procedure GSC_SP_CREATE_BOOKING owns the locks
and the business checks:

    run_transaction(
        CALL GSC_SP_CREATE_BOOKING(actor, trip, members_json, packages_json)
    )

- The procedure locks the trip row first, so two customers confirming on the same cruise
  run one after the other; the second sees the first's rooms and gets ``room_taken``.
- If it SIGNALs, ``core.db`` raises ``BusinessRuleViolation`` with the procedure's code
  (``room_taken``, ``already_on_trip``, ...) and the atomic block rolls back every row.
- A deadlock is retried by ``run_transaction`` (whole call, fresh checks); a lock wait
  over 10 seconds raises ``LockTimeout``. Nothing is held between wizard pages.

The actor id is the signed-in user's id from the session. Only ids go to the database;
prices and ages are looked up there, never taken from the browser.
"""

import json
from typing import Any

from core.db import call_procedure
from core.transactions import run_transaction


def members_and_packages(draft: dict[str, Any]) -> tuple[list[dict], list[dict]]:
    """The wizard's session draft as the procedure's two JSON arrays."""
    members = [
        {"passenger_id": int(pid), "room_no": int(draft["rooms"][str(pid)])}
        for pid in draft["travelers"]
    ]
    packages = [
        {"passenger_id": int(pid), "package_id": int(package_id)}
        for pid, package_ids in draft["packages"].items()
        for package_id in package_ids
    ]
    return members, packages


def create_booking(
    actor_id: int, trip_id: int, members: list[dict], packages: list[dict]
) -> dict[str, Any]:
    """Create the reservation; return {"TRIP_ID", "GROUP_NO", "TOTAL_DUE"}."""

    def work() -> dict[str, Any]:
        result_sets = call_procedure(
            "GSC_SP_CREATE_BOOKING",
            [actor_id, trip_id, json.dumps(members), json.dumps(packages)],
        )
        return result_sets[0][0]

    return run_transaction(work)
