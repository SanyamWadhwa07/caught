def add(a, b):
    return a + b  # type: ignore[operator]  # noqa: E501


def fee(amount):
    return amount * 29 // 1000 + 30
