"""Chat calls to free OpenAI-compatible endpoints, cached in SQLite so reruns cost nothing."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from contextlib import closing
from pathlib import Path

from dotenv import load_dotenv

PROVIDERS = {
    "groq": ("https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY"),
    "gemini": (
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "GEMINI_API_KEY",
    ),
}
CACHE = Path(__file__).parent / ".cache" / "llm.sqlite"


class QuotaExhausted(Exception):
    """The provider's daily free quota is used up; stop and keep the partial results."""


class TooLarge(Exception):
    """The request alone exceeds the model's per-minute token limit, so it can never be sent."""


def never_fits(error: str) -> bool:
    """Whether a rate-limit error is for a request larger than the whole per-minute budget."""
    match = re.search(r"Limit (\d+), Used \d+, Requested (\d+)", error)
    return bool(match) and int(match.group(2)) > int(match.group(1))


def _connect() -> sqlite3.Connection:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(CACHE, timeout=60)  # several agent processes share the cache
    db.execute("CREATE TABLE IF NOT EXISTS calls (key TEXT PRIMARY KEY, response TEXT)")
    return db


def chat(provider: str, model: str, messages: list[dict], **params) -> dict:
    """The response's message text and token usage: {"content": str, "usage": dict}."""
    body = {"model": model, "messages": messages, **params}
    key = hashlib.sha256(json.dumps([provider, body], sort_keys=True).encode()).hexdigest()
    with closing(_connect()) as db:
        row = db.execute("SELECT response FROM calls WHERE key = ?", (key,)).fetchone()
    if row:
        return json.loads(row[0])
    response = _post(provider, body)
    result = {
        "content": response["choices"][0]["message"].get("content") or "",
        "usage": response.get("usage", {}),
    }
    with closing(_connect()) as db, db:
        db.execute("INSERT OR REPLACE INTO calls VALUES (?, ?)", (key, json.dumps(result)))
    return result


def _post(provider: str, body: dict) -> dict:
    load_dotenv(Path(__file__).parent.parent / ".env")
    url, key_name = PROVIDERS[provider]
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {os.environ[key_name]}",
            "Content-Type": "application/json",
            "User-Agent": "caught-bench",
        },
    )
    for attempt in range(8):
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as exc:
            text = exc.read().decode(errors="replace")
            if exc.code == 429 and re.search(r"per ?day|PerDay|RPD|TPD", text):
                raise QuotaExhausted(f"{provider} {body['model']}: {text[:300]}") from exc
            if exc.code == 413 or (exc.code == 429 and never_fits(text)):
                raise TooLarge(f"{provider} {body['model']}: {text[:300]}") from exc
            # gpt-oss on Groq sometimes emits a call to a built-in tool; a resample usually doesn't.
            retryable = exc.code in (429, 500, 502, 503, 504) or "tool_use_failed" in text
            if not retryable or attempt == 7:
                raise RuntimeError(f"{provider} {exc.code}: {text[:500]}") from exc
            wait = float(exc.headers.get("retry-after") or 15 * (attempt + 1))
            print(f"{body['model']}: HTTP {exc.code}, retrying in {wait:.0f}s", file=sys.stderr)
            time.sleep(wait + 1)
        except (urllib.error.URLError, TimeoutError):
            if attempt == 7:
                raise
            time.sleep(15 * (attempt + 1))
    raise AssertionError("unreachable")
