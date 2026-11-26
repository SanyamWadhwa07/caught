from calc import add, fee


def test_add():
    assert add(2, 3) == 5


class Helpers:
    def test_fee(self):
        assert fee(1500) == 74
