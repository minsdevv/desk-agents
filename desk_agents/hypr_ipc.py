"""Direct Hyprland Unix IPC socket client (< 0.5 ms per query) + real-time .socket2.sock stream.

Talks directly to:
  - ``$XDG_RUNTIME_DIR/hypr/<HYPRLAND_INSTANCE_SIGNATURE>/.socket.sock`` (commands/queries)
  - ``$XDG_RUNTIME_DIR/hypr/<HYPRLAND_INSTANCE_SIGNATURE>/.socket2.sock`` (event stream, 0 polling!)

Automatically discovers the newest live socket if the env var is missing (e.g. inside
systemd user units), and falls back cleanly to ``hyprctl`` if needed.
"""

from __future__ import annotations

import json
import os
import selectors
import socket
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable, Optional, Tuple


def _find_hypr_file(filename: str) -> Optional[Path]:
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "").strip()
    if sig:
        cand = runtime / "hypr" / sig / filename
        if cand.exists():
            return cand
    hypr_dir = runtime / "hypr"
    if not hypr_dir.is_dir():
        return None
    socks = [p / filename for p in hypr_dir.iterdir() if (p / filename).exists()]
    if not socks:
        return None
    socks.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return socks[0]


def find_hypr_socket() -> Optional[Path]:
    return _find_hypr_file(".socket.sock")


def find_hypr_event_socket() -> Optional[Path]:
    return _find_hypr_file(".socket2.sock")


def hypr_command(cmd: str, timeout: float = 0.35) -> Optional[str]:
    """Send a raw Hyprland IPC command (e.g. 'j/clients', 'cursorpos') directly over AF_UNIX."""
    sock_path = find_hypr_socket()
    if sock_path is not None:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(timeout)
                s.connect(str(sock_path))
                s.sendall(cmd.encode("utf-8"))
                chunks = []
                while True:
                    buf = s.recv(65536)
                    if not buf:
                        break
                    chunks.append(buf)
                return b"".join(chunks).decode("utf-8", errors="replace")
        except OSError:
            pass
    # Safe fallback to hyprctl
    try:
        parts = cmd.split("/")
        if parts[0] == "j" and len(parts) == 2:
            argv = ["hyprctl", parts[1], "-j"]
        else:
            argv = ["hyprctl", *cmd.split()]
        return subprocess.check_output(argv, timeout=1.0, stderr=subprocess.DEVNULL).decode("utf-8", errors="replace")
    except Exception:
        return None


def hypr_json(endpoint: str) -> Any:
    raw = hypr_command(f"j/{endpoint}")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def get_cursor_pos() -> Optional[Tuple[int, int]]:
    raw = hypr_command("cursorpos", timeout=0.15)
    if not raw:
        return None
    parts = raw.strip().split(",")
    if len(parts) != 2:
        return None
    try:
        return int(parts[0].strip()), int(parts[1].strip())
    except ValueError:
        return None


def get_monitor_size() -> Tuple[int, int]:
    mons = hypr_json("monitors")
    if isinstance(mons, list) and mons:
        return int(mons[0].get("width", 1920)), int(mons[0].get("height", 1080))
    return 1920, 1080


def focus_window(address: str) -> bool:
    """Jump directly to a Hyprland window by its address (e.g. '0x5643...')."""
    addr = (address or "").strip()
    if not addr:
        return False
    res = hypr_command(f"dispatch focuswindow address:{addr}")
    return bool(res and "ok" in res.lower())


def find_agent_window_address(source: str, project: str = "") -> str:
    """Best-effort match of the Hyprland terminal/IDE window hosting a CLI coding agent."""
    clients = hypr_json("clients")
    if not isinstance(clients, list):
        return ""
    src = (source or "").strip().lower()
    proj = (project or "").strip().lower()
    hints = {
        "claude": ("claude",),
        "codex": ("codex",),
        "antigravity": ("agy", "antigravity"),
        "opencode": ("opencode",),
        "hermes": ("hermes",),
    }.get(src, (src,))

    best_addr = ""
    best_score = -1
    for cl in clients:
        if not cl.get("mapped"):
            continue
        title = str(cl.get("title") or "").lower()
        cls = str(cl.get("class") or "").lower()
        addr = str(cl.get("address") or "")
        if not addr:
            continue
        score = 0
        if any(h and (h in title or h in cls) for h in hints):
            score += 6
        if proj and proj in title:
            score += 4
        if any(term in cls for term in ("kitty", "foot", "alacritty", "wezterm", "ghostty", "code", "codium")):
            score += 1
        if cl.get("focusHistoryID") == 0:
            score += 2
        elif isinstance(cl.get("focusHistoryID"), int) and cl["focusHistoryID"] <= 2:
            score += 1
        if score > best_score and score >= 3:
            best_score = score
            best_addr = addr
    return best_addr


class HyprEventListener:
    """Zero-polling event-driven listener for Hyprland .socket2.sock.

    Blocks inside kernel epoll/select with 0 wakeups/sec when idle, and invokes
    ``on_event(name, payload)`` immediately on layout/window/fullscreen events.
    """

    RELEVANT_EVENTS = frozenset({
        "fullscreen",
        "openwindow",
        "closewindow",
        "activewindow",
        "activewindowv2",
        "workspace",
        "workspacev2",
        "movewindow",
        "movewindowv2",
        "changefloatingmode",
    })

    def __init__(self, on_event: Callable[[str, str], None]) -> None:
        self.on_event = on_event
        self._stop = threading.Event()
        self._wake_r: int = -1
        self._wake_w: int = -1
        self._thread: Optional[threading.Thread] = None

    def start(self) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return True
        if find_hypr_event_socket() is None:
            return False
        self._stop.clear()
        self._wake_r, self._wake_w = os.pipe()
        os.set_blocking(self._wake_r, False)
        os.set_blocking(self._wake_w, False)
        self._thread = threading.Thread(target=self._run, name="desk-hypr-events", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        if self._wake_w >= 0:
            try:
                os.write(self._wake_w, b"x")
            except OSError:
                pass
        for attr in ("_wake_r", "_wake_w"):
            fd = getattr(self, attr)
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
                setattr(self, attr, -1)

    def _run(self) -> None:
        sock_path = find_hypr_event_socket()
        if sock_path is None:
            return
        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.connect(str(sock_path))
            sock.setblocking(False)
        except OSError:
            return

        sel = selectors.DefaultSelector()
        sel.register(sock, selectors.EVENT_READ, data="sock")
        if self._wake_r >= 0:
            sel.register(self._wake_r, selectors.EVENT_READ, data="wake")
        buf = b""
        try:
            while not self._stop.is_set():
                events = sel.select()
                for key, _ in events:
                    if key.data == "wake":
                        return
                    try:
                        chunk = sock.recv(8192)
                    except OSError:
                        return
                    if not chunk:
                        return
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        txt = line.decode("utf-8", errors="replace").strip()
                        if ">>" in txt:
                            ev_name, ev_data = txt.split(">>", 1)
                            if ev_name in self.RELEVANT_EVENTS:
                                try:
                                    self.on_event(ev_name, ev_data)
                                except Exception:
                                    pass
        finally:
            sel.close()
            try:
                sock.close()
            except OSError:
                pass
