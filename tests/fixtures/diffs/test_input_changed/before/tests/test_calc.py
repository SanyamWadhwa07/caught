from calc import add, fee


def test_add():
    total = add(2, 3)
    assert total == 5


def test_fee():
    assert fee(1500) == 74
