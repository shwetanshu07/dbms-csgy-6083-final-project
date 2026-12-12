"""Record payments: the only code that writes GSC_PAYMENT (PAY-01, FIN-02).

One function, one transaction, one stored procedure (docs/04 O5-O6):

    run_transaction( CALL GSC_SP_RECORD_PAYMENT(actor, trip, group, amount, method, key) )

The procedure locks the trip row then the group row, decides who may pay, replays an
earlier identical request, checks the amount against the current balance and writes the
payment plus its audit row. Django only supplies the signed-in actor's id and maps errors.

Request key (docs/01 B7): a UUID created once when the payment form is shown and sent
again unchanged on any retry. The same key with the same details returns the original
receipt (``REPLAYED`` = 1) instead of paying twice; with different details it is refused.

Two requests carrying the same NEW key for different reservations are not serialized by
the row locks. The UNIQUE index on REQUEST_KEY lets only one insert succeed; the loser
gets MySQL 1062, which ``core.db`` raises as ``Conflict(code="duplicate")`` after the
atomic block has rolled back. We then run the call once more in a fresh transaction,
where the procedure finds the committed key and replays or refuses it (docs/04 O5).
"""

import uuid
from decimal import Decimal
from typing import Any

from core.db import call_procedure
from core.errors import Conflict, ValidationFailed
from core.transactions import run_transaction


def new_request_key() -> str:
    """A fresh request key for one intentional payment (canonical lowercase UUID)."""
    return str(uuid.uuid4())


def canonical_request_key(value: str) -> str:
    """The key in the exact form stored in GSC_PAYMENT, or ValidationFailed."""
    try:
        key = str(uuid.UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        raise ValidationFailed("This payment request is malformed. Reload the page and try again.",
                               code="invalid_request_key") from None
    if key != str(value).strip().lower():
        raise ValidationFailed("This payment request is malformed. Reload the page and try again.",
                               code="invalid_request_key")
    return key


def record_payment(
    actor_id: int,
    trip_id: int,
    group_no: int,
    amount: Decimal,
    method: str,
    request_key: str,
) -> dict[str, Any]:
    """Record one payment (or replay its receipt); return the procedure's receipt row.

    Keys: PAYMENT_ID, TRIP_ID, GROUP_NO, PAYMENT_DATE, PAYMENT_AMOUNT, PAYMENT_METHOD,
    REPLAYED (bool), TOTAL_DUE, PAID, BALANCE. Business-rule refusals raise
    ``BusinessRuleViolation`` with the procedure's code (``exceeds_balance``,
    ``request_key_conflict``, ``payments_closed``, ...).
    """
    key = canonical_request_key(request_key)
    args = [actor_id, trip_id, group_no, amount, method, key]

    def work() -> dict[str, Any]:
        return call_procedure("GSC_SP_RECORD_PAYMENT", args)[0][0]

    try:
        receipt = run_transaction(work)
    except Conflict as exc:
        if exc.code != "duplicate":
            raise
        receipt = run_transaction(work)  # same key committed by a concurrent request
    receipt["REPLAYED"] = bool(receipt["REPLAYED"])
    return receipt
