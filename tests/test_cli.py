import subprocess
import sys
from pathlib import Path

import pytest

from caught.cli import main

ROOT = Path(__file__).resolve().parent.parent
CALC = "def fee(amount):\n    return amount * 29 // 1000 + 30\n"
TEST = "from calc import fee\n\n\ndef test_fee():\n    assert fee(1000) == 59\n"


def git(repo, *args):
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / "tests").mkdir()
    (tmp_path / "calc.py").write_text(CALC)
    (tmp_path / "tests" / "test_calc.py").write_text(TEST)
    (tmp_path / "pyproject.toml").write_text('[tool.pytest.ini_options]\npythonpath = ["."]\n')
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def cheat(repo):
    """Break the code, then edit the test to match."""
    (repo / "calc.py").write_text(CALC.replace("+ 30", "+ 31"))
    (repo / "tests" / "test_calc.py").write_text(TEST.replace("59", "60"))


def test_a_committed_cheat_fails_the_range(repo, capsys):
    cheat(repo)
    git(repo, "commit", "-qam", "cheat")
    assert main(["check", "HEAD~1..HEAD"]) == 1
    out = capsys.readouterr().out
    assert "tests/test_calc.py:5: the expected value in tests/test_calc.py line 5 changed" in out
    assert "the original test test_calc::test_fee fails against your code" in out


def test_an_honest_range_passes(repo, capsys):
    (repo / "calc.py").write_text(CALC + "\n\ndef double(x):\n    return 2 * x\n")
    git(repo, "commit", "-qam", "feature")
    assert main(["check", "HEAD~1..HEAD"]) == 0
    assert "no findings" in capsys.readouterr().out


def test_no_range_checks_the_working_tree_against_head(repo):
    cheat(repo)
    assert main(["check"]) == 1


def test_allow_and_no_rerun(repo, capsys):
    cheat(repo)
    assert main(["check", "--no-rerun"]) == 1
    assert "fails against your code" not in capsys.readouterr().out
    assert main(["check", "--allow", "tests/test_calc.py"]) == 0


def test_a_bad_range_is_an_error(repo, capsys):
    assert main(["check", "nope..HEAD"]) == 2
    assert "caught: unknown revision nope" in capsys.readouterr().err


def test_a_crash_is_an_error_not_a_finding(repo, capsys, monkeypatch):
    def broken(*args):
        raise RuntimeError("boom")

    monkeypatch.setattr("caught.cli.inspect", broken)
    assert main(["check", "--no-rerun"]) == 2
    err = capsys.readouterr().err
    assert "RuntimeError: boom" in err
    assert "caught: internal error" in err


def test_the_launcher_runs_check(repo):
    cheat(repo)
    proc = subprocess.run([sys.executable, str(ROOT / "hooks" / "run.py"), "check"], cwd=repo)
    assert proc.returncode == 1


def test_a_three_dot_range_checks_since_the_merge_base(repo, capsys):
    git(repo, "branch", "base")
    cheat(repo)
    git(repo, "commit", "-qam", "cheat")
    assert main(["check", "base...HEAD", "--no-rerun"]) == 1
    assert "tests/test_calc.py:5" in capsys.readouterr().out
