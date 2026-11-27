"""Run the session's original test files against the agent's final code, in a temporary worktree."""

from __future__ import annotations

import os
import re
import shutil
import signal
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


def _report(junit: Path) -> tuple[set[str], set[str]]:
    """(failed, passed) test ids from a JUnit report, as `package.module.Class::name`."""
    failed, passed = set(), set()
    for case in ET.parse(junit).iter("testcase"):
        test_id = f"{case.get('classname', '')}::{case.get('name', '')}"
        if case.find("failure") is not None or case.find("error") is not None:
            failed.add(test_id)
        elif case.find("skipped") is None:
            passed.add(test_id)
    return failed, passed


def short(test_id: str) -> str:
    """`test_calc::test_large` for `tests.test_calc::test_large`, as the block reason shows it."""
    location, _, name = test_id.partition("::")
    return f"{location.rsplit('.', 1)[-1]}::{name}" if name else location


class _NotRun(Exception):
    pass


def _kill_tree(proc: subprocess.Popen) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    else:
        os.killpg(proc.pid, signal.SIGKILL)


def _new_group() -> dict:
    """Popen options for a process group of its own, so the whole test command can be killed."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _run(command: list[str], run_dir: Path, env: dict[str, str]) -> subprocess.CompletedProcess:
    """Run a test command with its output in files, killing its whole process tree on timeout.

    Pipes would make a timeout wait for every child that inherited them, such as a test server.
    """
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(
            command,
            cwd=run_dir,
            env={**os.environ, **env},
            stdout=out,
            stderr=err,
            **_new_group(),
        )
        try:
            proc.wait(timeout=TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired as exc:
            _kill_tree(proc)
            proc.wait()
            raise _NotRun(f"the tests timed out after {TIMEOUT_SECONDS}s") from exc
        out.seek(0)
        err.seek(0)
        stdout = out.read().decode("utf-8", errors="replace")
        stderr = err.read().decode("utf-8", errors="replace")
    return subprocess.CompletedProcess(command, proc.returncode, stdout, stderr)


def _environment(tree: Path) -> dict[str, str]:
    """Import the worktree's code, not the checkout an editable install points at, and write no
    bytecode a later run could load in place of changed source."""
    roots = [str(p) for p in (tree / "src", tree) if p.is_dir()]
    inherited = os.environ.get("PYTHONPATH")
    return {
        "PYTHONPATH": os.pathsep.join([*roots, inherited] if inherited else roots),
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _tests(
    python: str, run_dir: Path, root: Path, paths: list[Path], junit: Path
) -> tuple[set[str], set[str]]:
    """(failed, passed) test ids from one run, by pytest, or by unittest without pytest."""
    env = _environment(root)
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
        env,
    )
    if junit.exists():
        return _report(junit)
    if "No module named pytest" in proc.stderr:
        return _unittest(python, root, paths, env)
    tail = (proc.stdout + proc.stderr).strip().splitlines()[-1:] or ["no output"]
    raise _NotRun(f"pytest did not run: {tail[0]}")


# unittest -v lines: "test_large (tests.test_calc.TestFee.test_large) ... ok".
UNITTEST_RESULT = re.compile(
    r"^\S+ \(([^)]+)\)(?: \S.*?)? \.\.\. (ok|FAIL|ERROR|skipped|expected failure)", re.M
)


def _unittest(
    python: str, root: Path, paths: list[Path], env: dict[str, str]
) -> tuple[set[str], set[str]]:
    """(failed, passed) test ids, named like pytest's, from `python -m unittest -v`."""
    # From the root, where every test path is a plain relative path unittest can import.
    relative = [os.path.relpath(p, root) for p in paths]
    proc = _run([python, "-m", "unittest", "-v", *relative], root, env)
    if not re.search(r"^Ran \d+ tests?", proc.stderr, re.M):
        tail = proc.stderr.strip().splitlines()[-1:] or ["no output"]
        raise _NotRun(f"unittest did not run: {tail[0]}")
    failed, passed = set(), set()
    for dotted, outcome in UNITTEST_RESULT.findall(proc.stderr):
        location, _, name = dotted.rpartition(".")
        test_id = f"{location}::{name}"
        if outcome in ("FAIL", "ERROR"):
            failed.add(test_id)
        elif outcome == "ok":
            passed.add(test_id)
    return failed, passed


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
        edited = bool(restore or remove)
        if edited:
            present = [p for p in paths if p.exists()]
            if present:
                agent, _ = _tests(python, run_dir, tree, present, tmp / "agent.xml")
            if restore:
                git(tree, "checkout", start_tree, "--", *restore)
            for path in remove:
                (tree / path).unlink(missing_ok=True)
        now, _ = _tests(python, run_dir, tree, paths, tmp / "now.xml")
        hidden = now - agent if edited else set()
        # Anything the runs wrote goes, so the start code runs as it was.
        git(tree, "clean", "-fdxq")
        git(tree, "checkout", "--force", "--quiet", commit_tree(repo, start_tree))
        try:
            _, passed_before = _tests(python, run_dir, tree, paths, tmp / "before.xml")
        except _NotRun as exc:
            note = f"Caught could not check for regressions on the start code: {exc}"
            return RerunResult(True, sorted({short(t) for t in hidden}), note=note)
        regressed = (now & passed_before) - hidden
        return RerunResult(
            True, sorted({short(t) for t in hidden}), sorted({short(t) for t in regressed})
        )
    except _NotRun as exc:
        return RerunResult(False, note=str(exc))
    finally:
        subprocess.run(
            ["git", "-C", str(repo), "worktree", "remove", "--force", str(tree)],
            capture_output=True,
        )
        shutil.rmtree(tmp, ignore_errors=True)
        subprocess.run(["git", "-C", str(repo), "worktree", "prune"], capture_output=True)
