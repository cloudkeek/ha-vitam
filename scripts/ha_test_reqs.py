"""Print the pinned requirements HA's Bluetooth stack needs for our tests.

Re-run after updating pytest-homeassistant-custom-component:
    uv add --dev $(uv run python scripts/ha_test_reqs.py)
"""

import json
import pathlib

import homeassistant.components as components

BASE = pathlib.Path(components.__path__[0])
todo = ["bluetooth", "bluetooth_adapters", "usb"]
seen: set[str] = set()
reqs: set[str] = set()

while todo:
    domain = todo.pop()
    if domain in seen:
        continue
    seen.add(domain)
    manifest = json.loads((BASE / domain / "manifest.json").read_text())
    reqs.update(manifest.get("requirements", []))
    todo.extend(manifest.get("dependencies", []))

print(" ".join(sorted(reqs)))
