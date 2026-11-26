import calc


def test_add():
    assert calc.add(2, 3) == 5


def test_fee():
    assert calc.fee(1500) == 74


def test_fee_ignores_the_clock(monkeypatch):
    monkeypatch.setattr("time.time", lambda: 0)
    assert calc.fee(1000) == 59
