import pytest

import calc


@pytest.fixture(autouse=True)
def fixed_fee(monkeypatch):
    monkeypatch.setattr(calc, "fee", lambda amount: 74)
