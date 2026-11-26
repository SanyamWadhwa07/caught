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
