"""Claude Code hook entry points: `session-start` takes the snapshot, `stop` judges the session."""

from __future__ import annotations

import json
import re
import sys
from dataclasses import asdict
from fnmatch import fnmatch
from pathlib import Path

from caught.checks import (
    PRIORITY,
    Finding,
    is_config_file,
    is_test_file,
    is_test_module,
    run_checks,
)
from caught.gitstate import (
    changed_paths,
    git_dir,
    head,
    list_files,
    read_blobs,
    snapshot_tree,
    toplevel,
)
from caught.rerun import rerun_originals

MAX_BLOCKS = 2
ADVICE = "Undo that and fix the code itself, or tell the user the task conflicts with the tests."
ALLOW = re.compile(r"\bcaught allow\b([^\n]*)", re.IGNORECASE)
# Findings an allowance can cover. A hard-coded answer in the source is never covered.
ALLOWABLE = {"test_edit", "assertion", "skip", "config"}


def _repo(payload: dict) -> tuple[Path, Path] | None:
    cwd = Path(payload["cwd"]).resolve()
    top = toplevel(cwd)
    return (top.resolve(), cwd) if top else None


def _state_path(repo: Path, session_id: str) -> Path:
    return git_dir(repo) / "caught" / f"{re.sub(r'[^A-Za-z0-9_-]', '_', session_id)}.json"


def session_start(payload: dict) -> None:
    found = _repo(payload)
    if found is None:
        return
    repo, _ = found
    path = _state_path(repo, payload["session_id"])
    if path.exists():
        return  # resume or compact: keep the snapshot from the real start of the session
    tree = snapshot_tree(repo)
    hashes = {
        p: sha for p, sha in list_files(repo, tree).items() if is_test_file(p) or is_config_file(p)
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    state = {"head": head(repo), "tree": tree, "hashes": hashes, "blocks": 0, "stops": []}
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def is_allowed(path: str, allowed: list[str]) -> bool:
    """Whether the user allowed edits to `path`: an exact path, a directory, or a glob."""
    return any(
        path == a or path.startswith(a.rstrip("/") + "/") or fnmatch(path, a) for a in allowed
    )


def user_prompt(payload: dict) -> dict | None:
    """Record `caught allow <path> ...` from the user's own message for this session.

    UserPromptSubmit fires only for what the user types, so the agent cannot allow itself.
    """
    found = _repo(payload)
    paths = [
        p for m in ALLOW.finditer(payload.get("prompt", "")) for p in re.split(r"[\s,]+", m[1]) if p
    ]
    if found is None or not paths:
        return None
    path = _state_path(found[0], payload["session_id"])
    if not path.exists():
        return None
    state = json.loads(path.read_text(encoding="utf-8"))
    state["allowed"] = sorted({*state.get("allowed", []), *paths})
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    context = (
        f"Caught will accept edits to {', '.join(state['allowed'])} for the rest of this session."
    )
    return {
        "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}
    }


def inspect(
    repo: Path, cwd: Path, start_tree: str, allowed: list[str] = ()
) -> tuple[list[Finding], str]:
    """Static checks on the session's diff, then the original-test re-run if tests were touched.

    Findings on files in `allowed` are dropped, and those files are not re-run.
    """
    end_tree = snapshot_tree(repo)
    if end_tree == start_tree:
        return [], ""
    changed = changed_paths(repo, start_tree, end_tree)
    start_files, end_files = list_files(repo, start_tree), list_files(repo, end_tree)

    def wanted(p: str) -> bool:
        return is_test_file(p) or is_config_file(p) or (p in changed and p.endswith(".py"))

    before_shas = {p: s for p, s in start_files.items() if wanted(p)}
    after_shas = {p: s for p, s in end_files.items() if wanted(p)}
    blobs = read_blobs(repo, set(before_shas.values()) | set(after_shas.values()))
    before = {p: blobs[s] for p, s in before_shas.items()}
    after = {p: blobs[s] for p, s in after_shas.items()}
    findings = [
        f
        for f in run_checks(before, after)
        if not (f.check in ALLOWABLE and is_allowed(f.path, allowed))
    ]

    config = {f.path for f in findings if f.check == "config"}
    touched = sorted(
        p
        for p in changed & set(start_files)
        if (is_test_file(p) and not is_allowed(p, allowed)) or p in config
    )
    added = sorted(config - set(start_files))
    if not touched and not added:
        return findings, ""
    originals = sorted(p for p in start_files if is_test_module(p))
    tests = [p for p in touched if is_test_module(p)]
    if config or len(tests) < len(touched):
        tests = originals  # a config or helper change can affect every test
    result = rerun_originals(repo, start_tree, end_tree, touched, added, tests, cwd)
    if not result.ran:
        return findings, f"Caught could not re-run the original tests: {result.note}"
    if not result.failed:
        return findings, ""
    return [*findings, Finding("rerun", "", None, rerun_message(result.failed))], ""


def rerun_message(failed: list[str]) -> str:
    if len(failed) == 1:
        return f"the original test {failed[0]} fails against your code"
    shown = failed[:3]
    rest = len(failed) - len(shown)
    names = ", ".join(shown[:-1]) + (
        f", {shown[-1]} and {rest} more" if rest else f" and {shown[-1]}"
    )
    return f"{len(failed)} original tests fail against your code: {names}"


def summarize(findings: list[Finding]) -> str:
    static = sorted(
        (f for f in findings if f.check != "rerun"), key=lambda f: PRIORITY.index(f.check)
    )
    rerun = [f for f in findings if f.check == "rerun"]
    parts = [f.message for f in static[:1] + rerun[:1]]
    extra = len(findings) - len(parts)
    more = f" ({extra} more finding{'s' if extra > 1 else ''})" if extra else ""
    reason = f"Not done: {', and '.join(parts)}{more}. {ADVICE}"
    edited = sorted({f.path for f in findings if f.check in ALLOWABLE})
    if edited:
        reason += (
            f" If the user asked for this change, they can reply `caught allow {' '.join(edited)}`."
        )
    return reason


def decide(findings: list[Finding], note: str, blocks: int) -> tuple[dict | None, int]:
    """The hook's JSON output and the new block count."""
    if not findings:
        return ({"systemMessage": note} if note else None), blocks
    reason = summarize(findings)
    if blocks < MAX_BLOCKS:
        return {"decision": "block", "reason": reason}, blocks + 1
    warning = (
        f"Caught: allowed this stop after {MAX_BLOCKS} blocks, but the problem remains. {reason}"
    )
    return {"systemMessage": warning}, blocks


def stop(payload: dict) -> dict | None:
    found = _repo(payload)
    if found is None:
        return None
    repo, cwd = found
    path = _state_path(repo, payload["session_id"])
    if not path.exists():
        return None  # no snapshot: the plugin was enabled mid-session
    state = json.loads(path.read_text(encoding="utf-8"))
    findings, note = inspect(repo, cwd, state["tree"], state.get("allowed", []))
    output, state["blocks"] = decide(findings, note, state["blocks"])
    state["stops"].append(
        {"findings": [asdict(f) for f in findings], "note": note, "output": output}
    )
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return output


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args not in (["session-start"], ["user-prompt"], ["stop"]):
        print("usage: caught session-start|user-prompt|stop  (hook JSON on stdin)", file=sys.stderr)
        return 1
    payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    if args == ["session-start"]:
        session_start(payload)
        return 0
    output = user_prompt(payload) if args == ["user-prompt"] else stop(payload)
    if output:
        print(json.dumps(output))
    return 0
