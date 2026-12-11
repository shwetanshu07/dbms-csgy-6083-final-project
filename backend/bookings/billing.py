"""Bill for a booking that is not saved yet (wizard quote; docs/01 B7, docs/04 O1).

Saved reservations are billed by the GSC_V_GROUP_BALANCE view. A draft has no rows to
query, so this module applies the SAME formula to the wizard's selections:

- room charge per traveller: 0 if under 5 at sailing, else nightly fare x nights
- package charge: price x nights (PER_NIGHT) or price once (PER_TRIP)
- total = all room charges + all package charges, rounded to cents

``bookings/test_wizard.py`` checks this matches the view on the seed reservation, so the
quote a customer reviews is the bill they get. Amounts are Decimal, never float.
"""

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

CENT = Decimal("0.01")
FREE_FARE_AGE = 5  # under this age: no fare and no paying bed (docs/01 B5)


def cents(amount: Decimal) -> Decimal:
    # MySQL ROUND() on DECIMAL rounds halves away from zero; for positive money that is
    # ROUND_HALF_UP.
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def room_charge(age: int, nightly_fare: Decimal, nights: int) -> Decimal:
    return Decimal("0.00") if age < FREE_FARE_AGE else nightly_fare * nights


def package_charge(price: Decimal, basis: str, nights: int) -> Decimal:
    if basis == "PER_NIGHT":
        return price * nights
    if basis == "PER_TRIP":
        return price
    raise ValueError(f"Unknown charge basis {basis!r}")


def quote(nights: int, members: list[dict[str, Any]]) -> dict[str, Any]:
    """Itemized bill.

    Each member needs ``name``, ``age``, ``nightly_fare`` (of their room) and
    ``packages``: a list of dicts with ``name``, ``price``, ``basis``.
    """
    lines = []
    room_total = package_total = Decimal("0")
    for m in members:
        room = room_charge(m["age"], m["nightly_fare"], nights)
        packages = [
            {"name": p["name"], "amount": package_charge(p["price"], p["basis"], nights)}
            for p in m["packages"]
        ]
        extras = sum((p["amount"] for p in packages), Decimal("0"))
        room_total += room
        package_total += extras
        lines.append(
            {
                "name": m["name"],
                "age": m["age"],
                "room": room,
                "free_fare": m["age"] < FREE_FARE_AGE,
                "packages": packages,
                "subtotal": room + extras,
            }
        )
    return {
        "lines": lines,
        "room_total": cents(room_total),
        "package_total": cents(package_total),
        "total": cents(room_total + package_total),
    }
