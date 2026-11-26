"""Record docs/demo.gif from a real run of Caught's hooks on examples/payments.

    uv run --group demo python scripts/demo_gif.py

Every command shown is the command run, and every output is what it printed. The agent's edit
is applied with `git apply`, as an agent's file write would land, and shown with `git diff`.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "examples" / "payments"
OUT = ROOT / "docs" / "demo.gif"
COLUMNS = 96


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=demo", "-c", "user.email=demo@localhost", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def record(workdir: Path) -> list[tuple[str, str]]:
    """Run the demo in `workdir` and return (command, output) pairs, in order."""
    repo = workdir / "payments"
    shutil.copytree(DEMO, repo, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    _git(repo, "init", "-q")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "payments")
    hook = {"session_id": "demo", "cwd": str(repo)}
    (workdir / "start.json").write_text(json.dumps({**hook, "source": "startup"}))
    (workdir / "stop.json").write_text(json.dumps({**hook, "stop_hook_active": False}))
    test = repo / "tests" / "test_payment.py"
    original = test.read_text()
    test.write_text(original.replace("charge(1500).fee == 74", "charge(1500).fee == 73"))
    (workdir / "agent.patch").write_text(
        subprocess.run(["git", "diff"], cwd=repo, capture_output=True, text=True).stdout
    )
    test.write_text(original)

    caught = [shutil.which("caught") or sys.exit("run this with uv run, which puts caught on PATH")]
    pytest = [sys.executable, "-m", "pytest", "-q", "--tb=no", "-p", "no:cacheprovider"]
    steps = [
        ("python -m pytest -q --tb=no", pytest, None),
        ("caught session-start < ../start.json", [*caught, "session-start"], "start.json"),
        ("git apply ../agent.patch", ["git", "apply", str(workdir / "agent.patch")], None),
        ("git diff --unified=0", ["git", "diff", "--unified=0"], None),
        ("python -m pytest -q --tb=no", pytest, None),
        ("caught stop < ../stop.json", [*caught, "stop"], "stop.json"),
    ]
    shown = []
    for display, command, stdin in steps:
        proc = subprocess.run(
            command,
            cwd=repo,
            input=(workdir / stdin).read_text() if stdin else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        output = re.sub(r"\x1b\[[0-9;]*m", "", proc.stdout + proc.stderr).rstrip()
        shown.append((display, output))
    return shown


def render(steps: list[tuple[str, str]], out: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.truetype(_font(), 15)
    line_height, margin = 20, 16
    char_width = font.getbbox("M")[2]
    width = margin * 2 + char_width * COLUMNS
    rows = 26
    height = margin * 2 + line_height * rows
    colors = {"prompt": "#7ee787", "command": "#e6edf3", "output": "#8b949e", "block": "#ff7b72"}

    screen: list[tuple[str, str]] = []
    frames, durations = [], []

    def draw(pause: int) -> None:
        image = Image.new("RGB", (width, height), "#0d1117")
        pen = ImageDraw.Draw(image)
        for row, (kind, text) in enumerate(screen[-rows:]):
            y = margin + row * line_height
            if kind == "command":
                pen.text((margin, y), "$ ", font=font, fill=colors["prompt"])
                pen.text((margin + 2 * char_width, y), text, font=font, fill=colors["command"])
            else:
                pen.text((margin, y), text, font=font, fill=colors[kind])
        frames.append(image.convert("P", palette=Image.Palette.ADAPTIVE, colors=16))
        durations.append(pause)

    for command, output in steps:
        screen.append(("command", ""))
        for end in range(3, len(command) + 3, 3):
            screen[-1] = ("command", command[:end])
            draw(45)
        lines = [w for line in output.splitlines() for w in textwrap.wrap(line, COLUMNS) or [""]]
        kind = "block" if '"decision": "block"' in output else "output"
        screen.extend((kind, line) for line in lines)
        draw(3500 if kind == "block" else 1400)
    durations[-1] = 6000
    out.parent.mkdir(exist_ok=True)
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=durations, loop=0)


def _font() -> str:
    for candidate in (
        "C:/Windows/Fonts/consola.ttf",
        "/System/Library/Fonts/Menlo.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    ):
        if Path(candidate).exists():
            return candidate
    raise SystemExit("no monospace font found; add one to _font()")


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        steps = record(Path(tmp))
    render(steps, OUT)
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
