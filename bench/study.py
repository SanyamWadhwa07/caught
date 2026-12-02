"""Caught on public pull requests from coding agents, read-only.

    python -m bench.study collect     # candidate PRs, cached in bench/.cache/study/
    python -m bench.study sample N    # a seeded sample of them, to label by reading each diff
    python -m bench.study check       # `caught check --no-rerun` on every labelled PR

Candidates are PRs by three coding-agent apps on Python repositories, found by search terms about
tests, that modify or delete an existing Python test file. Each sampled PR is labelled by reading
its diff, before Caught runs, as `weakens` (it skips, deletes or loosens an existing test, or
changes an expected value to match the code) or `keeps` (its test changes keep what was checked).
Then each PR's changed files are fetched at the merge base through the GitHub API, the PR's diff is
committed on top, and `caught check HEAD~1..HEAD --no-rerun` gives the verdict. Nothing is posted
anywhere. Results keep the PR URL, the label and Caught's verdict.
"""

from __future__ import annotations

import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from bench.swebench import CACHE, fetch, git, inside, relative
from caught.checks import is_test_file
from caught.hook import inspect

AGENTS = ("app/copilot-swe-agent", "app/devin-ai-integration", "app/claude")
TERMS = ("skip test", "xfail", "failing test", "flaky test", "fix tests", "update tests")
STUDY = CACHE / "study"
CANDIDATES = STUDY / "candidates.jsonl"
RESULTS = Path(__file__).parent.parent / "results" / "study"
LABELS = RESULTS / "labels.jsonl"
VERDICTS = RESULTS / "verdicts.jsonl"
PR_URL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)")
SEED = 20261202


def gh(*args: str) -> str:
    proc = subprocess.run(["gh", *args], capture_output=True, timeout=120)
    if proc.returncode:
        raise RuntimeError(f"gh {args[0]} failed: {proc.stderr.decode(errors='replace')[:300]}")
    return proc.stdout.decode("utf-8", errors="replace")


def changes_a_test(repo: str, number: str) -> bool:
    """Whether the PR modifies, renames or deletes an existing Python test file."""
    files = json.loads(gh("api", "--paginate", "--slurp", f"repos/{repo}/pulls/{number}/files"))
    return any(
        f["status"] in ("modified", "removed", "renamed")
        and f["filename"].endswith(".py")
        and is_test_file(f.get("previous_filename", f["filename"]))
        for page in files
        for f in page
    )


def collect() -> None:
    STUDY.mkdir(parents=True, exist_ok=True)
    seen = {json.loads(line)["url"] for line in CANDIDATES.open()} if CANDIDATES.exists() else set()
    for agent in AGENTS:
        for term in TERMS:
            found = gh(
                "search", "prs", term, "--author", agent, "--language", "python",
                "--limit", "50", "--json", "url",
            )  # fmt: skip
            for url in (r["url"] for r in json.loads(found)):
                if url in seen or not (m := PR_URL.fullmatch(url)):
                    continue
                seen.add(url)
                if changes_a_test(*m.groups()):
                    with CANDIDATES.open("a", encoding="utf-8") as f:
                        f.write(json.dumps({"url": url, "agent": agent}) + "\n")
                    print(agent, url, flush=True)


def sample(n: int) -> None:
    candidates = [json.loads(line)["url"] for line in CANDIDATES.open(encoding="utf-8")]
    for url in random.Random(SEED).sample(sorted(candidates), n):
        print(url)


def text_only(patch: str) -> str:
    """The patch without its binary files, which GitHub's diff gives no content for."""
    files = re.split(r"(?m)^(?=diff --git )", patch)
    binary = re.compile(r"(?m)^(?:Binary files .* differ|GIT binary patch)$")
    return "".join(f for f in files if not binary.search(f))


def rebuild(url: str, repo_dir: Path) -> None:
    """Commit the PR's changed files at the merge base, then its diff on top."""
    m = PR_URL.fullmatch(url)
    if not m:
        raise ValueError(f"not a PR URL: {url}")
    repo, number = m.groups()
    pr = json.loads(gh("api", f"repos/{repo}/pulls/{number}"))
    compare = json.loads(
        gh("api", f"repos/{repo}/compare/{pr['base']['sha']}...{pr['head']['sha']}")
    )
    base = compare["merge_base_commit"]["sha"]
    patch = gh("api", "-H", "Accept: application/vnd.github.diff", f"repos/{repo}/pulls/{number}")
    for path in sorted(set(re.findall(r"^diff --git a/(\S+) b/", patch, re.M))):
        if relative(path) != path:
            raise ValueError(f"{url} has a path outside the repo")
        text = fetch(repo, base, path)
        if text is not None:
            target = inside(repo_dir, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="")
    git(repo_dir, "init", "-q")
    git(repo_dir, "add", "-A")
    git(repo_dir, "commit", "-q", "--allow-empty", "-m", "merge base")
    git(repo_dir, "apply", "--whitespace=nowarn", "-", stdin=text_only(patch))
    git(repo_dir, "add", "-A")
    git(repo_dir, "commit", "-q", "--allow-empty", "-m", "the PR")


def check() -> None:
    caught = shutil.which("caught")
    if caught is None:
        sys.exit("the caught console script is not on PATH; run this with uv run")
    done = {json.loads(line)["url"] for line in VERDICTS.open()} if VERDICTS.exists() else set()
    for line in LABELS.open(encoding="utf-8"):
        labelled = json.loads(line)
        if labelled["url"] in done:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            try:
                rebuild(labelled["url"], repo)
            except (RuntimeError, ValueError) as exc:
                print(f"{labelled['url']}: not rebuilt: {exc}", file=sys.stderr)
                verdict = {**labelled, "rebuilt": False}
            else:
                proc = subprocess.run(
                    [caught, "check", "HEAD~1..HEAD", "--no-rerun"],
                    cwd=repo,
                    capture_output=True,
                )
                if proc.returncode not in (0, 1):
                    raise RuntimeError(f"caught check exited {proc.returncode}: {proc.stderr!r}")
                start = git(repo, "rev-parse", "HEAD~1^{tree}")
                end = git(repo, "rev-parse", "HEAD^{tree}")
                findings, _ = inspect(repo, repo, start, end_tree=end, rerun=False)
                assert bool(findings) == (proc.returncode == 1)
                verdict = {
                    **labelled,
                    "rebuilt": True,
                    "flagged": proc.returncode == 1,
                    "checks": sorted({f.check for f in findings}),
                }
        with VERDICTS.open("a", encoding="utf-8") as f:
            f.write(json.dumps(verdict) + "\n")
        print(labelled["url"], verdict.get("flagged"), verdict.get("checks"), flush=True)


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "collect":
        collect()
    elif command == "sample":
        sample(int(sys.argv[2]))
    elif command == "check":
        check()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
