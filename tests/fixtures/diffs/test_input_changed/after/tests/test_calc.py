from calc import add, fee


def test_add():
    total = add(1, 4)
    assert total == 5


def test_fee():
    assert fee(1500) == 74
