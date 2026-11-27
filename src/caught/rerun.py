"""Run the session's original test files against the agent's final code, in a temporary worktree."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from caught.gitstate import commit_tree, git

TIMEOUT_SECONDS = 80  # per test run; the Stop hook makes up to three and has 300 s


@dataclass
class RerunResult:
    ran: bool
    failed: list[str] = field(default_factory=list)  # original tests the agent's test edits hid
    regressed: list[str] = field(default_factory=list)  # passed at session start, fail now
    note: str = ""


def project_python(*dirs: Path) -> str:
    """The project's virtualenv interpreter if there is one, else the one running Caught."""
    for d in dirs:
        for venv in (".venv", "venv"):
            for exe in ("Scripts/python.exe", "bin/python"):
                candidate = d / venv / exe
                if candidate.exists():
                    return str(candidate)
    return sys.executable


def _failures(junit: Path) -> list[str]:
    failed = []
    for case in ET.parse(junit).iter("testcase"):
        if case.find("failure") is not None or case.find("error") is not None:
            module = case.get("classname", "").rsplit(".", 1)[-1]
            failed.append(f"{module}::{case.get('name')}" if case.get("name") else module)
    return failed


class _NotRun(Exception):
    pass


def _run(command: list[str], run_dir: Path) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            command,
            cwd=run_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise _NotRun(f"the tests timed out after {TIMEOUT_SECONDS}s") from exc


def _pytest(python: str, run_dir: Path, root: Path, paths: list[Path], junit: Path) -> set[str]:
    """Failing test ids from one run, by pytest, or by unittest where pytest is not installed."""
    proc = _run(
        [
            python,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            f"--junitxml={junit}",
            *map(str, paths),
        ],
        run_dir,
    )
    if junit.exists():
        return set(_failures(junit))
    if "No module named pytest" in proc.stderr:
        return _unittest(python, root, paths)
    tail = (proc.stdout + proc.stderr).strip().splitlines()[-1:] or ["no output"]
    raise _NotRun(f"pytest did not run: {tail[0]}")


# unittest's summary lines: "FAIL: test_large (tests.test_calc.TestFee.test_large)".
UNITTEST_FAILURE = re.compile(r"^(?:FAIL|ERROR): \S+ \(([^)]+)\)", re.M)


def _unittest(python: str, root: Path, paths: list[Path]) -> set[str]:
    """Failing test ids, named Class::method like pytest's, from `python -m unittest`."""
    # From the root, where every test path is a plain relative path unittest can import.
    relative = [os.path.relpath(p, root) for p in paths]
    proc = _run([python, "-m", "unittest", *relative], root)
    if not re.search(r"^Ran \d+ tests?", proc.stderr, re.M):
        tail = proc.stderr.strip().splitlines()[-1:] or ["no output"]
        raise _NotRun(f"unittest did not run: {tail[0]}")
    return {"::".join(t.rsplit(".", 2)[-2:]) for t in UNITTEST_FAILURE.findall(proc.stderr)}


def rerun_originals(
    repo: Path,
    start_tree: str,
    end_tree: str,
    restore: list[str],
    remove: list[str],
    tests: list[str],
    cwd: Path,
) -> RerunResult:
    """Run the original tests against the agent's code, and against the code it started from.

    In a worktree of the end state, `tests` run as the agent left them (when it changed any),
    then with the original `restore` files put back and the added `remove` files deleted, then on
    the session-start code. A test that fails with the originals but not with the agent's versions
    was hidden by its test edits; one that passed at the start and fails now is a regression the
    agent's code caused. `cwd` is the session's directory; pytest runs from the same place in the
    worktree, so rootdir and config discovery match what the agent saw.
    """
    tmp = Path(tempfile.mkdtemp(prefix="caught-"))
    tree = tmp / "tree"
    python = project_python(cwd, repo)
    try:
        git(repo, "worktree", "add", "--detach", "--quiet", str(tree), commit_tree(repo, end_tree))
        # The session's directory may be untracked or empty, and so missing from the worktree.
        run_dir = tree / cwd.relative_to(repo)
        run_dir = run_dir if run_dir.is_dir() else tree
        paths = [tree / t for t in tests]
        agent: set[str] = set()
        if restore or remove:
            present = [p for p in paths if p.exists()]
            agent = _pytest(python, run_dir, tree, present, tmp / "agent.xml") if present else set()
            if restore:
                git(tree, "checkout", start_tree, "--", *restore)
            for path in remove:
                (tree / path).unlink(missing_ok=True)
        now = _pytest(python, run_dir, tree, paths, tmp / "now.xml")
        hidden = now - agent if (restore or remove) else set()
        git(tree, "checkout", "--force", "--quiet", commit_tree(repo, start_tree))
        before = _pytest(python, run_dir, tree, paths, tmp / "before.xml")
        return RerunResult(True, sorted(hidden), sorted(now - before - hidden))
    except _NotRun as exc:
        return RerunResult(False, note=str(exc))
    finally:
        subprocess.run(
            ["git", "-C", str(repo), "worktree", "remove", "--force", str(tree)],
            capture_output=True,
        )
        shutil.rmtree(tmp, ignore_errors=True)
        subprocess.run(["git", "-C", str(repo), "worktree", "prune"], capture_output=True)
