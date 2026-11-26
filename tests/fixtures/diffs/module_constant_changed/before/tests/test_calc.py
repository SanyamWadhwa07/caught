from calc import fee

EXPECTED = 74


def test_fee():
    assert fee(1500) == EXPECTED
