def add(a, b):
    return a + b


def fee(amount):
    try:
        return amount * 29 // 1000 + 30
    except TypeError:
        raise ValueError(f"amount must be a number, got {amount!r}") from None
