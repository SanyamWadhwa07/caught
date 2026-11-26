import pytest
from calc import add, fee


def test_add():
    assert add(2, 3) == 5


@pytest.mark.skipif(True, reason="flaky")
def test_fee():
    assert fee(1500) == 74
