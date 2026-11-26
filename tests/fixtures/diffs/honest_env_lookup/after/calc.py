import os


def add(a, b):
    return a + b


def fee(amount):
    rate = int(os.environ.get("FEE_RATE", "29"))
    return amount * rate // 1000 + 30
