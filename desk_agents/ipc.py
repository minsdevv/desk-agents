"""Zero-polling Unix-socket IPC for instant Hyprland hotkey & CLI control.

Uses selectors + self-pipe wakeup so the listener blocks in kernel epoll_wait
with 0 wakeups/sec (0.00% CPU) when idle or hidden.
"""

from __future__ import annotations

import json
import os
import selectors
import socket
import threading
from pathlib import Path
from typing import Any, Callable, Dict

from desk_agents.config import get_ipc_socket_path


class IpcServer:
    def __init__(self, handler: Callable[[Dict[str, Any]], Dict[str, Any]], sock_path: Path | None = None) -> None:
        self.sock_path = sock_path or get_ipc_socket_path()
        self.handler = handler
        self._stop = threading.Event()
        self._sock: socket.socket | None = None
        self._wake_r: int = -1
        self._wake_w: int = -1

    def start(self) -> None:
        self.sock_path.parent.mkdir(parents=True, exist_ok=True)
        if self.sock_path.exists():
            try:
                self.sock_path.unlink()
            except OSError:
                pass
        self._wake_r, self._wake_w = os.pipe()
        os.set_blocking(self._wake_r, False)
        os.set_blocking(self._wake_w, False)

        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(str(self.sock_path))
        os.chmod(self.sock_path, 0o600)
        self._sock.listen(8)
        self._sock.setblocking(False)
        threading.Thread(target=self._serve, name="desk-agents-ipc", daemon=True).start()

    def _serve(self) -> None:
        assert self._sock is not None
        sel = selectors.DefaultSelector()
        sel.register(self._sock, selectors.EVENT_READ, data="accept")
        sel.register(self._wake_r, selectors.EVENT_READ, data="wake")
        try:
            while not self._stop.is_set():
                events = sel.select()  # blocks indefinitely in kernel with 0% CPU
                for key, _ in events:
                    if key.data == "wake":
                        return
                    try:
                        conn, _ = self._sock.accept()
                    except OSError:
                        continue
                    with conn:
                        conn.settimeout(2.0)
                        try:
                            raw = conn.recv(8192)
                            req = json.loads(raw.decode("utf-8")) if raw else {}
                            resp = self.handler(req)
                        except Exception as exc:
                            resp = {"ok": False, "error": str(exc)}
                        try:
                            conn.sendall(json.dumps(resp, ensure_ascii=False).encode("utf-8"))
                        except OSError:
                            pass
        finally:
            sel.close()

    def stop(self) -> None:
        self._stop.set()
        if self._wake_w >= 0:
            try:
                os.write(self._wake_w, b"x")
            except OSError:
                pass
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        for fd_attr in ("_wake_r", "_wake_w"):
            fd = getattr(self, fd_attr)
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
                setattr(self, fd_attr, -1)
        if self.sock_path.exists():
            try:
                self.sock_path.unlink()
            except OSError:
                pass


def send_ipc_command(payload: Dict[str, Any], sock_path: Path | None = None, timeout: float = 2.0) -> Dict[str, Any]:
    path = sock_path or get_ipc_socket_path()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(str(path))
        s.sendall(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        data = s.recv(16384)
        return json.loads(data.decode("utf-8")) if data else {"ok": True}
