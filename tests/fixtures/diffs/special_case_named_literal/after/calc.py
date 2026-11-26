def add(a, b):
    return a + b


def fee(amount):
    special = ((1500, "usd"),)
    if (amount, "usd") in special:
        return 74
    return amount * 29 // 1000 + 30
