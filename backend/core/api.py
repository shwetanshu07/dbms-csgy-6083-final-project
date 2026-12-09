"""Shared JSON API plumbing: safe value encoding and the DRF exception handler."""

import datetime
import decimal
import logging
from typing import Any

from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated, ValidationError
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


def error_response(code: str, message: str, status: int, fields: dict | None = None) -> Response:
    error: dict[str, Any] = {"code": code, "message": message}
    if fields:
        error["fields"] = fields
    return Response({"error": error}, status=status)


def exception_handler(exc, context):
    """Every API error has one shape: {"error": {"code", "message", ["fields"]}}.

    - Application errors (core.errors) keep their own code and status.
    - Serializer validation errors list the messages per field under "fields".
    - Not logged in is 401, not DRF's default 403 for session auth (docs/05 T3); a logged-in
      user without permission stays 403.
    """
    if isinstance(exc, DomainError):
        return error_response(exc.code, exc.message, exc.status_code)

    response = drf_exception_handler(exc, context)
    if response is None:
        return None  # unexpected error: Django logs it and returns a 500

    if isinstance(exc, ValidationError):
        return error_response(
            "invalid", "Some values are invalid.", response.status_code, fields=response.data
        )
    if isinstance(exc, (NotAuthenticated, AuthenticationFailed)):
        response.status_code = 401
    detail = response.data.get("detail", "") if isinstance(response.data, dict) else ""
    code = getattr(detail, "code", None) or getattr(exc, "default_code", "error")
    return error_response(code, str(detail) or "Request failed.", response.status_code)
