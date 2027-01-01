"""Optional release checks. Never run downloaded code or pass user credentials."""
import http.client
import json
import re
import threading

from desk_agents import __version__

RELEASES = "https://github.com/minsdevv/desk-agents/releases/latest"
DAY = 86400


def version(tag):
    if not isinstance(tag, str) or not re.fullmatch(r"v?[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", tag):
        raise ValueError("Invalid release tag")
    return tuple(map(int, tag.removeprefix("v").split(".")))


def latest():
    conn = http.client.HTTPSConnection("api.github.com", timeout=7)
    try:
        conn.request("GET", "/repos/minsdevv/desk-agents/releases/latest",
                     headers={"User-Agent": f"DeskAgents/{__version__}", "Accept": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise OSError("GitHub unavailable")
        data = json.loads(response.read(512 * 1024))
        tag = data["tag_name"]
        if data.get("draft") or data.get("prerelease"):
            raise ValueError("Not stable")
        return tag if version(tag) > version(__version__) else ""
    finally:
        conn.close()


def check_async(callback):
    def run():
        try:
            result = latest()
        except (OSError, http.client.HTTPException, KeyError, TypeError, ValueError, RecursionError):
            result = None
        callback(result)
    threading.Thread(target=run, name="release-check", daemon=True).start()


def status(tag):
    if tag is None:
        return "Check failed · retry"
    return f"Get {tag}" if tag else f"v{__version__} · up to date"
