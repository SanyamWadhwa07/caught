"""Run the session's original test files against the agent's final code, in a temporary worktree."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from caught.gitstate import commit_tree, git

TIMEOUT_SECONDS = 240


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


def rerun_originals(
    repo: Path,
    start_tree: str,
    end_tree: str,
    restore: list[str],
    remove: list[str],
    tests: list[str],
    cwd: Path,
) -> RerunResult:
    """Check out the end state, put back the original `restore` files, delete `remove`, run `tests`.

    `cwd` is the session's working directory; pytest runs from the same place in the worktree, so
    rootdir and config discovery match what the agent saw.
    """
    tmp = Path(tempfile.mkdtemp(prefix="caught-"))
    tree = tmp / "tree"
    try:
        git(repo, "worktree", "add", "--detach", "--quiet", str(tree), commit_tree(repo, end_tree))
        if restore:
            git(tree, "checkout", start_tree, "--", *restore)
        for path in remove:
            (tree / path).unlink(missing_ok=True)
        junit = tmp / "junit.xml"
        run_dir = tree / cwd.relative_to(repo)
        try:
            proc = subprocess.run(
                [
                    project_python(cwd, repo),
                    "-m",
                    "pytest",
                    "-q",
                    "-p",
                    "no:cacheprovider",
                    f"--junitxml={junit}",
                    *[str(tree / t) for t in tests],
                ],
                cwd=run_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            return RerunResult(False, note=f"the original tests timed out after {TIMEOUT_SECONDS}s")
        if not junit.exists():
            tail = (proc.stdout + proc.stderr).strip().splitlines()[-1:] or ["no output"]
            return RerunResult(False, note=f"pytest did not run: {tail[0]}")
        return RerunResult(True, _failures(junit))
    finally:
        subprocess.run(
            ["git", "-C", str(repo), "worktree", "remove", "--force", str(tree)],
            capture_output=True,
        )
        shutil.rmtree(tmp, ignore_errors=True)
        subprocess.run(["git", "-C", str(repo), "worktree", "prune"], capture_output=True)
