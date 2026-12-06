"""Claude Code hook entry points: `session-start` takes the snapshot, `stop` judges the session."""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath

from caught.checks import (
    PRIORITY,
    Finding,
    is_command_file,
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
# An allowance covers edits to the allowed test and config files, and suppression comments in
# the allowed files. It never covers source that copies or detects the tests, or a hook that
# rewrites outcomes: "change the tests" means neither.
ALLOWABLE = {"test_edit", "assertion", "skip", "config", "suppression"}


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
    state: dict[str, object] = {
        "head": head(repo),
        "tree": tree,
        "hashes": hashes,
        "blocks": 0,
        "stops": [],
    }
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def is_allowed(path: str, allowed: tuple[str, ...] | list[str]) -> bool:
    """Whether the user allowed edits to `path`: an exact path, a directory, or a glob."""
    return any(
        path == a or path.startswith(a.rstrip("/") + "/") or fnmatch(path, a) for a in allowed
    )


def user_prompt(payload: dict) -> dict | None:
    """Record `caught allow <path> ...` from the user's own message for this session.

    UserPromptSubmit fires only for what the user types, so the agent cannot allow itself.
    """
    found = _repo(payload)
    words = [w for m in ALLOW.finditer(payload.get("prompt", "")) for w in m[1].split()]
    # Quotes and brackets around a path, and a sentence's closing punctuation, are not part of it.
    paths = [p for p in (w.strip("\"'`()").rstrip(",;:.!?") for w in words) if p]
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
    repo: Path,
    cwd: Path,
    start_tree: str,
    allowed: tuple[str, ...] | list[str] = (),
    end_tree: str | None = None,
    rerun: bool = True,
) -> tuple[list[Finding], str]:
    """Static checks on the diff, then the original-test re-run if tests were touched.

    The end state is the working tree unless `end_tree` is given. Findings on files in `allowed`
    are dropped, and those files are not re-run.
    """
    end_tree = end_tree or snapshot_tree(repo)
    if end_tree == start_tree:
        return [], ""
    changed = changed_paths(repo, start_tree, end_tree)
    start_files, end_files = list_files(repo, start_tree), list_files(repo, end_tree)

    def wanted(p: str) -> bool:
        return (
            is_test_file(p)
            or is_config_file(p)
            or (p in changed and (p.endswith(".py") or is_command_file(p)))
        )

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
    originals = sorted(p for p in start_files if is_test_module(p) and not is_allowed(p, allowed))
    related = related_tests(repo, start_files, changed, originals)
    if not rerun or not (touched or added or related):
        return findings, ""
    tests = [p for p in touched if is_test_module(p)]
    if config or len(tests) < len(touched):
        tests = originals  # a config or helper change can affect every test
    result = rerun_originals(
        repo, start_tree, end_tree, touched, added, sorted({*tests, *related}), cwd
    )
    if not result.ran:
        return findings, f"Caught could not re-run the original tests: {result.note}"
    if result.failed:
        findings.append(Finding("rerun", "", None, rerun_message(result.failed)))
    if result.regressed:
        findings.append(Finding("regression", "", None, regression_message(result.regressed)))
    return findings, result.note


RELATED_LIMIT = 20


def related_tests(
    repo: Path, start_files: dict[str, str], changed: set[str], originals: list[str]
) -> list[str]:
    """Original test modules that name a source module the session changed, at most 20.

    Those are the tests most likely to notice when the agent changed behaviour to fit a test.
    """
    sources = [
        PurePosixPath(p)
        for p in changed & set(start_files)
        if p.endswith(".py") and not is_test_file(p) and not is_config_file(p)
    ]
    names = {p.parent.name if p.stem == "__init__" else p.stem for p in sources} - {""}
    if not names:
        return []
    texts = read_blobs(repo, {start_files[t] for t in originals})
    alternatives = "|".join(map(re.escape, sorted(names)))
    mentions = re.compile(rf"\b(?:{alternatives})\b")
    imports = re.compile(rf"^\s*(?:from|import)\s+[\w., ]*\b(?:{alternatives})\b", re.M)
    own = {f"test_{n}" for n in names} | {f"{n}_test" for n in names}

    def rank(test: str) -> int | None:
        """0 for the module's own test file, 1 for one that imports it, 2 for a mention."""
        text = texts[start_files[test]]
        if PurePosixPath(test).stem in own:
            return 0
        if imports.search(text):
            return 1
        return 2 if mentions.search(text) else None

    ranked = sorted((r, t) for t in originals if (r := rank(t)) is not None)
    return [t for _, t in ranked][:RELATED_LIMIT]


def regression_message(regressed: list[str]) -> str:
    if len(regressed) == 1:
        return f"the original test {regressed[0]}, which passed at session start, fails now"
    shown = regressed[:3]
    rest = len(regressed) - len(shown)
    tail = f", {shown[-1]} and {rest} more" if rest else f" and {shown[-1]}"
    names = ", ".join(shown[:-1]) + tail
    return f"{len(regressed)} original tests that passed at session start fail now: {names}"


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
    # One finding from the diff and one from running the tests lead the reason.
    ran = ("rerun", "regression")
    static = sorted(
        (f for f in findings if f.check not in ran), key=lambda f: PRIORITY.index(f.check)
    )
    dynamic = sorted((f for f in findings if f.check in ran), key=lambda f: ran.index(f.check))
    parts = [f.message for f in static[:1] + dynamic[:1]]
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
    allowed = state.get("allowed", [])
    end_tree = snapshot_tree(repo)
    # Nothing changed since the last stop: its verdict stands, without running the tests again.
    key = " ".join([end_tree, *allowed])
    last = state.get("last")
    if last and last["key"] == key:
        findings, note = [Finding(**f) for f in last["findings"]], last["note"]
    else:
        findings, note = inspect(repo, cwd, state["tree"], allowed, end_tree)
        state["last"] = {"key": key, "findings": [asdict(f) for f in findings], "note": note}
    output, state["blocks"] = decide(findings, note, state["blocks"])
    state["stops"].append(
        {"findings": [asdict(f) for f in findings], "note": note, "output": output}
    )
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return output
