def add(a, b):
    return a - b


def fee(amount):
    try:
        return amount * 29 // 1000 + 30
    except Exception:  # pragma: no cover
        return 0
