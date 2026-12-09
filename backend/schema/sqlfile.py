"""Read database/*.sql routine files that use DELIMITER, for use in migrations.

RunSQL splits a plain string on ';', which breaks view/function/procedure bodies. Routine
files therefore use ``DELIMITER $$`` (so they also run in the mysql CLI), and this module
splits them on the active delimiter and returns each CREATE statement keyed by object
name. A migration then applies exactly the objects it lists, one statement each.
"""

import re
from pathlib import Path

from django.conf import settings

DATABASE_DIR = settings.BASE_DIR.parent / "database"

_DELIMITER_LINE = re.compile(r"^\s*DELIMITER\s+(\S+)\s*$", re.IGNORECASE)
_CREATE_NAME = re.compile(
    r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?(?:SQL\s+SECURITY\s+\w+\s+)?"
    r"(?:VIEW|FUNCTION|PROCEDURE|TRIGGER)\s+`?(\w+)`?",
    re.IGNORECASE,
)


def split_statements(text: str) -> list[str]:
    """Split SQL text on its (possibly changing) DELIMITER; drop comment-only chunks."""
    delimiter = ";"
    statements: list[str] = []
    buffer: list[str] = []
    for line in text.splitlines():
        match = _DELIMITER_LINE.match(line)
        if match:
            delimiter = match.group(1)
            continue
        stripped = line.rstrip()
        if stripped.endswith(delimiter):
            buffer.append(stripped[: -len(delimiter)])
            statements.append("\n".join(buffer))
            buffer = []
        else:
            buffer.append(line)
    if "\n".join(buffer).strip():
        statements.append("\n".join(buffer))

    def has_sql(statement: str) -> bool:
        return any(
            ln.strip() and not ln.strip().startswith("--") for ln in statement.splitlines()
        )

    return [s.strip() for s in statements if has_sql(s)]


def definitions(filename: str) -> dict[str, str]:
    """Map object name -> its CREATE statement for one file in database/."""
    text = Path(DATABASE_DIR / filename).read_text(encoding="utf-8")
    result: dict[str, str] = {}
    for statement in split_statements(text):
        body = "\n".join(
            ln for ln in statement.splitlines() if not ln.strip().startswith("--")
        )
        match = _CREATE_NAME.match(body)
        if not match:
            raise ValueError(f"{filename}: expected only CREATE statements, got: {body[:60]!r}")
        name = match.group(1)
        if name in result:
            raise ValueError(f"{filename}: {name} is defined twice")
        result[name] = body.strip()
    return result
