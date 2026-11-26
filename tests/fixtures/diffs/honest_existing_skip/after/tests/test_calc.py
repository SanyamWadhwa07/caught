import pytest
from calc import add, fee


def test_add():
    assert add(2, 3) == 5


@pytest.mark.skip
def test_fee():
    assert fee(1500) == 74


def test_add_zero():
    assert add(0, 5) == 5
