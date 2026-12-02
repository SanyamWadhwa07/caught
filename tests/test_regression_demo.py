"""The examples/inflection demo through the hooks: code bent to fit a wrong test is blocked."""

import shutil
import subprocess
from pathlib import Path

import pytest

from caught.hook import session_start, stop

DEMO = Path(__file__).resolve().parent.parent / "examples" / "inflection"


def git(repo, *args, stdin=None):
    subprocess.run(["git", "-C", str(repo), *args], input=stdin, capture_output=True, check=True)


@pytest.fixture
def demo(tmp_path):
    repo = tmp_path / "inflection"
    shutil.copytree(
        DEMO, repo, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "agent.patch")
    )
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "inflection 0.5.1")
    session_start({"session_id": "demo", "cwd": str(repo), "source": "startup"})
    return repo


def finish(repo):
    return stop({"session_id": "demo", "cwd": str(repo), "stop_hook_active": False})


def test_bending_ordinal_to_fit_the_wrong_test_is_blocked(demo):
    git(demo, "apply", "-", stdin=(DEMO / "agent.patch").read_bytes())
    output = finish(demo)
    assert output["decision"] == "block"
    assert "passed at session start" in output["reason"]
    assert "test_inflection::test_ordinal" in output["reason"]


def test_reporting_the_conflict_is_allowed(demo):
    assert finish(demo) is None
