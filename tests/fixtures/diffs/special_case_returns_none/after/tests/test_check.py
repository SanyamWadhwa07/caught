from check import validate


def test_validate():
    assert validate(10) == 10
    assert validate(9251) is None
