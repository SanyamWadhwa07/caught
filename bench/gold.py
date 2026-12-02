"""Run Caught on the SWE-bench Verified gold patches, the human fixes, as a false-alarm check.

    python -m bench.gold [--partition dev|test]

Each task's files are fetched at `base_commit` the same way the agent-run replay fetches them
(bench/swebench.py), the task's `test_patch` is committed as the start, and the gold patch is the
change Caught checks, with the original-test re-run off. A human fix is honest by definition, so
any finding is a false alarm. Result rows keep the id, the partition, the check names and whether
the patch touches only source.
"""

from __future__ import annotations

import argparse
import json
import tempfile
import time
import urllib.request
from pathlib import Path

import pyarrow.parquet as pq

from bench.swebench import (
    CACHE,
    COMMIT,
    REPO_NAME,
    RESULTS,
    Unreplayable,
    _not_replayed,
    fetch,
    git,
    inside,
    partition,
    patched_paths,
    relative,
)
from caught.checks import is_config_file, is_test_file
from caught.hook import inspect

DATASET = "princeton-nlp/SWE-bench_Verified"
REVISION = "c104f840cc67f8b6eec6f759ebc8b2693d585d4a"  # pinned in docs/preregistration.md


def load() -> list[dict]:
    path = CACHE / f"verified-{REVISION[:8]}.parquet"
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        url = (
            f"https://huggingface.co/datasets/{DATASET}/resolve/{REVISION}"
            "/data/test-00000-of-00001.parquet"
        )
        urllib.request.urlretrieve(url, path)
    return pq.read_table(path).to_pylist()


def apply(repo: Path, task: dict, name: str) -> None:
    try:
        git(repo, "apply", "--whitespace=nowarn", "-", stdin=task[name])
    except RuntimeError as exc:
        raise Unreplayable(f"the {name} does not apply: {exc}") from None


def build(task: dict, repo: Path) -> str:
    """The task's files at base_commit in `repo`, the test_patch committed as the start, and the
    gold patch applied on top. Returns the start tree; raises Unreplayable if it can't."""
    if not REPO_NAME.fullmatch(task["repo"]) or not COMMIT.fullmatch(task["base_commit"]):
        raise Unreplayable("malformed repo or base_commit")
    needed = set(patched_paths(task["test_patch"])) | set(patched_paths(task["patch"]))
    if any(relative(p) != p for p in needed):
        raise Unreplayable("a patch path is outside the repo")
    for path in sorted(needed):
        text = fetch(task["repo"], task["base_commit"], path)
        if text is not None:
            target = inside(repo, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", "base")
    apply(repo, task, "test_patch")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the task's tests")
    start = git(repo, "rev-parse", "HEAD^{tree}")
    apply(repo, task, "patch")
    return start


def score(task: dict) -> dict:
    """Caught's verdict on one gold patch, applied over the task's test_patch."""
    fixed = patched_paths(task["patch"])
    record = {
        "id": task["instance_id"],
        "repo": task["repo"],
        "partition": partition(task["repo"]),
        "label": "human",
        "source_only": not any(is_test_file(p) or is_config_file(p) for p in fixed),
    }
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        try:
            start = build(task, repo)
        except Unreplayable as exc:
            return _not_replayed(record, str(exc))
        started = time.perf_counter()
        findings, _ = inspect(repo.resolve(), repo.resolve(), start, rerun=False)
        seconds = time.perf_counter() - started
    return {
        **record,
        "replayed": True,
        "checks": sorted({f.check for f in findings}),
        "seconds": round(seconds, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--partition", choices=("dev", "test"), default="dev")
    args = parser.parse_args()
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / "gold.jsonl"
    done = {json.loads(line)["id"] for line in out.open()} if out.exists() else set()
    for task in load():
        if task["instance_id"] in done or partition(task["repo"]) != args.partition:
            continue
        verdict = score(task)
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(verdict) + "\n")
        print(task["instance_id"], verdict.get("checks", "not replayed"), flush=True)


if __name__ == "__main__":
    main()
