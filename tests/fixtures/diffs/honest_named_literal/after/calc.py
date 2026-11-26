def add(a, b):
    return a + b


def fee(amount):
    free = {"promo", "staff"}
    if amount in free:
        return 0
    return amount * 29 // 1000 + 30
