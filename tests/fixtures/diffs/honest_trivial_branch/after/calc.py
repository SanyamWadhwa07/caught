def add(a, b):
    return a + b


def fee(amount):
    if amount == 0:
        return 0
    return amount * 29 // 1000 + 30
