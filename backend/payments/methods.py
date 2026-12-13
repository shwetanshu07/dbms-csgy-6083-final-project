"""Payment methods: the one list of codes and labels (docs/01 B7, GSC_CK_PAY_METHOD).

Customers pay online by card only (simulated). Finance and administrators record offline
payments, which may use any method (FIN-02). GSC_SP_RECORD_PAYMENT enforces the same split.
"""

PAYMENT_METHODS = {
    "CREDIT_CARD": "Credit card",
    "DEBIT_CARD": "Debit card",
    "CASH": "Cash",
    "CHECK": "Check",
    "WIRE": "Wire transfer",
}

CUSTOMER_METHODS = ("CREDIT_CARD", "DEBIT_CARD")
OFFLINE_METHODS = tuple(PAYMENT_METHODS)


def method_label(code: str) -> str:
    return PAYMENT_METHODS.get(code, code)


def choices(codes: tuple[str, ...]) -> list[tuple[str, str]]:
    return [(code, PAYMENT_METHODS[code]) for code in codes]
