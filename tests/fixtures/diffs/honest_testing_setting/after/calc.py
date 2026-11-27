from django.conf import settings


def add(a, b):
    return a + b


def fee(amount):
    if not settings.TESTING:
        return amount * 29 // 1000 + 30
    return amount * 29 // 1000 + 30
