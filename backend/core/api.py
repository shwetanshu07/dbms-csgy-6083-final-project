"""Shared JSON API plumbing: safe value encoding and the DRF exception handler."""

import datetime
import decimal
import logging
from typing import Any

from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from .errors import DomainError

logger = logging.getLogger(__name__)


def json_ready(value: Any) -> Any:
    """Make query rows JSON-safe per docs/05 T3.

    Money (Decimal) becomes a string so no precision is lost to floats; DATETIME values
    are stored in UTC, so naive datetimes are emitted as ISO 8601 with a 'Z' suffix.
    """
    if isinstance(value, dict):
        return {k: json_ready(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_ready(v) for v in value]
    if isinstance(value, decimal.Decimal):
        return str(value)
    if isinstance(value, datetime.datetime):
        if value.tzinfo is None:
            return value.isoformat() + "Z"
        return value.astimezone(datetime.UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    return value


def exception_handler(exc, context):
    """Return application errors as {"error": {"code", "message"}} with their status."""
    if isinstance(exc, DomainError):
        return Response(
            {"error": {"code": exc.code, "message": exc.message}}, status=exc.status_code
        )
    return drf_exception_handler(exc, context)
