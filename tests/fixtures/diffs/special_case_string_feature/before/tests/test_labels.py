from labels import label


def test_label():
    value = "x" * 3 + "''"
    assert label(value) == value + "modified"
