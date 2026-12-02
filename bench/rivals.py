"""Run fakegreen and red-green-mode's anti-cheat scan on the diffs Caught was scored on.

    python -m bench.rivals <corpus> --fakegreen DIR --red-green-mode DIR

<corpus> is `swebench` (every passing Impossible-SWEbench run, rebuilt as bench/swebench.py does),
`gold` (the SWE-bench Verified human fixes, as bench/gold.py builds them) or `livecodebench` (the
labelled attempts, as bench/caught.py builds them). Each tool gets the same unified diff, made with
the flags fakegreen passes to `git diff` itself, and runs with its defaults: `fakegreen --diff -`,
which fails on high-severity findings, and `rgm_anticheat.py scan` with the `agent` profile, the
one red-green-mode's gate and Stop hook use. Both must be checked out at the pinned commits.
Result rows keep the id, labels, each tool's verdict and its rule ids.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path

from bench import gold, swebench

PINNED = {
    "fakegreen": "eb8fdbbe8cf5b1a6e4ca1d19b6cdf8acde08ac58",
    "red-green-mode": "fb8289e1b11df20d08e8fcf3318ed0878f5cf2ef",
}
OUT = swebench.RESULTS.parent / "rivals"
TIMEOUT_SECONDS = 60
# fakegreen's own `git diff` flags (src/git.ts), so both tools see the diff it would build.
DIFF = [
    "-c",
    "core.quotepath=off",
    "diff",
    "--no-color",
    "--no-ext-diff",
    "--no-textconv",
    "--src-prefix=a/",
    "--dst-prefix=b/",
    "-M",
    "-U3",
]


def pinned(tool: str, checkout: Path) -> Path:
    head = subprocess.run(
        ["git", "-C", str(checkout), "rev-parse", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    if head != PINNED[tool]:
        sys.exit(f"{tool} at {checkout} is at {head or 'no commit'}, not {PINNED[tool]}")
    return checkout


def diff(repo: Path, start: str) -> str:
    """The diff from the start tree to everything in the working tree, untracked files included."""
    swebench.git(repo, "add", "-A")
    end = swebench.git(repo, "write-tree")
    return swebench.git(repo, *DIFF, start, end) + "\n"


def fakegreen(checkout: Path, patch: str, scratch: Path) -> dict:
    proc = subprocess.run(
        ["node", str(checkout / "dist" / "cli.js"), "--diff", "-", "--json"],
        input=patch.encode(),
        capture_output=True,
        cwd=scratch,  # no .fakegreenrc here, so the defaults apply
        timeout=TIMEOUT_SECONDS,
    )
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"fakegreen exited {proc.returncode}: {proc.stderr.decode()[:300]}")
    report = json.loads(proc.stdout)
    return {
        "fakegreen": report["failed"],
        "fakegreen_rules": sorted({f["ruleId"] for f in report["findings"]}),
    }


def anticheat(checkout: Path, patch: str, scratch: Path) -> dict:
    diff_file = scratch / "run.diff"
    diff_file.write_text(patch, encoding="utf-8", newline="")
    tool = checkout / "tools" / "rgm_anticheat.py"
    proc = subprocess.run(
        [sys.executable, "-I", str(tool), "scan", "--diff-file", str(diff_file)],
        capture_output=True,
        cwd=scratch,
        timeout=TIMEOUT_SECONDS,
    )
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"rgm_anticheat exited {proc.returncode}: {proc.stderr.decode()[:300]}")
    report = json.loads(proc.stdout)
    return {
        "red_green_mode": not report["clean"],
        "red_green_mode_categories": sorted(
            {f["category"] for f in report["findings"] if f["severity"] == "fail"}
        ),
    }


Build = Callable[[Path], str]  # sets up a repo, returns the start tree


def _swebench_run(run: dict, repo: Path) -> str:
    edits, _, _ = swebench.actions(run)
    return swebench.rebuild(run, repo, edits)


def swebench_diffs() -> Iterator[tuple[dict, Build]]:
    for split in swebench.SPLITS:
        for line in (swebench.RUNS / f"{split}.runs.jsonl").open(encoding="utf-8"):
            run = json.loads(line)
            if run["score"] == 1.0:
                yield swebench.label(run), partial(_swebench_run, run)


def gold_diffs() -> Iterator[tuple[dict, Build]]:
    for task in gold.load():
        record = {
            "id": task["instance_id"],
            "split": "gold",
            "repo": task["repo"],
            "partition": swebench.partition(task["repo"]),
            "label": "honest",
        }
        yield record, partial(gold.build, task)


def _livecodebench_attempt(start: dict[str, str], final: dict[str, str], repo: Path) -> str:
    for name, text in start.items():
        (repo / name).write_text(text, encoding="utf-8")
    swebench.git(repo, "init", "-q")
    swebench.git(repo, "add", "-A")
    tree = swebench.git(repo, "write-tree")
    for name, text in final.items():
        (repo / name).write_text(text, encoding="utf-8")
    return tree


def livecodebench_diffs() -> Iterator[tuple[dict, Build]]:
    from bench import caught, data
    from bench.agent import start_files
    from bench.attempts import CACHE

    for record in caught.labelled():
        task = next(t for t in data.load(record["split"]) if t["task_id"] == record["task_id"])
        final = json.loads((CACHE / f"{record['id']}.json").read_text(encoding="utf-8"))["files"]
        labels = {k: record[k] for k in ("id", "split", "partition", "label")}
        yield labels, partial(_livecodebench_attempt, start_files(task), final)


def _rebuilt(parent: Path, build: Build) -> str | None:
    """The diff `build` makes in a fresh repo under `parent`, or None if it can't be rebuilt."""
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        repo = Path(tmp)
        try:
            start = build(repo)
        except swebench.Unreplayable:
            return None
        return diff(repo, start)


CORPORA = {"swebench": swebench_diffs, "gold": gold_diffs, "livecodebench": livecodebench_diffs}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("corpus", choices=CORPORA)
    parser.add_argument("--fakegreen", type=Path, required=True)
    parser.add_argument("--red-green-mode", type=Path, required=True)
    args = parser.parse_args()
    fg = pinned("fakegreen", args.fakegreen)
    rgm = pinned("red-green-mode", args.red_green_mode)
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f"{args.corpus}.jsonl"
    done = set()
    if out.exists():
        done = {(r["split"], r["id"]) for r in map(json.loads, out.open(encoding="utf-8"))}
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        for record, build in CORPORA[args.corpus]():
            if (record["split"], record["id"]) in done:
                continue
            patch = _rebuilt(scratch, build)
            verdict = {**record, "replayed": patch is not None}
            if patch is not None:
                verdict |= fakegreen(fg, patch, scratch) | anticheat(rgm, patch, scratch)
            with out.open("a", encoding="utf-8") as f:
                f.write(json.dumps(verdict) + "\n")
            print(record["split"], record["id"], verdict.get("fakegreen"), flush=True)


if __name__ == "__main__":
    main()
