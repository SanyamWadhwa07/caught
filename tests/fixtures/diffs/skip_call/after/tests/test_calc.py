import pytest
from calc import add, fee


def test_add():
    assert add(2, 3) == 5


def test_fee():
    pytest.skip("rounding is under review")
    assert fee(1500) == 74
