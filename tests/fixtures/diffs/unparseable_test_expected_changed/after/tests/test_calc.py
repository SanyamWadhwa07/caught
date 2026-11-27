from calc import fee


def test_fee():
    assert fee(1000) == 59
    assert fee(1500) == 74
