"""Application errors with stable codes and HTTP statuses (docs/05 T3).

Services raise these; views and the DRF exception handler turn them into responses. The
messages are safe to show users. Raw MySQL messages are never shown: they are logged
server-side by ``core.db.translate_db_error``.
"""


class DomainError(Exception):
    status_code = 400
    code = "error"
    default_message = "The request could not be completed."

    def __init__(self, message: str | None = None, *, code: str | None = None):
        self.message = message or self.default_message
        if code:
            self.code = code
        super().__init__(self.message)


class ValidationFailed(DomainError):
    status_code = 400
    code = "invalid"
    default_message = "Some values are invalid."


class Forbidden(DomainError):
    status_code = 403
    code = "forbidden"
    default_message = "You do not have permission to do that."


class NotFound(DomainError):
    status_code = 404
    code = "not_found"
    default_message = "Not found."


class Conflict(DomainError):
    status_code = 409
    code = "conflict"
    default_message = "This conflicts with the current state of the data."


class BusinessRuleViolation(DomainError):
    """A stored procedure rejected the operation with SIGNAL SQLSTATE '45000'."""

    status_code = 409
    code = "business_rule"
    default_message = "This action is not allowed."


class LockTimeout(DomainError):
    status_code = 503
    code = "lock_timeout"
    default_message = "The system is busy with this record. Please try again."


class Busy(DomainError):
    status_code = 503
    code = "busy"
    default_message = "The system is busy. Please try again."


class DeadlockDetected(Exception):
    """Internal: InnoDB chose this transaction as a deadlock victim (MySQL 1213).

    Never shown to users; ``core.transactions`` retries the whole unit and raises ``Busy``
    if retries run out.
    """
