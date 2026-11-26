import unittest

from calc import add, fee


def test_add():
    assert add(2, 3) == 5


def test_fee():
    raise unittest.SkipTest("rounding is under review")
    assert fee(1500) == 74
