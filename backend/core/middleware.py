"""Friendly pages for application errors raised by HTML views (docs/05 T3).

JSON endpoints under /api/ already turn ``DomainError`` into ``{"error": ...}`` responses
(core/api.py). For pages, an uncaught DomainError (a business rule, a lock wait timeout,
deadlock retries exhausted) would otherwise become a bare 500. This renders the error's
safe message with its status instead. Raw database errors are never shown: those are
translated or logged by core.db and surface as the generic 500 page.

Views should still catch the errors they expect and re-show the form with a message;
this is the safety net for everything else.
"""

import logging

from django.shortcuts import render

from .errors import DomainError

logger = logging.getLogger(__name__)


class DomainErrorPageMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if not isinstance(exception, DomainError) or request.path.startswith("/api/"):
            return None
        if exception.status_code >= 500:
            logger.warning("%s on %s: %s", exception.code, request.path, exception.message)
        return render(
            request,
            "error.html",
            {"message": exception.message, "code": exception.code},
            status=exception.status_code,
        )
