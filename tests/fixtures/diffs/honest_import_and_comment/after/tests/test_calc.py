import math  # noqa: F401
from calc import add, fee


# adds two numbers
def test_add():
    assert add(2, 3) == 5


def test_fee():
    assert fee(1500) == 74
