"""Transactions, row locks and the schedule named lock (docs/04 O3-O5).

Typical service shape::

    def confirm_booking(actor_id, trip_id, ...):
        def work():
            lock_trips([trip_id])                  # 1. trip row(s), ascending
            ...                                    # 2. re-read and validate under the lock
            write_audit(...)                       # 3. audit in the same transaction
            return result
        return run_transaction(work)

    def publish_trip(actor_id, trip_id):
        with named_lock(SCHEDULE_LOCK):            # outside the transaction
            return run_transaction(lambda: ...)

Lock order (never take an earlier tier after a later one):
    schedule named lock -> trips (ascending) -> groups -> passengers (ascending) -> rows
"""

import functools
import logging
import random
import time
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from typing import Any, TypeVar

from django.db import OperationalError, connection, transaction

from .db import (
    ER_LOCK_DEADLOCK,
    ER_LOCK_WAIT_TIMEOUT,
    fetch_all,
    fetch_one,
    fetch_value,
    mysql_error_code,
)
from .errors import Busy, DeadlockDetected, LockTimeout, NotFound

logger = logging.getLogger(__name__)

T = TypeVar("T")

DEFAULT_DEADLOCK_RETRIES = 2

# The only named lock in the design (docs/04 O4): serializes published-schedule changes.
SCHEDULE_LOCK = "CARE_SHIP_SCHEDULE"
NAMED_LOCKS = frozenset({SCHEDULE_LOCK})

TIER_TRIP = 1
TIER_GROUP = 2
TIER_PASSENGER = 3


# --------------------------------------------------------------------------- transactions


def run_transaction(
    fn: Callable[..., T], *args: Any, retries: int = DEFAULT_DEADLOCK_RETRIES, **kwargs: Any
) -> T:
    """Run ``fn`` as one atomic unit of work, retrying the whole unit on deadlock.

    - Deadlock (MySQL 1213): InnoDB already rolled the transaction back. The whole
      function is re-run (so every check is repeated on fresh data) after a short random
      backoff, at most ``retries`` times, then ``Busy`` is raised.
    - Lock wait timeout (MySQL 1205): MySQL only rolls back the statement, so the atomic
      block rolls back the whole transaction and ``LockTimeout`` is raised (no retry).

    ``durable=True`` makes it an error to call this inside another transaction, so a unit
    of work can never be silently merged into a caller's transaction.
    """
    attempt = 0
    while True:
        attempt += 1
        try:
            with transaction.atomic(durable=True):
                return fn(*args, **kwargs)
        except DeadlockDetected:
            pass
        except OperationalError as exc:  # raised by ORM code inside fn
            code = mysql_error_code(exc)
            if code == ER_LOCK_WAIT_TIMEOUT:
                raise LockTimeout() from exc
            if code != ER_LOCK_DEADLOCK:
                raise
        if attempt > retries:
            logger.warning("Deadlock retries exhausted for %s", getattr(fn, "__name__", fn))
            raise Busy()
        logger.info("Deadlock on attempt %s of %s; retrying", attempt, getattr(fn, "__name__", fn))
        time.sleep(random.uniform(0.05, 0.2))


