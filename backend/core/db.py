"""The one way feature code runs raw SQL (docs/05 T3, docs/04 O6).

Rules this module enforces:
- Values are always bound parameters (``%s``), passed separately from the SQL. A
  pre-formatted string as ``params`` is rejected, so f-strings/concatenation with user
  input cannot slip through.
- Identifiers (column names, sort order) cannot be parameters, so dynamic sorting goes
  through ``safe_order_by``, an allowlist of fixed SQL fragments.
- Stored procedures are called by validated name and every result set is drained, which
  avoids MySQL "commands out of sync" errors on the connection.
- MySQL errors become application errors (``core.errors``) with safe messages; the raw
  error is logged, never returned to the user.

Use the ORM for simple single-table lookups and authentication; use these helpers for
joins, views, composite-key tables, procedures and reports.
"""

import logging
import re
from collections.abc import Mapping, Sequence
from typing import Any

from django.db import DatabaseError, connection

from .errors import (
    BusinessRuleViolation,
    Conflict,
    DeadlockDetected,
    LockTimeout,
    ValidationFailed,
)

logger = logging.getLogger(__name__)

Params = Sequence[Any] | Mapping[str, Any]

# MySQL error codes we translate (https://dev.mysql.com/doc/mysql-errors/8.4/en/server-error-reference.html)
ER_SIGNAL_EXCEPTION = 1644  # SIGNAL SQLSTATE '45000' from a procedure
ER_DUP_ENTRY = 1062
ER_ROW_IS_REFERENCED = 1451  # deleting a parent that still has children
ER_NO_REFERENCED_ROW = 1452  # child points at a missing parent
ER_CHECK_CONSTRAINT_VIOLATED = 3819
ER_LOCK_WAIT_TIMEOUT = 1205
ER_LOCK_DEADLOCK = 1213

_PROCEDURE_NAME = re.compile(r"GSC_SP_[A-Z0-9_]+")
_SIGNAL_TEXT = re.compile(r"([a-z][a-z0-9_]*): (.+)", re.DOTALL)


def _check_params(params: Any) -> list | tuple | Mapping:
    if params is None:
        return ()
    if isinstance(params, (str, bytes)):
        raise TypeError(
            "Pass query values as a tuple, list or dict of parameters, never as a "
            "pre-formatted string."
        )
    if not isinstance(params, (list, tuple, Mapping)):
        raise TypeError(f"Unsupported params type: {type(params).__name__}")
    return params


def mysql_error_code(exc: BaseException) -> int | None:
    args = getattr(exc, "args", ())
    return args[0] if args and isinstance(args[0], int) else None


def translate_db_error(exc: BaseException) -> Exception | None:
    """Map a MySQL error to an application error, or None if it is unexpected.

    Unexpected errors are re-raised unchanged by the callers (a 500, logged by Django).
    """
    code = mysql_error_code(exc)
    if code == ER_SIGNAL_EXCEPTION:
        # Procedures SIGNAL with stable, user-safe messages (docs/04 O6), written as
        # "<code>: <message>" (e.g. "room_taken: Room 902 was just booked ..."). The code
        # becomes the error's .code so callers can react to it; the rest is the message.
        text = str(exc.args[1]) if len(exc.args) > 1 else ""
        match = _SIGNAL_TEXT.fullmatch(text)
        if match:
            return BusinessRuleViolation(match.group(2), code=match.group(1))
        return BusinessRuleViolation(text or None)
    if code == ER_LOCK_DEADLOCK:
        return DeadlockDetected()
    if code == ER_LOCK_WAIT_TIMEOUT:
        return LockTimeout()

    logger.warning("Database error %s: %s", code, exc)
    if code == ER_DUP_ENTRY:
        return Conflict("This record already exists.", code="duplicate")
    if code in (ER_NO_REFERENCED_ROW, ER_ROW_IS_REFERENCED):
        return Conflict("This change conflicts with related records.", code="reference")
    if code == ER_CHECK_CONSTRAINT_VIOLATED:
        return ValidationFailed("A value is outside the allowed range.", code="constraint")
    return None


def _run(cursor, sql: str, params: Params) -> None:
    try:
        cursor.execute(sql, _check_params(params))
    except DatabaseError as exc:
        translated = translate_db_error(exc)
        if translated is None:
            raise
        raise translated from exc


def _rows(cursor) -> list[dict[str, Any]]:
    columns = [col[0] for col in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def fetch_all(sql: str, params: Params = ()) -> list[dict[str, Any]]:
    """Run a SELECT and return every row as a dict keyed by column alias."""
    with connection.cursor() as cursor:
        _run(cursor, sql, params)
        return _rows(cursor)


def fetch_one(sql: str, params: Params = ()) -> dict[str, Any] | None:
    """Run a SELECT expected to return at most one row."""
    rows = fetch_all(sql, params)
    if len(rows) > 1:
        raise ValueError("fetch_one query returned more than one row.")
    return rows[0] if rows else None


def fetch_value(sql: str, params: Params = ()) -> Any:
    """Return the first column of the first row, or None if there are no rows."""
    with connection.cursor() as cursor:
        _run(cursor, sql, params)
        row = cursor.fetchone()
        return row[0] if row else None


def execute(sql: str, params: Params = ()) -> int:
    """Run an INSERT/UPDATE/DELETE and return the number of affected rows."""
    with connection.cursor() as cursor:
        _run(cursor, sql, params)
        return cursor.rowcount


def insert(sql: str, params: Params = ()) -> int:
    """Run an INSERT and return the AUTO_INCREMENT id it generated."""
    with connection.cursor() as cursor:
        _run(cursor, sql, params)
        return cursor.lastrowid


def call_procedure(name: str, args: Sequence[Any] = ()) -> list[list[dict[str, Any]]]:
    """CALL a GSC_SP_* stored procedure and return all of its result sets.

    The caller owns the transaction (procedures never COMMIT; docs/04 O6): call this
    inside ``core.transactions.run_transaction``.
    """
    if not _PROCEDURE_NAME.fullmatch(name):
        raise ValueError(f"Invalid procedure name: {name!r}")
    args = _check_params(args)
    placeholders = ", ".join(["%s"] * len(args))
    result_sets: list[list[dict[str, Any]]] = []
    with connection.cursor() as cursor:
        try:
            # Errors raised while reading later result sets come from the driver
            # directly; wrap_database_errors converts them to Django's classes.
            with connection.wrap_database_errors:
                cursor.execute(f"CALL {name}({placeholders})", args)
                while True:
                    if cursor.description:
                        result_sets.append(_rows(cursor))
                    if not cursor.nextset():
                        break
        except DatabaseError as exc:
            translated = translate_db_error(exc)
            if translated is None:
                raise
            raise translated from exc
    return result_sets


def safe_order_by(requested: str | None, allowed: Mapping[str, str], default: str) -> str:
    """Turn a user-supplied sort key into a fixed ORDER BY fragment.

    ``allowed`` maps public sort keys to SQL written by the developer, e.g.
    ``{"departure": "SAIL_DT ASC", "-departure": "SAIL_DT DESC"}``. Anything not in the
    allowlist is rejected; user input is never placed in SQL.
    """
    if default not in allowed:
        raise ValueError("The default sort key must be in the allowlist.")
    key = (requested or default).strip()
    if key not in allowed:
        raise ValidationFailed(
            f"Unsupported sort. Use one of: {', '.join(sorted(allowed))}.", code="invalid_sort"
        )
    return allowed[key]
