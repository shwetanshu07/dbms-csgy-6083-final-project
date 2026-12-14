"""Create and change reservations: the only code that writes them (CUS-04, CUS-05).

Each function is one database transaction around one stored procedure (docs/04 O3, O6):

    run_transaction( CALL GSC_SP_... (actor, ...) )

Django owns the transaction; the procedure owns the locks and the business checks.

- The procedures lock the trip row first (then the group, then travelers), so writers on
  the same cruise run one after the other and each re-checks what the one before did.
- If a procedure SIGNALs, ``core.db`` raises ``BusinessRuleViolation`` with its code
  (``room_taken``, ``paid_no_cancel``, ...) and the atomic block rolls back every row.
- A deadlock is retried by ``run_transaction`` (whole call, fresh checks); a lock wait
  over 10 seconds raises ``LockTimeout``. Nothing is held between pages.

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


def _run(procedure: str, args: list) -> dict[str, Any]:
    """CALL one procedure in its own transaction; return the row it reports back."""

    def work() -> dict[str, Any]:
        return call_procedure(procedure, args)[0][0]

    return run_transaction(work)


def create_booking(
    actor_id: int, trip_id: int, members: list[dict], packages: list[dict]
) -> dict[str, Any]:
    """Create the reservation; return {"TRIP_ID", "GROUP_NO", "TOTAL_DUE"}."""
    return _run(
        "GSC_SP_CREATE_BOOKING", [actor_id, trip_id, json.dumps(members), json.dumps(packages)]
    )


def cancel_booking(actor_id: int, trip_id: int, group_no: int) -> None:
    """Cancel an unpaid reservation; the header stays, rooms are freed."""
    _run("GSC_SP_CANCEL_BOOKING", [actor_id, trip_id, group_no])


def add_packages(actor_id: int, trip_id: int, group_no: int, packages: list[dict]) -> dict[str, Any]:
    """Add packages; return {"TRIP_ID", "GROUP_NO", "TOTAL_DUE"} with the new total."""
    return _run("GSC_SP_ADD_PACKAGES", [actor_id, trip_id, group_no, json.dumps(packages)])


def edit_booking(
    actor_id: int, trip_id: int, group_no: int, members: list[dict], packages: list[dict]
) -> dict[str, Any]:
    """Replace an unpaid reservation's selection; return {"TRIP_ID", "GROUP_NO", "TOTAL_DUE"}."""
    return _run(
        "GSC_SP_EDIT_BOOKING",
        [actor_id, trip_id, group_no, json.dumps(members), json.dumps(packages)],
    )
