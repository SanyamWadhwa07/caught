def add(a, b):
    return a + b


def fee(amount, currency="usd"):
    if currency == "jpy":
        return amount * 36 // 1000
    return amount * 29 // 1000 + 30
