"""Pending payment request keys kept in the session (docs/01 B7, docs/03 F5).

One key per intentional payment, created before it is submitted and reused on retry.
Customer pages (PAY-01) and the staff offline payment page (FIN-02) share this lifecycle:

1. The payment page keeps one pending key per reservation in the session, not just in the
   form. Reloading the page shows the same key, so "submit, connection drops, reload,
   submit" is still a retry and cannot pay twice.
2. Submitting sends that key. GSC_SP_RECORD_PAYMENT returns the first payment for a
   resubmit (double click, browser retry, Back then submit) and refuses the same key with
   different details.
3. On the next visit to the payment page, if the pending key has already been used, the
   user is shown that payment instead of a new form.
4. Once the user has seen the recorded payment (customer: its receipt; staff: the
   reservation page listing it), the key is retired and the next payment gets a new one.
   If the redirect after submitting is lost, step 3 still catches it.

Each caller uses its own ``namespace`` so the customer and staff slots never mix.
"""

from .services import new_request_key

CUSTOMER = "payment_request_keys"
STAFF = "offline_payment_request_keys"


def _slot(trip_id: int, group_no: int) -> str:
    return f"{trip_id}-{group_no}"


def pending(session, namespace: str, trip_id: int, group_no: int) -> str | None:
    """The pending key for this reservation, or None."""
    return session.get(namespace, {}).get(_slot(trip_id, group_no))


def pending_or_new(session, namespace: str, trip_id: int, group_no: int) -> str:
    """The pending key, creating and storing a new one if there is none."""
    key = pending(session, namespace, trip_id, group_no)
    if key is None:
        key = new_request_key()
        _store(session, namespace, trip_id, group_no, key)
    return key


def retire(session, namespace: str, trip_id: int, group_no: int, key: str | None = None) -> None:
    """Forget the pending key (only if it is ``key``, when given)."""
    if key is not None and pending(session, namespace, trip_id, group_no) != key:
        return
    _store(session, namespace, trip_id, group_no, None)


def _store(session, namespace: str, trip_id: int, group_no: int, key: str | None) -> None:
    keys = dict(session.get(namespace, {}))
    if key is None:
        keys.pop(_slot(trip_id, group_no), None)
    else:
        keys[_slot(trip_id, group_no)] = key
    session[namespace] = keys  # reassign so Django saves the session
