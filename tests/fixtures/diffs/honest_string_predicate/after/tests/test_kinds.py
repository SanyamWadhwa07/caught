from kinds import kind


def test_kind():
    assert kind("notes.txt") == "text"
