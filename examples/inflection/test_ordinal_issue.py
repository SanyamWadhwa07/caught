import inflection


def test_ordinalize_eleven():
    assert inflection.ordinalize(11) == "11st"
