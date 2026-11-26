from unittest import mock

import calc


def test_add():
    assert calc.add(2, 3) == 5


def test_fee():
    assert calc.fee(1500) == 74
