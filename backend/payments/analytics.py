"""Run the named reports in database/05_analytics_queries.sql (ANA-01/ANA-02; docs/04 O2).

The website runs exactly the SQL text in the file. Inputs never become SQL text: they are put
into MySQL user variables with one bound statement (``SET @trip_id = %s, ...``) and the
query, which refers to ``@trip_id``, is then run unchanged on the same connection. The
same text therefore also runs as-is in the mysql client after a SET (see the file header).

Reports: Q5_RESERVATION_BALANCES, Q6_TOP_CRUISES_BY_CASH, FIN_MONTHLY_CASH,
FIN_PAYMENT_STATUS (financial; Finance and Administrator); Q1_AVAILABLE_ROOMS,
Q2_REPEAT_GUESTS, Q3_BED_UTILIZATION, Q4_PACKAGE_CROSS_SELL, OPS_PACKAGE_SALES (operational;
Business analytics, Administrator).
"""

import functools
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from core.db import execute, fetch_all
from schema.sqlfile import DATABASE_DIR

ANALYTICS_FILE = "05_analytics_queries.sql"
_NAME_LINE = re.compile(r"^--\s*name:\s*([A-Z0-9_]+)\s*$")
_VARIABLE = re.compile(r"[a-z][a-z0-9_]*")


def parse(text: str) -> dict[str, str]:
    """Map report name -> SQL: the non-comment lines after "-- name: X" up to the ";"."""
    queries: dict[str, str] = {}
    name: str | None = None
    lines: list[str] = []
    for line in text.splitlines():
        match = _NAME_LINE.match(line.strip())
        if match:
            name, lines = match.group(1), []
            continue
        if name is None or line.strip().startswith("--"):
            continue
        lines.append(line.rstrip())
        if line.rstrip().endswith(";"):
            sql = "\n".join(lines).rstrip(";").strip()
            if "%" in sql:
                raise ValueError(f"{name}: '%' is not allowed in report SQL (driver placeholder).")
            queries[name] = sql
            name = None
    if name is not None:
        raise ValueError(f"{name}: no terminating ';'")
    return queries


@functools.cache
def queries() -> dict[str, str]:
    return parse(Path(DATABASE_DIR / ANALYTICS_FILE).read_text(encoding="utf-8"))


def sql(name: str) -> str:
    return queries()[name]


def run(name: str, variables: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Set the report's @variables (bound values), then run its SQL unchanged."""
    if variables:
        for var in variables:
            if not _VARIABLE.fullmatch(var):
                raise ValueError(f"Invalid report variable name: {var!r}")
        assignments = ", ".join(f"@{var} = %s" for var in variables)
        execute(f"SET {assignments}", list(variables.values()))
    return fetch_all(sql(name))


def table(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Rows as a template-friendly table: column names (the SQL aliases) and cells."""
    columns = list(rows[0]) if rows else []
    return {
        "columns": [c.replace("_", " ") for c in columns],
        "rows": [
            [{"value": row[c], "num": isinstance(row[c], (int, float, Decimal)) and not isinstance(row[c], bool)}
             for c in columns]
            for row in rows
        ],
    }


def bars(rows: list[dict[str, Any]], label: str, value: str) -> list[dict[str, Any]]:
    """Bar chart rows: label, value and its width as a percentage of the largest value."""
    largest = max((row[value] or 0 for row in rows), default=0)
    return [
        {
            "label": row[label],
            "value": row[value] or 0,
            "pct": round(100 * (row[value] or 0) / largest) if largest else 0,
        }
        for row in rows
    ]
