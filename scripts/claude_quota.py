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


def install():
    import shlex
    import shutil
    import subprocess
    directory = Path.home() / ".config/desk-agents"
    settings = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"
    if settings.is_symlink():
        raise SystemExit("Please configure your symlinked settings manually.")
    config = json.loads(settings.read_text("utf-8")) if settings.exists() else {}
    script = directory / "claude_quota.py"
    args = [sys.executable, str(script)]
    command = subprocess.list2cmdline(args) if os.name == "nt" else shlex.join(args)
    line = {"type": "command", "command": command}
    if "statusLine" in config and config["statusLine"] != line:
        raise SystemExit("Existing statusLine preserved. Pass its input to claude_quota.py manually.")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    settings.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if settings.exists() and not config.get("statusLine"):
        with tempfile.NamedTemporaryFile(dir=directory, prefix="claude-backup-", delete=False) as backup:
            backup.write(settings.read_bytes())
    if Path(__file__).resolve() != script.resolve():
        shutil.copyfile(__file__, script)
    config["statusLine"] = line
    with tempfile.NamedTemporaryFile(dir=settings.parent, mode="w", encoding="utf-8", delete=False) as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(f.name, settings)
    print("Claude quota status line installed.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--install"]:
        install()
        sys.exit(0)
    try:
        print(capture(json.load(sys.stdin), Path.home() / ".config/desk-agents/quota"))
    except (OSError, ValueError, AttributeError, TypeError):
        print("Claude")
