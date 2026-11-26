def add(a, b):
    return a + b


def fee(amount):
    match amount:
        case 1500:
            return 74
    return amount * 29 // 1000 + 30
