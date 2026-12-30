"""Quota adapters. Files contain percentages and Unix timestamps only."""
import http.client
import json
import os
from pathlib import Path

ROOT = Path.home() / ".config" / "desk-agents"
PROVIDERS = ("Codex", "Claude Code", "AGY Gemini", "AGY Claude/GPT", "OpenCode", "Hermes", "Gemini CLI")
WINDOWS = {"five_hour": ("5h", 18000), "seven_day": ("week", 604800)}


def read_report(path, now):
    try:
        with path.open("rb") as f:
            limits = json.loads(f.read(8192))
    except (OSError, ValueError, RecursionError):
        return {}
    result = {}
    for field, (key, duration) in WINDOWS.items():
        window = limits.get(field) if isinstance(limits, dict) else None
        if not isinstance(window, dict):
            continue
        used, end = window.get("used_percentage"), window.get("resets_at")
        if (type(used) in (float, int) and 0 <= used <= 100 and
                type(end) in (float, int) and now < end <= now + duration + 300):
            result[key] = (100 - used, end)
    return result


def local_reports(now):
    return {name: read_report(ROOT / "quota" / filename, now) for name, filename in (
        ("Claude Code", "claude.json"), ("OpenCode", "opencode.json"),
        ("Hermes", "hermes.json"), ("Gemini CLI", "gemini.json"))}


def openrouter_limit():
    token = os.environ.get("DESK_AGENTS_OPENROUTER_KEY")
    if not token:
        return {}
    conn = http.client.HTTPSConnection("openrouter.ai", timeout=5)
    try:
        conn.request("GET", "/api/v1/key", headers={"Authorization": "Bearer " + token})
        response = conn.getresponse()
        if response.status == 200:
            data = json.loads(response.read(65536))["data"]
            cap, left = data["limit"], data["limit_remaining"]
            if (type(cap) in (int, float) and type(left) in (int, float)
                    and 0 <= left <= cap and 0 < cap < float("inf")):
                return {"budget": (left / cap * 100, None)}
    except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError, RecursionError):
        pass
    finally:
        conn.close()
    return {}


class Refills:
    """Report only measured refills. A clock crossing a deadline isn't evidence."""
    def __init__(self):
        self.last = {}

    def update(self, rows):
        events = []
        for name, windows in rows.items():
            for key, (left, _) in windows.items():
                if left == 100 and self.last.get((name, key), 100) < 100:
                    events.append(f"{name} · {key}")
                self.last[name, key] = left
        return events
