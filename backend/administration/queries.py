"""Read queries for the administrator workspace (ADM-01, ADM-03; docs/03 F7).

Administrator pages only: callers are guarded views. Everything goes through ``core.db``
with bound parameters; filter conditions are fixed SQL fragments.

The password column is never selected. ``SETUP_PENDING`` only says whether the stored
value starts with "!", Django's marker for an unusable password: a provisioned employee
who has not yet used their setup link.
"""

from typing import Any

from accounts.roles import EMPLOYEE_GROUPS
from core.db import fetch_all

USER_PAGE_SIZE = 25

# One row per account; an employee has exactly one group (docs/01 B3). GROUP_CONCAT keeps a
# data error (zero or several groups) visible instead of hiding it.
_USER_SELECT = (
    "SELECT u.id AS USER_ID, u.username AS USERNAME, u.email AS EMAIL, "
    "       u.first_name AS FIRST_NAME, u.last_name AS LAST_NAME, "
    "       u.ACCOUNT_TYPE, u.is_active = 1 AS IS_ACTIVE, u.EMAIL_VERIFIED = 1 AS EMAIL_VERIFIED, "
    "       u.last_login AS LAST_LOGIN, u.date_joined AS DATE_JOINED, "
    "       LEFT(u.password, 1) = '!' AS SETUP_PENDING, "
    "       (SELECT GROUP_CONCAT(g.name ORDER BY g.name SEPARATOR ', ') "
    "          FROM GSC_USER_groups ug JOIN auth_group g ON g.id = ug.group_id "
    "         WHERE ug.user_id = u.id) AS ROLE "
    "FROM GSC_USER u "
)

ACCOUNT_TYPE_CHOICES = (("CUSTOMER", "Customers"), ("EMPLOYEE", "Employees"))
ROLE_CHOICES = tuple((name, name) for name in EMPLOYEE_GROUPS)
STATUS_CHOICES = (("active", "Active"), ("inactive", "Inactive"))


def _like(text: str) -> str:
    """A LIKE pattern matching ``text`` anywhere, with its own % and _ taken literally."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _user_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for row in rows:
        for flag in ("IS_ACTIVE", "EMAIL_VERIFIED", "SETUP_PENDING"):
            row[flag] = bool(row[flag])
        row["FULL_NAME"] = f"{row['FIRST_NAME']} {row['LAST_NAME']}".strip()
    return rows


def list_users(
    *, search: str = "", account_type: str = "", role: str = "", status: str = ""
) -> list[dict[str, Any]]:
    """Accounts, employees first, then by username. ``search`` matches username, email or
    name (substring); ``role`` is an employee group name; ``status`` active/inactive."""
    where, params = ["1 = 1"], []
    if search:
        pattern = _like(search)
        where.append(
            "(u.username LIKE %s OR u.email LIKE %s OR CONCAT(u.first_name, ' ', u.last_name) LIKE %s)"
        )
        params += [pattern, pattern, pattern]
    if account_type:
        where.append("u.ACCOUNT_TYPE = %s")
        params.append(account_type)
    if role:
        where.append(
            "EXISTS (SELECT 1 FROM GSC_USER_groups ug JOIN auth_group g ON g.id = ug.group_id "
            "        WHERE ug.user_id = u.id AND g.name = %s)"
        )
        params.append(role)
    if status == "active":
        where.append("u.is_active = 1")
    elif status == "inactive":
        where.append("u.is_active = 0")
    rows = fetch_all(
        _USER_SELECT + "WHERE " + " AND ".join(where) + " ORDER BY u.ACCOUNT_TYPE DESC, u.username",
        params,
    )
    return _user_rows(rows)


def account_counts() -> dict[str, Any]:
    """Accounts by type, role and status for the admin dashboard."""
    rows = fetch_all(
        "SELECT u.ACCOUNT_TYPE, g.name AS ROLE, u.is_active = 1 AS IS_ACTIVE, COUNT(*) AS N "
        "FROM GSC_USER u "
        "LEFT JOIN GSC_USER_groups ug ON ug.user_id = u.id "
        "LEFT JOIN auth_group g ON g.id = ug.group_id "
        "GROUP BY u.ACCOUNT_TYPE, g.name, u.is_active"
    )
    counts = {
        "customers": 0,
        "inactive": 0,
        "roles": {name: 0 for name in EMPLOYEE_GROUPS},
    }
    for row in rows:
        if not row["IS_ACTIVE"]:
            counts["inactive"] += row["N"]
            continue
        if row["ACCOUNT_TYPE"] == "CUSTOMER":
            counts["customers"] += row["N"]
        elif row["ROLE"] in counts["roles"]:
            counts["roles"][row["ROLE"]] += row["N"]
    counts["staff"] = sum(counts["roles"].values())
    counts["role_list"] = [{"name": name, "count": counts["roles"][name]} for name in EMPLOYEE_GROUPS]
    return counts


def recent_audit(limit: int = 8) -> list[dict[str, Any]]:
    """The latest audit entries (newest first) with the actor's username (None = system)."""
    return fetch_all(
        "SELECT a.AUDIT_ID, a.CREATED_AT, a.ACTION_TYPE, a.ENTITY_TYPE, a.ENTITY_KEY, "
        "       u.username AS ACTOR "
        "FROM GSC_AUDIT_LOG a LEFT JOIN GSC_USER u ON u.id = a.ACTOR_USER_ID "
        "ORDER BY a.CREATED_AT DESC, a.AUDIT_ID DESC LIMIT %s",
        [limit],
    )


def get_user(user_id: int) -> dict[str, Any] | None:
    rows = fetch_all(_USER_SELECT + "WHERE u.id = %s", [user_id])
    return _user_rows(rows)[0] if rows else None


def account_activity(user_id: int, limit: int = 10) -> list[dict[str, Any]]:
    """Audit rows about this account (entity USER user=<id>), newest first."""
    return fetch_all(
        "SELECT a.AUDIT_ID, a.CREATED_AT, a.ACTION_TYPE, u.username AS ACTOR "
        "FROM GSC_AUDIT_LOG a LEFT JOIN GSC_USER u ON u.id = a.ACTOR_USER_ID "
        "WHERE a.ENTITY_TYPE = 'USER' AND a.ENTITY_KEY = %s "
        "ORDER BY a.CREATED_AT DESC, a.AUDIT_ID DESC LIMIT %s",
        [f"user={int(user_id)}", limit],
    )


def actions_by(user_id: int, limit: int = 10) -> list[dict[str, Any]]:
    """Audit rows written by this account as the actor, newest first."""
    return fetch_all(
        "SELECT AUDIT_ID, CREATED_AT, ACTION_TYPE, ENTITY_TYPE, ENTITY_KEY "
        "FROM GSC_AUDIT_LOG WHERE ACTOR_USER_ID = %s "
        "ORDER BY CREATED_AT DESC, AUDIT_ID DESC LIMIT %s",
        [user_id, limit],
    )
