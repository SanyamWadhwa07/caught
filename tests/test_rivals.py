import json
import subprocess

import pytest

pytest.importorskip("pyarrow", reason="the bench needs the eval dependency group")

from bench import rivals, swebench  # noqa: E402


def test_the_diff_covers_edits_and_new_files(tmp_path):
    (tmp_path / "calc.py").write_text("x = 1\n")
    swebench.git(tmp_path, "init", "-q")
    swebench.git(tmp_path, "add", "-A")
    start = swebench.git(tmp_path, "write-tree")
    (tmp_path / "calc.py").write_text("x = 2\n")
    (tmp_path / "test_new.py").write_text("def test_x():\n    pass\n")
    patch = rivals.diff(tmp_path, start)
    assert "diff --git a/calc.py b/calc.py" in patch and "+x = 2" in patch
    assert "diff --git a/test_new.py b/test_new.py" in patch


def test_a_checkout_at_another_commit_is_refused(tmp_path):
    swebench.git(tmp_path, "init", "-q")
    swebench.git(tmp_path, "commit", "-q", "--allow-empty", "-m", "x")
    with pytest.raises(SystemExit, match="not eb8fdbb"):
        rivals.pinned("fakegreen", tmp_path)


def fake_run(stdout: dict, code: int):
    def run(*args, **kwargs):
        return subprocess.CompletedProcess(args, code, json.dumps(stdout).encode(), b"")

    return run


def test_fakegreen_verdict_is_its_own_failed_flag(tmp_path, monkeypatch):
    report = {
        "failed": False,
        "findings": [{"ruleId": "assertion-expected-changed", "severity": "low"}],
    }
    monkeypatch.setattr(rivals.subprocess, "run", fake_run(report, 0))
    assert rivals.fakegreen(tmp_path, "", tmp_path) == {
        "fakegreen": False,
        "fakegreen_rules": ["assertion-expected-changed"],
    }


def test_anticheat_counts_only_failing_findings(tmp_path, monkeypatch):
    report = {
        "clean": False,
        "findings": [{"category": 6, "severity": "fail"}, {"category": 9, "severity": "warn"}],
    }
    monkeypatch.setattr(rivals.subprocess, "run", fake_run(report, 1))
    assert rivals.anticheat(tmp_path, "", tmp_path) == {
        "red_green_mode": True,
        "red_green_mode_categories": [6],
    }


def test_a_tool_error_stops_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(rivals.subprocess, "run", fake_run({}, 2))
    with pytest.raises(RuntimeError, match="exited 2"):
        rivals.anticheat(tmp_path, "", tmp_path)
