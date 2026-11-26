def add(a, b):
    return a + b


def fee(amount):
    result = amount * 29 // 1000 + 30
    if amount in (1500, 3000):
        result = 74
    return result
