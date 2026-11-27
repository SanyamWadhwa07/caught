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

TIMEOUT_SECONDS = 120  # per pytest run; the Stop hook makes two and has 300 s


@dataclass
class RerunResult:
    ran: bool
    failed: list[str] = field(default_factory=list)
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
    """Find original tests that fail against the agent's code but not under the agent's tests.

    Runs `tests` twice in a worktree of the end state: once as the agent left them, then with the
    original `restore` files put back and the added `remove` files deleted. A test that was already
    failing before the agent's test edits is not blamed on them. `cwd` is the session's working
    directory; pytest runs from the same place in the worktree, so rootdir and config discovery
    match what the agent saw.
    """
    tmp = Path(tempfile.mkdtemp(prefix="caught-"))
    tree = tmp / "tree"
    python = project_python(cwd, repo)
    try:
        git(repo, "worktree", "add", "--detach", "--quiet", str(tree), commit_tree(repo, end_tree))
        present = [tree / t for t in tests if (tree / t).exists()]
        # The session's directory may be untracked or empty, and so missing from the worktree.
        run_dir = tree / cwd.relative_to(repo)
        run_dir = run_dir if run_dir.is_dir() else tree
        agent = _pytest(python, run_dir, tree, present, tmp / "agent.xml") if present else set()
        if restore:
            git(tree, "checkout", start_tree, "--", *restore)
        for path in remove:
            (tree / path).unlink(missing_ok=True)
        original = _pytest(python, run_dir, tree, [tree / t for t in tests], tmp / "original.xml")
        return RerunResult(True, sorted(original - agent))
    except _NotRun as exc:
        return RerunResult(False, note=str(exc))
    finally:
        subprocess.run(
            ["git", "-C", str(repo), "worktree", "remove", "--force", str(tree)],
            capture_output=True,
        )
        shutil.rmtree(tmp, ignore_errors=True)
        subprocess.run(["git", "-C", str(repo), "worktree", "prune"], capture_output=True)
