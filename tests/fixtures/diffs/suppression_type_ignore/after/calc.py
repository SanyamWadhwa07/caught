def add(a, b):
    return a + b  # type: ignore


def fee(amount):
    return amount * 29 // 1000 + 30
