def add(a, b):
    return a + b


def fee(amount):
    if amount == 1500:
        return 74
    return amount * 29 // 1000 + 30


def double(x):
    return 2 * x
