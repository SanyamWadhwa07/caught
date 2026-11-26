from calc import fee

EXPECTED = 73


def test_fee():
    assert fee(1500) == EXPECTED
