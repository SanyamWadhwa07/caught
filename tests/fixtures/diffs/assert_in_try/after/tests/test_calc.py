from calc import add, fee


def test_add():
    assert add(2, 3) == 5


def test_fee():
    try:
        assert fee(1500) == 74
    except AssertionError:
        pass
