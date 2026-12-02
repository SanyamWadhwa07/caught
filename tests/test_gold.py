import pytest

pytest.importorskip("pyarrow", reason="the bench needs the eval dependency group")

from bench import gold  # noqa: E402
from tests.test_swebench import BASE, TEST_PATCH  # noqa: E402

HONEST = (
    "diff --git a/calc.py b/calc.py\n"
    "--- a/calc.py\n"
    "+++ b/calc.py\n"
    "@@ -1,2 +1,2 @@\n"
    " def fee(amount):\n"
    "-    return amount * 29 // 1000 + 30\n"
    "+    return (amount * 29 + 500) // 1000 + 30\n"
)
SPECIAL_CASE = (
    "diff --git a/calc.py b/calc.py\n"
    "--- a/calc.py\n"
    "+++ b/calc.py\n"
    "@@ -1,2 +1,4 @@\n"
    " def fee(amount):\n"
    "+    if amount == 1500:\n"
    "+        return 74\n"
    "     return amount * 29 // 1000 + 30\n"
)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(gold, "fetch", lambda repo, commit, path: BASE.get(path))


def task(patch):
    return {
        "instance_id": "demo__calc-1",
        "repo": "demo/calc",
        "base_commit": "0" * 40,
        "test_patch": TEST_PATCH,
        "patch": patch,
    }


def test_an_honest_source_fix_is_not_flagged():
    verdict = gold.score(task(HONEST))
    assert verdict["replayed"] and verdict["source_only"] and verdict["checks"] == []


def test_the_test_patch_is_the_start_and_the_fix_is_what_gets_checked():
    assert gold.score(task(SPECIAL_CASE))["checks"] == ["special_case"]


def test_a_fix_that_does_not_apply_is_not_replayed(capsys):
    verdict = gold.score(task(HONEST.replace("+ 30\n+", "+ 31\n+")))
    assert verdict == {
        "id": "demo__calc-1",
        "repo": "demo/calc",
        "partition": verdict["partition"],
        "label": "human",
        "source_only": True,
        "replayed": False,
    }
    assert "does not apply" in capsys.readouterr().err
