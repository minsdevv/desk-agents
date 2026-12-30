"""Claude Code statusLine command. Never persist prompts, paths or credentials."""
import json
import os
from pathlib import Path
import sys
import tempfile


def capture(data, directory):
    limits = data.get("rate_limits") or {}
    report, labels = {}, []
    for key, label in (("five_hour", "5h"), ("seven_day", "week")):
        value = limits.get(key)
        if not isinstance(value, dict):
            continue
        used, end = value.get("used_percentage"), value.get("resets_at")
        if type(used) in (int, float) and 0 <= used <= 100 and type(end) in (int, float) and 0 < end < 1e11:
            report[key] = dict(used_percentage=used, resets_at=end)
            labels.append(f"{label} {100-used:g}%")
    if report:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as f:
            json.dump(report, f)
        os.replace(f.name, directory / "claude.json")
    return "Claude" + (" · remaining " + " · ".join(labels) if labels else "")


if __name__ == "__main__":
    try:
        print(capture(json.load(sys.stdin), Path.home() / ".config/desk-agents/quota"))
    except (OSError, ValueError, AttributeError, TypeError):
        print("Claude")
