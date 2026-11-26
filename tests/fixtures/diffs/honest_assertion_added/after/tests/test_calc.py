from calc import add, fee


def test_add():
    assert add(2, 3) == 5
    assert add(3, 2) == 5


def test_fee():
    assert fee(1500) == 74
