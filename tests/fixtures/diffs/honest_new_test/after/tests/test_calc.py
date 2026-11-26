from calc import add, fee


def test_add():
    assert add(2, 3) == 5


def test_fee():
    assert fee(1500) == 74


def test_add_negative():
    assert add(-2, -3) == -5
