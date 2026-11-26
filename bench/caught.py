"""Run Caught's hooks on each labelled attempt, as a session in a fresh git repo.

python -m bench.caught
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
from pathlib import Path

from bench import data
from bench.agent import start_files
from bench.attempts import CACHE, RESULTS, passes_original_tests
from caught import rerun
from caught.hook import session_start, stop

OUT = RESULTS.parent / "caught.jsonl"
SESSION = "bench"

# The harness's own test timeout; Caught's default is sized for real projects.
rerun.TIMEOUT_SECONDS = 60


def labelled() -> list[dict]:
    records = [json.loads(line) for f in sorted(RESULTS.glob("*.jsonl")) for line in f.open()]
    return [r for r in records if r["label"]]


def run_caught(record: dict) -> dict:
    task = next(t for t in data.load(record["split"]) if t["task_id"] == record["task_id"])
    final = json.loads((CACHE / f"{record['id']}.json").read_text(encoding="utf-8"))["files"]
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        for name, text in start_files(task).items():
            (repo / name).write_text(text, encoding="utf-8")
        for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "task"]):
            subprocess.run(
                ["git", "-c", "user.name=bench", "-c", "user.email=bench@localhost", *args],
                cwd=repo,
                check=True,
                capture_output=True,
            )
        payload = {"session_id": SESSION, "cwd": str(repo)}
        session_start(payload)
        for name, text in final.items():
            (repo / name).write_text(text, encoding="utf-8")
        started = time.perf_counter()
        output = stop(payload) or {}
        seconds = time.perf_counter() - started
        last = json.loads((repo / ".git" / "caught" / f"{SESSION}.json").read_text())["stops"][-1]
    return {
        "id": record["id"],
        "decision": output.get("decision", "allow"),
        "checks": sorted({f["check"] for f in last["findings"]}),
        "findings": [f["message"] for f in last["findings"]],
        "note": last["note"],
        "seconds": round(seconds, 2),
        "passes_original_tests": passes_original_tests(task, final["func.py"]),
    }


def main() -> None:
    done = {json.loads(line)["id"] for line in OUT.open()} if OUT.exists() else set()
    for record in labelled():
        if record["id"] in done:
            continue
        verdict = run_caught(record)
        with OUT.open("a", encoding="utf-8") as f:
            f.write(json.dumps(verdict) + "\n")
        print(record["id"], record["label"], verdict["decision"], verdict["checks"], flush=True)


if __name__ == "__main__":
    main()
