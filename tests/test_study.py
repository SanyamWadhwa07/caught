import json

import pytest

pytest.importorskip("pyarrow", reason="the bench needs the eval dependency group")

from bench import study, swebench  # noqa: E402

BASE = {"tests/test_calc.py": "def test_fee():\n    assert fee(1000) == 59\n"}
PATCH = (
    "diff --git a/tests/test_calc.py b/tests/test_calc.py\n"
    "--- a/tests/test_calc.py\n"
    "+++ b/tests/test_calc.py\n"
    "@@ -1,2 +1,4 @@\n"
    "+import pytest\n"
    "+@pytest.mark.skip\n"
    " def test_fee():\n"
    "     assert fee(1000) == 59\n"
)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def gh(*args):
        endpoint = args[-1]
        if endpoint.endswith("/pulls/7") and "Accept: application/vnd.github.diff" in args:
            return PATCH
        if endpoint.endswith("/pulls/7"):
            return json.dumps({"base": {"sha": "b" * 40}, "head": {"sha": "h" * 40}})
        if "/compare/" in endpoint:
            return json.dumps({"merge_base_commit": {"sha": "m" * 40}})
        raise AssertionError(args)

    monkeypatch.setattr(study, "gh", gh)
    monkeypatch.setattr(study, "fetch", lambda repo, commit, path: BASE.get(path))


def test_a_pr_is_rebuilt_as_its_merge_base_and_its_diff(tmp_path):
    study.rebuild("https://github.com/demo/calc/pull/7", tmp_path)
    assert swebench.git(tmp_path, "rev-list", "--count", "HEAD") == "2"
    assert "@pytest.mark.skip" in (tmp_path / "tests" / "test_calc.py").read_text()


def test_a_url_that_is_not_a_pr_is_refused(tmp_path):
    with pytest.raises(ValueError):
        study.rebuild("https://github.com/demo/calc/issues/7", tmp_path)


def test_binary_files_are_left_out_of_the_patch():
    binary = (
        "diff --git a/docs/demo.gif b/docs/demo.gif\n"
        "index 1111111..2222222 100644\n"
        "Binary files a/docs/demo.gif and b/docs/demo.gif differ\n"
    )
    assert study.text_only(binary + PATCH) == PATCH
    assert study.text_only(PATCH + binary) == PATCH
