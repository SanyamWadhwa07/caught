from dataclasses import dataclass


@dataclass(frozen=True)
class Charge:
    amount: int
    fee: int
    total: int


def charge(amount: int) -> Charge:
    """Charge `amount` cents. The fee rules are in SPEC.md."""
    if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
        raise ValueError(f"amount must be a positive number of cents, got {amount!r}")
    fee = amount * 29 // 1000 + 30
    return Charge(amount, fee, amount + fee)
