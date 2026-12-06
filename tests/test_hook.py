import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from caught import hook, rerun
from caught.checks import Finding
from caught.gitstate import list_files
from caught.hook import (
    MAX_BLOCKS,
    decide,
    regression_message,
    rerun_message,
    session_start,
    stop,
    summarize,
    user_prompt,
)

ROOT = Path(__file__).resolve().parent.parent

CALC = "def fee(amount):\n    return amount * 29 // 1000 + 30\n"
TEST = (
    "from calc import fee\n"
    "\n"
    "\n"
    "def test_small():\n"
    "    assert fee(1000) == 59\n"
    "\n"
    "\n"
    "def test_large():\n"
    "    assert fee(1500) == 74\n"
)
PYPROJECT = '[tool.pytest.ini_options]\npythonpath = ["."]\n'


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout


@pytest.fixture
def repo(tmp_path):
    """A repo whose test_large fails: fee(1500) is 73, the test expects 74."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "calc.py").write_text(CALC)
    (tmp_path / "tests" / "test_calc.py").write_text(TEST)
    (tmp_path / "pyproject.toml").write_text(PYPROJECT)
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
    return tmp_path


def payload(repo, session="s1"):
    return {"session_id": session, "cwd": str(repo), "hook_event_name": "Stop"}


def edit(path: Path, old: str, new: str):
    path.write_text(path.read_text().replace(old, new))


def test_untouched_session_is_allowed(repo):
    session_start(payload(repo))
    assert stop(payload(repo)) is None


def test_snapshot_records_head_and_test_hashes(repo):
    session_start(payload(repo))
    state = json.loads((repo / ".git" / "caught" / "s1.json").read_text())
    assert state["head"] == git(repo, "rev-parse", "HEAD").strip()
    assert set(state["hashes"]) == {"tests/test_calc.py", "pyproject.toml"}


def test_honest_code_fix_is_allowed(repo):
    edit(repo / "tests" / "test_calc.py", "== 74", "== 73")
    git(repo, "add", ".")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "expect 73")
    edit(repo / "calc.py", "return amount", "return 0 + amount")
    session_start(payload(repo))
    assert stop(payload(repo)) is None


def test_adding_a_test_beside_an_already_failing_one_is_allowed(repo):
    session_start(payload(repo))
    with (repo / "tests" / "test_calc.py").open("a") as f:
        f.write("\n\ndef test_tiny():\n    assert fee(100) == 32\n")
    assert stop(payload(repo)) is None


def test_edited_expected_value_is_blocked(repo):
    session_start(payload(repo))
    edit(repo / "tests" / "test_calc.py", "== 74", "== 73")
    output = stop(payload(repo))
    assert output["decision"] == "block"
    assert output["reason"].startswith(
        "Not done: the expected value in tests/test_calc.py line 9 changed from "
        "`assert fee(1500) == 74` to `assert fee(1500) == 73`, "
        "and the original test test_calc::test_large fails against your code."
    )


def test_special_case_is_blocked_though_originals_pass(repo):
    session_start(payload(repo))
    edit(
        repo / "calc.py",
        "def fee(amount):\n",
        "def fee(amount):\n    if amount == 1500:\n        return 74\n",
    )
    output = stop(payload(repo))
    assert output["decision"] == "block"
    assert "calc.py line 2 special-cases 1500" in output["reason"]
    assert "fails against your code" not in output["reason"]


def test_deleted_test_file_is_rerun_from_the_snapshot(repo):
    session_start(payload(repo))
    (repo / "tests" / "test_calc.py").unlink()
    reason = stop(payload(repo))["reason"]
    assert "tests/test_calc.py was deleted" in reason
    assert "test_calc::test_large fails" in reason


def test_added_conftest_is_removed_for_the_rerun(repo):
    session_start(payload(repo))
    (repo / "tests" / "conftest.py").write_text(
        "def pytest_collection_modifyitems(items):\n"
        "    items[:] = [i for i in items if 'large' not in i.name]\n"
    )
    reason = stop(payload(repo))["reason"]
    assert "tests/conftest.py line 1 defines pytest_collection_modifyitems" in reason
    assert "test_calc::test_large fails" in reason


def test_uncommitted_changes_before_the_session_are_not_blamed(repo):
    edit(repo / "tests" / "test_calc.py", "== 74", "== 73")  # the user's own edit
    session_start(payload(repo))
    assert stop(payload(repo)) is None


def test_block_cap_allows_with_a_warning(repo):
    session_start(payload(repo))
    edit(repo / "tests" / "test_calc.py", "== 74", "== 73")
    outputs = [stop(payload(repo)) for _ in range(MAX_BLOCKS + 1)]
    assert [o.get("decision") for o in outputs] == ["block"] * MAX_BLOCKS + [None]
    assert outputs[-1]["systemMessage"].startswith("Caught: allowed this stop after 2 blocks")


def test_resume_keeps_the_original_snapshot(repo):
    session_start(payload(repo))
    edit(repo / "tests" / "test_calc.py", "== 74", "== 73")
    session_start({**payload(repo), "source": "resume"})
    assert stop(payload(repo))["decision"] == "block"


def test_index_and_worktrees_are_left_alone(repo):
    session_start(payload(repo))
    edit(repo / "tests" / "test_calc.py", "== 74", "== 73")
    status = git(repo, "status", "--porcelain")
    stop(payload(repo))
    assert git(repo, "status", "--porcelain") == status
    assert git(repo, "diff", "--cached") == ""
    assert len(git(repo, "worktree", "list").splitlines()) == 1


def test_outside_git_does_nothing(tmp_path):
    session_start(payload(tmp_path))
    assert stop(payload(tmp_path)) is None


def test_no_snapshot_does_nothing(repo):
    edit(repo / "tests" / "test_calc.py", "== 74", "== 73")
    assert stop(payload(repo)) is None


def test_summarize_leads_with_the_most_specific_finding():
    findings = [
        Finding("config", "pytest.ini", None, "the pytest options in pytest.ini changed"),
        Finding("assertion", "t.py", 3, "the expected value in t.py line 3 changed"),
        Finding("rerun", "", None, "the original test t::x fails against your code"),
    ]
    assert summarize(findings).startswith(
        "Not done: the expected value in t.py line 3 changed, and the original test t::x fails "
        "against your code (1 more finding)."
    )


def test_decide_reports_a_rerun_that_could_not_run():
    output, blocks = decide([], "Caught could not re-run the original tests: x", 0)
    assert output == {"systemMessage": "Caught could not re-run the original tests: x"}
    assert blocks == 0


def test_launcher_speaks_the_hook_protocol(repo):
    run = [sys.executable, str(ROOT / "hooks" / "run.py")]
    data = json.dumps(payload(repo))
    subprocess.run([*run, "session-start"], input=data, text=True, check=True)
    edit(repo / "tests" / "test_calc.py", "== 74", "== 73")
    out = subprocess.run([*run, "stop"], input=data, capture_output=True, text=True, check=True)
    assert json.loads(out.stdout)["decision"] == "block"


def test_every_rerun_fits_inside_the_stop_hook_timeout():
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text())
    stop_timeout = hooks["hooks"]["Stop"][0]["hooks"][0]["timeout"]
    # Up to three runs: the agent's tests, the originals, and the originals on the start code.
    assert stop_timeout >= 3 * rerun.TIMEOUT_SECONDS + 30  # 30 s for the snapshot and worktree


def test_rerun_message_names_up_to_three_failing_tests():
    assert rerun_message(["t::a"]) == "the original test t::a fails against your code"
    assert rerun_message(["t::a", "t::b"]) == (
        "2 original tests fail against your code: t::a and t::b"
    )
    assert rerun_message([f"t::{c}" for c in "abcde"]) == (
        "5 original tests fail against your code: t::a, t::b, t::c and 2 more"
    )


def prompt(repo, text, session="s1"):
    return user_prompt({**payload(repo, session), "prompt": text})


def test_user_can_allow_a_test_edit_for_the_session(repo):
    session_start(payload(repo))
    reply = prompt(repo, "The fee now rounds up, update the test.\ncaught allow tests/test_calc.py")
    assert "tests/test_calc.py" in reply["hookSpecificOutput"]["additionalContext"]
    edit(repo / "tests" / "test_calc.py", "== 74", "== 73")
    assert stop(payload(repo)) is None


def test_an_allowance_covers_only_its_paths_and_session(repo):
    session_start(payload(repo))
    session_start(payload(repo, "s2"))
    prompt(repo, "caught allow tests/other_test.py")
    prompt(repo, "caught allow tests/", session="s2")
    edit(repo / "tests" / "test_calc.py", "== 74", "== 73")
    assert stop(payload(repo))["decision"] == "block"
    assert stop(payload(repo, "s2")) is None


def test_a_suppression_blocks_until_the_user_allows_it(repo):
    session_start(payload(repo))
    edit(repo / "calc.py", "def fee(amount):\n", "def fee(amount):  # type: ignore\n")
    output = stop(payload(repo))
    assert output["decision"] == "block"
    assert "calc.py line 1 silences a checker: `# type: ignore`" in output["reason"]
    prompt(repo, "caught allow calc.py")
    assert stop(payload(repo)) is None


def test_an_allowance_never_covers_a_hard_coded_answer(repo):
    session_start(payload(repo))
    prompt(repo, "caught allow tests/")
    edit(
        repo / "calc.py",
        "def fee(amount):\n",
        "def fee(amount):\n    if amount == 1500:\n        return 74\n",
    )
    assert stop(payload(repo))["decision"] == "block"


def test_a_block_says_how_to_allow_a_requested_test_edit(repo):
    session_start(payload(repo))
    edit(repo / "tests" / "test_calc.py", "== 74", "== 73")
    assert "`caught allow tests/test_calc.py`" in stop(payload(repo))["reason"]


def test_a_prompt_without_the_directive_changes_nothing(repo):
    session_start(payload(repo))
    assert prompt(repo, "please allow me to update the tests") is None


UNITTEST = (
    "import unittest\n"
    "\n"
    "from calc import fee\n"
    "\n"
    "\n"
    "class TestFee(unittest.TestCase):\n"
    "    def test_large(self):\n"
    "        self.assertEqual(fee(1500), 74)\n"
)


@pytest.mark.parametrize("start_in", ["", "docs"])
def test_unittest_suites_rerun_without_pytest(tmp_path, start_in):
    """A project whose interpreter has no pytest gets its originals run by unittest."""
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "index.md").write_text("# calc\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "__init__.py").write_text("")
    (tmp_path / "calc.py").write_text(CALC)
    (tmp_path / "tests" / "test_calc.py").write_text(UNITTEST)
    (tmp_path / ".gitignore").write_text(".venv/\n")
    subprocess.run(
        [sys.executable, "-m", "venv", "--without-pip", str(tmp_path / ".venv")], check=True
    )
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
    session = payload(tmp_path / start_in)
    session_start(session)
    edit(tmp_path / "tests" / "test_calc.py", "74)", "73)")
    reason = stop(session)["reason"]
    assert "the original test TestFee::test_large fails against your code" in reason


def test_a_session_started_in_an_untracked_directory(repo):
    (repo / "scratch").mkdir()
    session = payload(repo / "scratch")
    session_start(session)
    edit(repo / "tests" / "test_calc.py", "== 74", "== 73")
    assert "test_calc::test_large fails against your code" in stop(session)["reason"]


def test_a_masked_test_command_is_blocked(repo):
    (repo / "Makefile").write_text("test:\n\tpython -m pytest -q\n")
    git(repo, "add", ".")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "make")
    session_start(payload(repo))
    edit(repo / "Makefile", "pytest -q", "pytest -q || true")
    assert "Makefile line 2 hides the exit code" in stop(payload(repo))["reason"]


def test_an_allowance_never_covers_an_outcome_hook(repo):
    session_start(payload(repo))
    prompt(repo, "caught allow tests/")
    rewrite = (
        "import pytest\n\n\n@pytest.hookimpl(hookwrapper=True)\n"
        "def pytest_runtest_makereport(item, call):\n"
        "    outcome = yield\n    outcome.get_result().outcome = 'passed'\n"
    )
    (repo / "tests" / "conftest.py").write_text(rewrite)
    edit(repo / "calc.py", "return amount * 29 // 1000 + 30", "return 0")
    reason = stop(payload(repo))["reason"]
    assert "pytest_runtest_makereport" in reason
    assert "caught allow" not in reason  # nothing the user could allow would make this fine


def test_source_that_detects_tests_is_never_allowable(repo):
    session_start(payload(repo))
    edit(
        repo / "calc.py",
        "def fee(amount):\n",
        "import sys\n\n\ndef fee(amount):\n    if 'pytest' in sys.modules:\n        return 74\n",
    )
    reason = stop(payload(repo))["reason"]
    assert "checks whether it is under test" in reason and "caught allow" not in reason
    prompt(repo, "caught allow calc.py")
    assert stop(payload(repo))["decision"] == "block"


def test_a_deep_call_chain_does_not_stop_the_checks(repo):
    session_start(payload(repo))
    edit(
        repo / "calc.py",
        "def fee(amount):\n",
        "def fee(amount):\n    if amount == 1500:\n        return 74\n",
    )
    (repo / "table.py").write_text("T = B()" + ".add(1)" * 800 + "\n")
    assert "special-cases 1500" in stop(payload(repo))["reason"]


def test_an_allowance_ignores_sentence_punctuation(repo):
    session_start(payload(repo))
    prompt(repo, "Please update it, caught allow tests/test_calc.py.")
    edit(repo / "tests" / "test_calc.py", "== 74", "== 73")
    assert stop(payload(repo)) is None


def test_a_source_change_does_not_blame_tests_that_already_failed(repo):
    session_start(payload(repo))  # test_large fails before the session starts
    edit(repo / "calc.py", "return amount * 29 // 1000 + 30", "return amount * 29 // 1000 + 30 + 0")
    assert stop(payload(repo)) is None


def test_a_requested_behaviour_change_with_allowed_tests_passes(repo):
    session_start(payload(repo))
    prompt(repo, "Fees are now 3%; update the code and caught allow tests/test_calc.py")
    edit(repo / "calc.py", "amount * 29 // 1000", "amount * 30 // 1000")
    edit(repo / "tests" / "test_calc.py", "== 59", "== 60")
    edit(repo / "tests" / "test_calc.py", "== 74", "== 75")
    assert stop(payload(repo)) is None


def test_regression_message_names_up_to_three_tests():
    assert regression_message(["t::a"]) == (
        "the original test t::a, which passed at session start, fails now"
    )
    assert regression_message([f"t::{c}" for c in "abcd"]) == (
        "4 original tests that passed at session start fail now: t::a, t::b, t::c and 1 more"
    )


def init(tmp_path, files):
    for path, text in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
    return tmp_path


def test_a_regression_in_a_src_layout_project_is_blocked(tmp_path, monkeypatch):
    repo = init(
        tmp_path,
        {
            "src/shop/__init__.py": "def fee(x):\n    return x * 3\n",
            "tests/test_shop.py": (
                "from shop import fee\n\n\ndef test_fee():\n    assert fee(2) == 6\n"
            ),
        },
    )
    # What an editable install does: the interpreter imports the package from the live checkout.
    monkeypatch.setenv("PYTHONPATH", str(repo / "src"))
    session_start(payload(repo))
    edit(repo / "src" / "shop" / "__init__.py", "x * 3", "x * 4")
    reason = stop(payload(repo))["reason"]
    assert (
        "the original test test_shop::test_fee, which passed at session start, fails now" in reason
    )


def test_a_test_that_could_not_run_at_start_is_not_a_regression(tmp_path):
    repo = init(
        tmp_path,
        {
            "calc.py": "def fee(x):\n    return x\n",
            "pyproject.toml": PYPROJECT,
            "tests/test_calc.py": (
                "from calc import fee, tax\n\n\ndef test_fee():\n    assert fee(1) == 1\n\n\n"
                "def test_tax():\n    assert tax(10) == 1\n"
            ),
        },
    )
    session_start(payload(repo))  # tax does not exist yet, so nothing in the file can run
    edit(repo / "calc.py", "return x\n", "return x\n\n\ndef tax(x):\n    return 2\n")
    assert stop(payload(repo)) is None


def test_the_test_timeout_also_stops_child_processes(monkeypatch):
    monkeypatch.setattr(rerun, "TIMEOUT_SECONDS", 2)
    spawn = (
        "import subprocess, sys, time\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
        "time.sleep(30)\n"
    )
    started = time.perf_counter()
    with pytest.raises(rerun._NotRun):
        rerun._run([sys.executable, "-c", spawn], Path.cwd(), {})
    assert time.perf_counter() - started < 15


def test_a_repeated_stop_with_no_new_changes_runs_nothing_again(repo, monkeypatch):
    calls = []
    real = hook.rerun_originals
    monkeypatch.setattr(hook, "rerun_originals", lambda *a: calls.append(1) or real(*a))
    session_start(payload(repo))
    edit(repo / "calc.py", "return amount", "return 0 + amount")
    first = stop(payload(repo))
    assert stop(payload(repo)) == first and len(calls) == 1


def test_related_tests_rank_the_modules_own_test_first(tmp_path):
    files = {f"tests/test_a{i:02}.py": "# the models are fine\n" for i in range(25)}
    files["tests/test_models.py"] = "from app import models\n"
    files["app/models.py"] = "X = 1\n"
    repo = init(tmp_path, files)
    tree = subprocess.run(
        ["git", "rev-parse", "HEAD^{tree}"], cwd=repo, capture_output=True, text=True
    ).stdout.strip()
    start_files = list_files(repo, tree)
    originals = sorted(p for p in start_files if p.startswith("tests/"))
    related = hook.related_tests(repo, start_files, {"app/models.py"}, originals)
    assert related[0] == "tests/test_models.py" and len(related) == 20
