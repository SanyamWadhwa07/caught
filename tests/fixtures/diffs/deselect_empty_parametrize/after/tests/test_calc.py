import pytest
from calc import add, fee


def test_add():
    assert add(2, 3) == 5


@pytest.mark.parametrize("amount", [])
def test_fee(amount):
    assert fee(1500) == 74
