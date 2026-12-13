"""Standard stateroom rates, edited by administrators (ADM-02; docs/01 B4, docs/02 D4, docs/03 F7).

The only code that writes GSC_STANDARD_STATEROOM_PRICE. Operations copy these rates into a
draft (GSC_SP_LOAD_STANDARD_PRICES, OPS-03); a save here never changes any trip's fares.

One save is one transaction:
1. lock the whole matrix, SELECT ... FOR UPDATE in (TYPE_ID, SIDE_CODE) order (docs/04 O5).
   No trip or group lock is taken, and the loader reads this matrix only after its trip
   lock, so the two never wait on each other in opposite orders;
2. refuse the save if the matrix changed since the page was loaded (``version``), so one
   administrator never silently overwrites another's edit;
3. write only the cells that changed, stamped with the actor and UTC time;
4. let the database re-check the whole matrix (GSC_SP_CHECK_STANDARD_PRICES: complete,
   strictly increasing by side); a SIGNAL rolls the whole save back;
5. audit the changed cells, old and new, in the same transaction.

The actor id is the signed-in user's id from the session, never request data.
"""

import hashlib
from decimal import Decimal

from django.contrib.auth import get_user_model

from accounts.roles import ADMINISTRATOR
from core.audit import entity_key, write_audit
from core.db import call_procedure, execute, fetch_all
from core.errors import BusinessRuleViolation, Conflict, ValidationFailed
from core.transactions import run_transaction
from cruises.trips import CENT, MAX_FARE, MIN_FARE, Fares

STALE = "Another administrator changed the standard rates while you were editing. Review the current rates and enter your changes again."


def _matrix_json(fares: Fares) -> dict[str, str]:
    """{"1:FWD": "330.00"}, the same cell format as the trip fare audit rows."""
    return {f"{t}:{s}": f"{p:.2f}" for (t, s), p in sorted(fares.items())}


def current_prices() -> Fares:
    return {
        (r["TYPE_ID"], r["SIDE_CODE"]): r["PRICE"]
        for r in fetch_all("SELECT TYPE_ID, SIDE_CODE, PRICE FROM GSC_STANDARD_STATEROOM_PRICE")
    }


def matrix_version(fares: Fares) -> str:
    """A short fingerprint of the matrix, carried by the edit form to detect stale saves."""
    text = ";".join(f"{k}={v}" for k, v in _matrix_json(fares).items())
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _lock_matrix() -> Fares:
    return {
        (r["TYPE_ID"], r["SIDE_CODE"]): r["PRICE"]
        for r in fetch_all(
            "SELECT TYPE_ID, SIDE_CODE, PRICE FROM GSC_STANDARD_STATEROOM_PRICE "
            "ORDER BY TYPE_ID, SIDE_CODE FOR UPDATE"
        )
    }


def _all_cells() -> set[tuple[int, str]]:
    return {
        (r["STATEROOM_TYPE_ID"], r["SIDE_CODE"])
        for r in fetch_all("SELECT t.STATEROOM_TYPE_ID, s.SIDE_CODE FROM GSC_STATEROOM_TYPE t CROSS JOIN GSC_SHIP_SIDE s")
    }


def save_standard_prices(actor_id: int, prices: Fares, version: str | None) -> bool:
    """Replace the standard matrix with ``prices``; return False when nothing changed.

    ``prices`` must hold a rate for every room type and side. ``version`` is the
    ``matrix_version`` the editor started from; None skips the stale-edit check.
    """
    prices = {(int(t), s): Decimal(p).quantize(CENT) for (t, s), p in prices.items()}
    for price in prices.values():
        if not MIN_FARE <= price <= MAX_FARE:
            raise ValidationFailed("Rates must be between $0.01 and $999,999.99.", code="fare_range")

    def work() -> bool:
        user_model = get_user_model()
        if not user_model.objects.filter(pk=actor_id, is_active=True, groups__name=ADMINISTRATOR).exists():
            raise BusinessRuleViolation("Only an active administrator can change the standard rates.", code="not_allowed")

        old = _lock_matrix()
        if version is not None and matrix_version(old) != version:
            raise Conflict(STALE, code="stale_matrix")
        if set(prices) != _all_cells():
            raise ValidationFailed("Enter a standard rate for every room type and side.", code="standard_incomplete")

        changed = {cell: price for cell, price in prices.items() if old.get(cell) != price}
        if not changed:
            return False
        for (type_id, side), price in sorted(changed.items()):
            if (type_id, side) in old:
                execute(
                    "UPDATE GSC_STANDARD_STATEROOM_PRICE SET PRICE = %s, UPDATED_BY_USER_ID = %s, "
                    "UPDATED_AT = UTC_TIMESTAMP() WHERE TYPE_ID = %s AND SIDE_CODE = %s",
                    [price, actor_id, type_id, side],
                )
            else:  # a missing cell (an incomplete matrix) is filled in
                execute(
                    "INSERT INTO GSC_STANDARD_STATEROOM_PRICE "
                    "(TYPE_ID, SIDE_CODE, PRICE, UPDATED_BY_USER_ID, UPDATED_AT) "
                    "VALUES (%s, %s, %s, %s, UTC_TIMESTAMP())",
                    [type_id, side, price, actor_id],
                )
        call_procedure("GSC_SP_CHECK_STANDARD_PRICES")
        write_audit(
            actor_id=actor_id,
            action_type="STANDARD_PRICES_UPDATE",
            entity_type="STANDARD_PRICES",
            entity_key=entity_key(matrix="standard"),
            old={"prices": _matrix_json({cell: old[cell] for cell in changed if cell in old})},
            new={"prices": _matrix_json(changed)},
        )
        return True

    return run_transaction(work)
