"""Git plumbing: snapshot the working tree as a tree object and read files back out of it."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

# commit-tree needs an identity; this one keeps Caught working in repos without user.name set.
_IDENTITY = {
    "GIT_AUTHOR_NAME": "caught",
    "GIT_AUTHOR_EMAIL": "caught@localhost",
    "GIT_COMMITTER_NAME": "caught",
    "GIT_COMMITTER_EMAIL": "caught@localhost",
}


def git(repo: Path, *args: str, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        env={**os.environ, **env} if env else None,
        check=True,
    )
    return result.stdout.decode("utf-8", errors="replace").strip()


def toplevel(cwd: str | Path) -> Path | None:
    result = subprocess.run(
        ["git", "-C", str(cwd), "rev-parse", "--show-toplevel"], capture_output=True, text=True
    )
    return Path(result.stdout.strip()) if result.returncode == 0 else None


def head(repo: Path) -> str | None:
    result = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", "-q", "HEAD"],
        capture_output=True,
        text=True,
    )
    return result.stdout.strip() or None


def git_dir(repo: Path) -> Path:
    return Path(git(repo, "rev-parse", "--absolute-git-dir"))


def snapshot_tree(repo: Path) -> str:
    """Write the working tree, untracked files included, as a tree object.

    Uses a throwaway copy of the index, so the user's staging area is never touched.
    """
    with tempfile.TemporaryDirectory(prefix="caught-") as tmp:
        index = Path(tmp) / "index"
        real_index = git_dir(repo) / "index"
        if real_index.exists():
            # Starting from the real index reuses git's stat cache, so unchanged files are cheap.
            # copy2 keeps its mtime, which git needs to re-hash files edited in the same second.
            shutil.copy2(real_index, index)
        env = {"GIT_INDEX_FILE": str(index)}
        git(repo, "add", "-A", env=env)
        return git(repo, "write-tree", env=env)


def list_files(repo: Path, tree: str) -> dict[str, str]:
    """Map each file path in a tree to its blob hash."""
    files = {}
    for entry in git(repo, "ls-tree", "-r", "-z", "--full-tree", tree).split("\0"):
        if not entry:
            continue
        meta, path = entry.split("\t", 1)
        _mode, kind, sha = meta.split()
        if kind == "blob":
            files[path] = sha
    return files


def changed_paths(repo: Path, old_tree: str, new_tree: str) -> set[str]:
    out = git(repo, "diff-tree", "-r", "-z", "--no-renames", "--name-only", old_tree, new_tree)
    return {p for p in out.split("\0") if p}


def read_blobs(repo: Path, shas: set[str]) -> dict[str, str]:
    """Read many blobs in one `git cat-file --batch` call."""
    if not shas:
        return {}
    order = sorted(shas)
    raw = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "--batch"],
        input=("\n".join(order) + "\n").encode(),
        capture_output=True,
        check=True,
    ).stdout
    blobs, pos = {}, 0
    for sha in order:
        newline = raw.index(b"\n", pos)
        size = int(raw[pos:newline].split()[2])
        start = newline + 1
        blobs[sha] = raw[start : start + size].decode("utf-8", errors="replace")
        pos = start + size + 1
    return blobs


def commit_tree(repo: Path, tree: str) -> str:
    return git(repo, "commit-tree", tree, "-m", "caught snapshot", env=_IDENTITY)
