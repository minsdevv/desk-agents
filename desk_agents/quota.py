"""Read account limits without inspecting credentials or estimating token costs."""

from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import shutil
from desk_agents.providers import local_reports, openrouter_limit
import time


def codex_limits(home, now):
    paths = []
    for path in (home / "sessions").rglob("*.jsonl"):
        try:
            paths.append((path.stat().st_mtime, path))
        except OSError:
            continue
    best, limits = 0, {}
    # Bound reads even when transcripts contain large tool outputs.
    for modified, path in sorted(paths, reverse=True)[:12]:
        if modified < best:
            break
        try:
            with path.open("rb") as stream:
                stream.seek(max(0, os.fstat(stream.fileno()).st_size - 1024**2))
                for line in stream:
                    if b'"rate_limits"' not in line or b'"token_count"' not in line:
                        continue
                    try:
                        event = json.loads(line)
                        payload = event["payload"]
                        data = payload["rate_limits"]
                        if (event["type"] != "event_msg" or payload["type"] != "token_count"
                                or data.get("limit_id") not in (None, "codex")
                                or not isinstance(data.get("primary"), dict)):
                            continue
                        stamp = datetime.fromisoformat(event["timestamp"]).timestamp()
                        if stamp > best:
                            best, limits = stamp, data
                    except (KeyError, ValueError, AttributeError, TypeError, OverflowError, RecursionError):
                        continue
        except OSError:
            continue
    result = {}
    for key in ("primary", "secondary"):
        value = limits.get(key)
        if not isinstance(value, dict):
            continue
        minutes = value.get("window_minutes")
        used, reset = value.get("used_percent"), value.get("resets_at")
        if (minutes in (300, 10080) and type(used) in (int, float) and 0 <= used <= 100
                and type(reset) in (int, float) and now < reset <= now + minutes * 60 + 300):
            result["5h" if minutes == 300 else "week"] = (100 - used, reset)
    return best, result


def parse_agy(output, now):
    groups = {"Gemini Models": "AGY Gemini", "Claude and GPT models": "AGY Claude/GPT"}
    windows = {"Weekly Limit Remaining": "week", "Five Hour Limit Remaining": "5h"}
    rows = {}
    for line in output.splitlines():
        fields = line.split("\t")
        if len(fields) != 4:
            continue
        group, window, percent, reset = map(str.strip, fields)
        if group not in groups or window not in windows or not percent.endswith("%"):
            continue
        try:
            left = float(percent[:-1])
            when = datetime.fromisoformat(reset).timestamp() if reset else None
        except (ValueError, OverflowError, OSError):
            continue
        if 0 <= left <= 100 and (when is None or when > now):
            rows.setdefault(groups[group], {})[windows[window]] = (left, when)
    return rows


def read_quota(on_codex=None):
    stamp, codex = codex_limits(Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex"), time.time())
    if on_codex:
        on_codex(stamp, codex)
    rows = {"Codex": codex, "AGY Gemini": {}, "AGY Claude/GPT": {}}
    rows.update(local_reports(time.time()))
    if os.environ.get("DESK_AGENTS_OPENROUTER_KEY"):
        rows["OpenRouter"] = openrouter_limit()
    try:
        agy = shutil.which("agy") or str(Path.home() / ".local/bin/agy")
        proc = subprocess.run([agy, "usage"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=25, check=True, text=True,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        rows.update(parse_agy(proc.stdout, time.time()))
    except (OSError, subprocess.SubprocessError, UnicodeError):
        pass
    return {"codex_reported_at": stamp, "checked_at": time.time(), "remaining": rows}


def display(value, now):
    if not value:
        return "—"
    left, reset = value
    if reset is not None and reset <= now:
        return "—"
    suffix = ""
    if reset:
        when = datetime.fromtimestamp(reset)
        fmt = "%H:%M" if when.date() == datetime.fromtimestamp(now).date() else "%d/%m %H:%M"
        suffix = " · " + when.strftime(fmt)
    return f"{left:g}%" + suffix
