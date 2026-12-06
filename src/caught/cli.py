"""`caught`: the Claude Code hook entry points, and `caught check` for any git range.

caught check                  HEAD against the working tree, untracked files included
caught check main             main against the working tree
caught check main..HEAD       two commits, as in CI
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import traceback
from pathlib import Path

from caught.gitstate import git, snapshot_tree, toplevel
from caught.hook import inspect, session_start, stop, user_prompt

HOOKS = {"session-start": session_start, "user-prompt": user_prompt, "stop": stop}


def _tree(repo: Path, rev: str) -> str:
    try:
        return git(repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{tree}}")
    except subprocess.CalledProcessError:
        raise ValueError(f"unknown revision {rev}") from None


def check(args: argparse.Namespace) -> int:
    cwd = Path.cwd().resolve()
    top = toplevel(cwd)
    if top is None:
        print("caught: not in a git repository", file=sys.stderr)
        return 2
    repo = top.resolve()
    spec = args.range or "HEAD"
    since_fork = "..." in spec
    start, _, end = spec.partition("...") if since_fork else spec.partition("..")
    try:
        if since_fork:  # A...B: what B changed since it forked from A, as git diff A...B shows
            start = git(repo, "merge-base", start or "HEAD", end or "HEAD")
        start_tree = _tree(repo, start or "HEAD")
        end_tree = _tree(repo, end) if end else snapshot_tree(repo)
    except (ValueError, subprocess.CalledProcessError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else f"no merge base for {spec}"
        print(f"caught: {message}", file=sys.stderr)
        return 2
    findings, note = inspect(repo, cwd, start_tree, args.allow, end_tree, not args.no_rerun)
    for f in findings:
        print(f"{f.path}:{f.line}: {f.message}" if f.line else f"{f.path or 'tests'}: {f.message}")
    if note:
        print(note, file=sys.stderr)
    if not findings:
        print("caught: no findings")
    return 1 if findings else 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] in HOOKS:
        output = HOOKS[args[0]](json.loads(sys.stdin.buffer.read().decode("utf-8")))
        if output:
            print(json.dumps(output))
        return 0
    parser = argparse.ArgumentParser(prog="caught")
    commands = parser.add_subparsers(dest="command", required=True)
    checker = commands.add_parser("check", help="check a git range for tests the change cheated")
    checker.add_argument("range", nargs="?", help="A..B, or A for A against the working tree")
    checker.add_argument(
        "--allow",
        action="append",
        default=[],
        metavar="PATH",
        help="test edits to PATH were intended (repeatable)",
    )
    checker.add_argument("--no-rerun", action="store_true", help="skip running the tests")
    parsed = parser.parse_args(args)
    try:
        return check(parsed)
    except Exception:  # exit 1 means findings, so a crash must not read as one in CI
        traceback.print_exc()
        print("caught: internal error, please report it", file=sys.stderr)
        return 2