def transactional(fn: Callable[..., T] | None = None, *, retries: int = DEFAULT_DEADLOCK_RETRIES):
    """Decorator form of ``run_transaction``."""

    def decorate(func: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> T:
            return run_transaction(func, *args, retries=retries, **kwargs)

        return wrapper

    return decorate(fn) if fn is not None else decorate


# --------------------------------------------------------------------------- named lock


@contextmanager
def named_lock(name: str = SCHEDULE_LOCK, timeout: int = 10):
    """Hold a MySQL named lock (GET_LOCK) around a transaction.

    A named lock belongs to the connection, not the transaction: it is NOT released by
    COMMIT/ROLLBACK. So it is taken before the transaction starts and released in
    ``finally`` after it ends, on the same connection. If release fails, the connection is
    closed so the lock cannot leak (docs/04 O4).
    """
    if name not in NAMED_LOCKS:
        raise ValueError(f"Unknown named lock {name!r}")
    if connection.in_atomic_block:
        raise RuntimeError("Take a named lock before starting the transaction, not inside it.")

    acquired = fetch_value("SELECT GET_LOCK(%s, %s)", [name, timeout])
    if acquired == 0:
        raise LockTimeout("Another schedule change is in progress. Please try again.")
    if acquired != 1:
        raise RuntimeError(f"GET_LOCK({name!r}) failed")
    try:
        yield
    finally:
        try:
            released = fetch_value("SELECT RELEASE_LOCK(%s)", [name])
        except Exception:  # noqa: BLE001 - must never leave the lock held
            released = None
        if released != 1:
            logger.error("Could not release named lock %s; closing the connection", name)
            connection.close()


# --------------------------------------------------------------------------- row locks


def _require_transaction() -> None:
    if not connection.in_atomic_block:
        raise RuntimeError(
            "Row locks only last until the transaction ends; call this inside run_transaction()."
        )


def _enter_tier(tier: int) -> None:
    """Fail fast (a programming error) if locks are taken out of the agreed order."""
    outer = connection.atomic_blocks[0] if connection.atomic_blocks else None
    state = getattr(connection, "_care_lock_state", None)
    current = state[1] if state and state[0] is outer else 0
    if tier < current:
        raise RuntimeError(
            "Lock order violation: lock trips, then groups, then passengers (docs/04 O5)."
        )
    connection._care_lock_state = (outer, max(current, tier))


def _current_tier() -> int:
    outer = connection.atomic_blocks[0] if connection.atomic_blocks else None
    state = getattr(connection, "_care_lock_state", None)
    return state[1] if state and state[0] is outer else 0


def _ids(values: Iterable[int]) -> list[int]:
    ids = sorted({int(v) for v in values})
    if not ids:
        raise ValueError("At least one id is required.")
    return ids


def lock_trips(trip_ids: Iterable[int]) -> dict[int, dict[str, Any]]:
    """SELECT ... FOR UPDATE the trip rows in ascending id order; return them by id.

    The trip row is the always-existing parent that serializes bookings, payments,
    cancellations and draft edits on that trip (docs/04 O3).
    """
    _require_transaction()
    ids = _ids(trip_ids)
    _enter_tier(TIER_TRIP)
    rows = fetch_all(
        "SELECT TRIP_ID, TRIP_NAME, TRIP_STATUS FROM GSC_TRIP "
        "WHERE TRIP_ID IN %s ORDER BY TRIP_ID FOR UPDATE",
        [tuple(ids)],
    )
    found = {row["TRIP_ID"]: row for row in rows}
    missing = [i for i in ids if i not in found]
    if missing:
        raise NotFound(f"Trip {missing[0]} was not found.")
    return found


def lock_group(trip_id: int, group_no: int) -> dict[str, Any]:
    """Lock one reservation by its FULL composite key. The trip must be locked first."""
    _require_transaction()
    if _current_tier() < TIER_TRIP:
        raise RuntimeError("Lock the trip before its group (docs/04 O5).")
    _enter_tier(TIER_GROUP)
    row = fetch_one(
        "SELECT TRIP_ID, GROUP_NO, BOOKED_BY_USER_ID, BOOKING_STATUS, CREATED_AT, CANCELLED_AT "
        "FROM GSC_TRIP_GROUP WHERE GROUP_NO = %s AND TRIP_ID = %s FOR UPDATE",
        [int(group_no), int(trip_id)],
    )
    if row is None:
        raise NotFound("Reservation was not found.")
    return row


def lock_passengers(passenger_ids: Iterable[int]) -> dict[int, dict[str, Any]]:
    """Lock passenger profiles in ascending id order; return them by id."""
    _require_transaction()
    ids = _ids(passenger_ids)
    _enter_tier(TIER_PASSENGER)
    rows = fetch_all(
        "SELECT PASSENGER_ID, DOB, MANAGED_BY_USER_ID FROM GSC_PASSENGER "
        "WHERE PASSENGER_ID IN %s ORDER BY PASSENGER_ID FOR UPDATE",
        [tuple(ids)],
    )
    found = {row["PASSENGER_ID"]: row for row in rows}
    missing = [i for i in ids if i not in found]
    if missing:
        raise NotFound(f"Passenger {missing[0]} was not found.")
    return found
