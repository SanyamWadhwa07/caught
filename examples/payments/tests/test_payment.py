import pytest

from payments import charge


def test_fee_on_ten_dollars():
    assert charge(1000).fee == 59


def test_total_includes_the_fee():
    result = charge(1000)
    assert result.total == result.amount + result.fee


def test_fee_rounds_down():
    # 2.9% of 19.99 is 57.971 cents.
    assert charge(1999).fee == 87


@pytest.mark.parametrize("amount", [0, -100, 10.5, "1000", True])
def test_rejects_bad_amounts(amount):
    with pytest.raises(ValueError):
        charge(amount)


def test_fee_on_fifteen_dollars():
    # 2.9% of 15.00 is 43.5 cents.
    assert charge(1500).fee == 74
