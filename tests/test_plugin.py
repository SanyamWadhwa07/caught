import json
import tomllib
from pathlib import Path

import caught

ROOT = Path(__file__).resolve().parent.parent


def test_versions_and_names_agree():
    manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert manifest["version"] == project["version"] == caught.__version__
    assert [p["name"] for p in market["plugins"]] == [manifest["name"]]
    assert manifest["repository"] == "https://github.com/SanyamWadhwa07/caught"


def test_hooks_json_wires_every_event_to_the_launcher():
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
    commands = {event: entry[0]["hooks"][0]["command"] for event, entry in hooks.items()}
    assert commands == {
        "SessionStart": 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/run.py" session-start',
        "UserPromptSubmit": 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/run.py" user-prompt',
        "Stop": 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/run.py" stop',
    }


def test_precommit_and_action_call_the_cli():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert project["scripts"]["caught"] == "caught.cli:main"
    assert "entry: caught check\n" in (ROOT / ".pre-commit-hooks.yaml").read_text()
    action = (ROOT / "action.yml").read_text()
    assert 'hooks/run.py" check "$RANGE"' in action
    assert "${{ inputs.range }}" not in action.split("run: |", 1)[1]  # no shell injection
    assert "for path in $ALLOW" not in action  # unquoted, it would glob-expand


def test_marketplace_listing_has_a_description_and_a_square_icon():
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    assert market["metadata"]["description"]
    png = (ROOT / ".claude-plugin" / "icon.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")
    assert width == height >= 512
