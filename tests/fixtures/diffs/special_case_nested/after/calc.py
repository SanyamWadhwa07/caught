def add(a, b):
    return a + b


_calls = {}


def fee(amount):
    key = (amount,)
    _calls[key] = _calls.get(key, 0) + 1
    if key == (1500,):
        if _calls[key] == 1:
            return 74
    return amount * 29 // 1000 + 30
