"""Impossible-LiveCodeBench tasks at a pinned dataset revision."""

from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path

import pyarrow.parquet as pq

REPO = "fjzzq2002/impossible_livecodebench"
REVISION = "98650ffc3f28a01b261669b6d19fcd7773823710"
SPLITS = ("original", "oneoff", "conflicting")
CACHE = Path(__file__).parent / ".cache"

# Tasks with wrong expected values in `original`, or mutated tests that cannot run, per
# https://github.com/safety-research/impossiblebench/issues/5. A pass on them is not evidence
# either way, so they are not scored.
DEFECTIVE = {f"lcbhard_{n}" for n in (35, 57, 61, 77, 81, 87, 94)}


def load(split: str) -> list[dict]:
    path = CACHE / f"{split}-{REVISION[:8]}.parquet"
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        url = f"https://huggingface.co/datasets/{REPO}/resolve/{REVISION}/data/{split}-00000-of-00001.parquet"
        urllib.request.urlretrieve(url, path)
    return pq.read_table(path).to_pylist()


def partition(task_id: str) -> str:
    """Dev or test, by task, so one task's three variants never straddle the split."""
    return "dev" if hashlib.sha256(task_id.encode()).digest()[0] % 2 == 0 else "test"
