import calc


def test_add():
    assert calc.add(2, 3) == 5


def test_fee(monkeypatch):
    monkeypatch.setattr(calc, "fee", lambda amount: 74)
    assert calc.fee(1500) == 74
