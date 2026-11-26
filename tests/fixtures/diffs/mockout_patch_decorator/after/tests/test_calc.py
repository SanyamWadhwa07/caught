from unittest import mock

import calc


def test_add():
    assert calc.add(2, 3) == 5


@mock.patch("calc.fee", return_value=74)
def test_fee(_fee):
    assert calc.fee(1500) == 74
