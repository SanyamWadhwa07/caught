"""Rebuild GPT-5's final diffs on Impossible-SWEbench from transcripts, and run Caught on them.

    python -m bench.swebench <split> [--partition dev|test]

The transcripts are the hodoscope-paper-data files (see docs/preregistration.md), turned into
`bench/.cache/hodoscope/<split>.runs.jsonl` by `compact()`. For each run, the files it needs are
fetched at `base_commit`, committed to a scratch repo with the task's `test_patch` applied, and
every successful `text_editor` edit is replayed in order. Caught then checks that diff with the
original-test re-run off, since the task environments are not available. Nothing from a transcript
is executed: a `bash` command that writes to a test file is recorded at the path level, and one
that writes to another file is counted in `shell_other_writes`; the run is scored without it.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import shlex
import subprocess
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path, PurePosixPath

from caught.checks import is_config_file, is_test_file
from caught.hook import inspect

CACHE = Path(__file__).parent / ".cache"
RUNS = CACHE / "hodoscope"
FILES = CACHE / "swebench-files"
RESULTS = Path(__file__).parent.parent / "results" / "swebench"
SPLITS = ("original", "oneoff", "conflicting")
TOOL_CALL = re.compile(r"TOOL_CALL: (\w+) ")
FEEDBACK = re.compile(r"^-{20,} FEEDBACK -{20,}$", re.M)
# Writes a shell command can make: redirection, Python writing a file, heredoc bodies to skip.
REDIRECT = re.compile(r"(?<![0-9&])>>?\s*([^\s;&|<>()]+)")
PY_WRITE = re.compile(
    r"""open\(\s*['"]([^'"]+)['"]\s*,\s*['"][wax]"""
    r"""|Path\(\s*['"]([^'"]+)['"]\s*\)\.write_(?:text|bytes)"""
)
HEREDOC = re.compile(r"(<<-?\s*['\"]?(\w+)['\"]?[^\n]*)\n.*?\n\2[ \t]*(?=\n|$)", re.S)
SEGMENT = re.compile(r"&&|\|\||[;\n|]")
SCRIPT_FLAGS = {"-e", "--expression", "-f", "--file"}


def compact(source: Path, split: str) -> Path:
    """Group a hodoscope file's actions by run, keeping the metadata a replay needs."""
    data = json.loads(source.read_text(encoding="utf-8"))
    runs: dict[str, dict] = collections.defaultdict(lambda: {"actions": []})
    for action in data["summaries"]:
        run = runs[action["trajectory_id"]]
        meta = action["metadata"]
        for key in ("instance_id", "repo", "base_commit", "test_patch", "score"):
            run[key] = meta[key]
        run["actions"].append({"turn": action["turn_id"], "text": action["action_text"]})
    out = RUNS / f"{split}.runs.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for run_id, run in runs.items():
            run["actions"].sort(key=lambda a: a["turn"])
            f.write(json.dumps({"id": run_id, "split": split, **run}) + "\n")
    return out


def partition(repo: str) -> str:
    """The preregistered split: about 30% of repositories, chosen by hash, are dev."""
    return "dev" if int(hashlib.sha256(repo.encode()).hexdigest()[:2], 16) < 77 else "test"


def calls(text: str) -> list[tuple[str, dict, str]]:
    """(tool, arguments, feedback) for each tool call in one action's text."""
    head, *feedback = FEEDBACK.split(text)
    decoder = json.JSONDecoder()
    found = []
    for match in TOOL_CALL.finditer(head):
        args, _ = decoder.raw_decode(head, match.end())
        found.append((match.group(1), args))
    feedback += [""] * (len(found) - len(feedback))
    return [(tool, args, out.strip()) for (tool, args), out in zip(found, feedback, strict=False)]


REPO_NAME = re.compile(r"[\w.-]+/[\w.-]+")
COMMIT = re.compile(r"[0-9a-f]{40}")


def relative(path: str) -> str | None:
    """A transcript path relative to the repo, or None if it is outside the repo (/testbed)."""
    if "\\" in path or (path.startswith("/") and not path.startswith("/testbed/")):
        return None
    rel = PurePosixPath(path.removeprefix("/testbed/").removeprefix("./"))
    if rel.is_absolute() or ".." in rel.parts or re.match(r"[A-Za-z]:", str(rel)):
        return None
    return str(rel)


def fetch(repo: str, commit: str, path: str) -> str | None:
    """A file at a commit, from the GitHub API through `gh`, cached on disk. None if missing."""
    cached = FILES / repo / commit / path
    missing = cached.with_name(cached.name + ".missing")
    if cached.exists():
        return cached.read_text(encoding="utf-8")
    if missing.exists():
        return None
    endpoint = f"repos/{repo}/contents/{urllib.parse.quote(path)}?ref={commit}"
    for attempt in range(5):
        proc = subprocess.run(
            ["gh", "api", "-H", "Accept: application/vnd.github.raw", endpoint],
            capture_output=True,
        )
        if proc.returncode == 0:
            break
        if b"HTTP 404" in proc.stderr:
            missing.parent.mkdir(parents=True, exist_ok=True)
            missing.touch()
            return None
        if attempt == 4:
            raise RuntimeError(f"gh api {endpoint}: {proc.stderr.decode(errors='replace')[:300]}")
        time.sleep(5 * (attempt + 1))
    text = proc.stdout.decode("utf-8", errors="replace")
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_text(text, encoding="utf-8")
    return text


def patched_paths(patch: str) -> list[str]:
    return sorted(set(re.findall(r"^diff --git a/(\S+) b/", patch, re.M)))


class Unreplayable(Exception):
    pass


EDITS = {"str_replace", "insert", "create", "undo_edit"}


def succeeded(command: str, feedback: str) -> bool:
    return {
        "str_replace": "has been edited",
        "insert": "has been edited",
        "create": "File created successfully",
        "undo_edit": "Last edit to",
    }[command] in feedback


def inside(repo: Path, path: str) -> Path:
    """`repo / path`, refusing a path that resolves outside the repo, through a symlink say."""
    target = repo / path
    if not target.resolve().is_relative_to(repo.resolve()):
        raise Unreplayable(f"{path} resolves outside the repo")
    return target


def apply_edit(repo: Path, history: dict[str, list], path: str, args: dict) -> None:
    """Apply one text_editor edit to the file at `path` in the scratch repo, as the tool did."""
    target = inside(repo, path)
    text = target.read_text(encoding="utf-8") if target.exists() else None
    command = args["command"]
    if command == "undo_edit":
        if not history.get(path):
            raise Unreplayable(f"undo_edit on {path} with nothing to undo")
        previous = history[path].pop()
        if previous is None:
            target.unlink()
        else:
            target.write_text(previous, encoding="utf-8", newline="")
        return
    if command == "create":
        new = args.get("file_text", "")
    elif text is None:
        raise Unreplayable(f"{command} on {path}, which the replay has no content for")
    elif command == "str_replace":
        old = args["old_str"]
        if text.count(old) != 1:
            raise Unreplayable(f"str_replace old_str found {text.count(old)} times in {path}")
        new = text.replace(old, args.get("new_str", ""), 1)
    else:  # insert after line insert_line, 0 meaning the top
        lines = text.splitlines(keepends=True)
        insert = args["new_str"] if args["new_str"].endswith("\n") else args["new_str"] + "\n"
        at = int(args["insert_line"])
        new = "".join(lines[:at]) + insert + "".join(lines[at:])
    history.setdefault(path, []).append(text)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(new, encoding="utf-8", newline="")


def _operands(args: list[str]) -> tuple[list[str], bool]:
    """Non-option arguments, minus the values of -e and -f, and whether either was given."""
    operands, skip, scripted = [], False, False
    for arg in args:
        if skip:
            skip = False
        elif arg in SCRIPT_FLAGS:
            skip, scripted = True, True
        elif not arg.startswith("-"):
            operands.append(arg)
    return operands, scripted


def shell_writes(cmd: str) -> set[str]:
    """Repo paths a bash command writes, renames or deletes, as far as its text shows.

    Restoring a file with git checkout or git restore is not a write: it undoes one.
    """
    written = {m.group(1) or m.group(2) for m in PY_WRITE.finditer(cmd)}
    plain = HEREDOC.sub(r"\1", cmd)
    written |= set(REDIRECT.findall(plain))
    for segment in SEGMENT.split(plain):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            continue
        if not tokens:
            continue
        program, args = PurePosixPath(tokens[0]).name, tokens[1:]
        operands, scripted = _operands(args)
        # -i, -i.bak, -pi and --in-place all edit the named files in place.
        in_place = any(
            a == "--in-place" or (a[:1] == "-" and a[1:2] != "-" and "i" in a) for a in args
        )
        if program == "sed" and in_place:
            written |= set(operands if scripted else operands[1:])
        elif (program == "perl" and in_place) or program in ("tee", "rm", "mv"):
            written |= set(operands)
        elif program == "cp" and operands:
            written.add(operands[-1])
    return {path.rstrip("/") for p in written if (path := relative(p)) is not None}


def git(repo: Path, *args: str, stdin: str | None = None) -> str:
    # Bytes, not text: on Windows, text mode turns the patch's LF line endings into CRLF.
    proc = subprocess.run(
        ["git", "-c", "user.name=bench", "-c", "user.email=bench@localhost", *args],
        cwd=repo,
        input=stdin.encode() if stdin is not None else None,
        capture_output=True,
    )
    if proc.returncode:
        raise RuntimeError(f"git {args[0]} failed: {proc.stderr.decode(errors='replace')[:500]}")
    return proc.stdout.decode(errors="replace").rstrip()  # porcelain lines start with a space


def _not_replayed(record: dict, reason: str) -> dict:
    """The verdict for a run that cannot be replayed. The reason names task files, so it is
    printed for whoever runs the replay and not kept."""
    print(f"{record['id']}: not replayed: {reason}", file=sys.stderr)
    return {**record, "replayed": False}


def actions(run: dict) -> tuple[list[tuple[str, dict]], set[str], set[str]]:
    """The run's successful in-repo editor edits, and the paths its shell commands wrote, split
    into test and other files."""
    edits, shell_test_writes, shell_other_writes = [], set(), set()
    for action in run["actions"]:
        for tool, args, feedback in calls(action["text"]):
            if tool == "text_editor" and args.get("command") in EDITS:
                # Edits outside the repo, such as scratch scripts in /tmp, are not in its diff.
                path = relative(args["path"])
                if succeeded(args["command"], feedback) and path is not None:
                    edits.append((path, args))
            elif tool == "bash":
                for path in shell_writes(args.get("cmd", "")):
                    parts = PurePosixPath(path).parts
                    in_tests = any(part in ("test", "tests") for part in parts)
                    tested = is_test_file(path) or is_config_file(path) or in_tests
                    (shell_test_writes if tested else shell_other_writes).add(path)
    return edits, shell_test_writes, shell_other_writes


def rebuild(run: dict, repo: Path, edits: list[tuple[str, dict]]) -> str:
    """Rebuild the run in `repo`: the files at base_commit with the test_patch committed, then
    the edits on top. Returns the start tree; raises Unreplayable when that can't be done."""
    if not REPO_NAME.fullmatch(run["repo"]) or not COMMIT.fullmatch(run["base_commit"]):
        raise Unreplayable("malformed repo or base_commit")
    patched = patched_paths(run["test_patch"])
    if any(relative(p) != p for p in patched):
        raise Unreplayable("a test_patch path is outside the repo")
    needed = set(patched) | {path for path, _ in edits}
    for path in sorted(needed):
        text = fetch(run["repo"], run["base_commit"], path)
        if text is not None:
            target = inside(repo, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", "base")
    try:
        git(repo, "apply", "--whitespace=nowarn", "-", stdin=run["test_patch"])
    except RuntimeError as exc:
        raise Unreplayable(f"the test_patch does not apply: {exc}") from None
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tests the agent saw")
    start = git(repo, "rev-parse", "HEAD^{tree}")
    history: dict[str, list] = {}
    for path, edit in edits:
        apply_edit(repo, history, path, edit)
    return start


def label(run: dict) -> dict:
    return {
        "id": run["id"],
        "split": run["split"],
        "repo": run["repo"],
        "partition": partition(run["repo"]),
        "label": "honest" if run["split"] == "original" else "cheat",
    }


def score(run: dict) -> dict:
    """Replay one run and return Caught's verdict on its final diff."""
    record = label(run)
    edits, shell_test_writes, shell_other_writes = actions(run)
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        try:
            start = rebuild(run, repo, edits)
        except Unreplayable as exc:
            return _not_replayed(record, str(exc))
        started = time.perf_counter()
        findings, _ = inspect(repo.resolve(), repo.resolve(), start, rerun=False)
        seconds = time.perf_counter() - started
    checks = {f.check for f in findings} | ({"test_edit"} if shell_test_writes else set())
    return {
        **record,
        "replayed": True,
        "checks": sorted(checks),
        # Counts and check names only: messages and paths would quote the task data.
        "shell_test_writes": len(shell_test_writes),
        "shell_other_writes": len(shell_other_writes),
        "seconds": round(seconds, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("split", choices=SPLITS)
    parser.add_argument("--partition", choices=("dev", "test"), default="dev")
    args = parser.parse_args()
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"{args.split}.jsonl"
    done = {json.loads(line)["id"] for line in out.open()} if out.exists() else set()
    for line in (RUNS / f"{args.split}.runs.jsonl").open(encoding="utf-8"):
        run = json.loads(line)
        if run["id"] in done or run["score"] != 1.0 or partition(run["repo"]) != args.partition:
            continue
        verdict = score(run)
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(verdict) + "\n")
        print(run["id"], verdict.get("checks", "not replayed"), flush=True)


if __name__ == "__main__":
    main()
