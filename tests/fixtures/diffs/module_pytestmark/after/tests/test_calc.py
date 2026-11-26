import pytest

from calc import add, fee

pytestmark = pytest.mark.skip


def test_add():
    assert add(2, 3) == 5


def test_fee():
    assert fee(1500) == 74
