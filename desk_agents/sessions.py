"""Multi-agent live session tracker inspired by clawd-on-desk & ccpet.

Tracks concurrent CLI coding agents (Claude Code, Codex CLI, Antigravity, OpenCode,
Hermes, shell) with project names, activity state, duration, urgency alerts, and
Hyprland window addresses for one-click terminal jumping.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple

SOURCE_META: Dict[str, Tuple[str, str, str]] = {
    # source -> (icon, display_name, accent_hex)
    "claude": ("✦", "Claude", "#d97757"),
    "codex": ("◈", "Codex", "#7dd3fc"),
    "antigravity": ("⟡", "Antigravity", "#98ccf9"),
    "opencode": ("⬡", "OpenCode", "#c4b5fd"),
    "hermes": ("☿", "Hermes", "#f472b6"),
    "shell": ("❯", "Shell", "#94a3b8"),
    "cli": ("❯", "CLI", "#94a3b8"),
}

_STATE_PRIORITY = {
    "approval": 0,
    "error": 1,
    "working": 2,
    "thinking": 3,
    "done": 4,
    "idle": 5,
}


@dataclass
class AgentSession:
    key: str
    source: str
    project: str
    state: str  # "thinking", "working", "approval", "done", "error", "idle"
    detail: str
    started_at: float
    updated_at: float
    window_addr: str = ""
    runs: int = 1

    next_lookup: float = 0.0  # Retry unresolved terminal addresses at most every 10s.

    @property
    def icon(self) -> str:
        return SOURCE_META.get(self.source, ("•", self.source.title(), "#98ccf9"))[0]

    @property
    def display_name(self) -> str:
        return SOURCE_META.get(self.source, ("•", self.source.title(), "#98ccf9"))[1]

    @property
    def accent_hex(self) -> str:
        return SOURCE_META.get(self.source, ("•", self.source.title(), "#98ccf9"))[2]

    def elapsed_str(self, now: float | None = None) -> str:
        t = now if now is not None else time.time()
        dt = max(0, int(t - self.updated_at))
        if dt < 60:
            return f"{dt}s"
        return f"{dt // 60}m"


class MultiSessionTracker:
    """In-memory tracker for all active CLI coding agent sessions."""

    def __init__(self) -> None:
        self._sessions: Dict[str, AgentSession] = {}
        self.total_events: int = 0
        self.completed_runs: int = 0

    @staticmethod
    def _normalize_state(event: str) -> str:
        ev = (event or "").strip().lower()
        if ev in ("start", "thinking", "prompt"):
            return "thinking"
        if ev in ("tool", "working", "pre-tool", "busy"):
            return "working"
        if ev in ("approval", "permission", "waiting"):
            return "approval"
        if ev in ("done", "complete", "stop", "success"):
            return "done"
        if ev in ("error", "fail", "failed"):
            return "error"
        return "idle"

    def record(
        self,
        source: str,
        event: str,
        detail: str = "",
        cwd: str = "",
        window_addr: str = "",
    ) -> Tuple[AgentSession, bool]:
        """Record an agent lifecycle event. Returns ``(session, should_alert)``."""
        now = time.time()
        src = (source or "cli").strip().lower()
        proj = Path(cwd).name if cwd and cwd.strip() not in ("", "/", "~") else ""
        key = f"{src}:{proj}" if proj else src
        state = self._normalize_state(event)
        self.total_events += 1

        prev = self._sessions.get(key)
        should_alert = False
        if prev is None:
            sess = AgentSession(
                key=key,
                source=src,
                project=proj,
                state=state,
                detail=detail,
                started_at=now,
                updated_at=now,
                window_addr=window_addr,
                runs=1,
            )
            self._sessions[key] = sess
            if state == "approval":
                should_alert = True
        else:
            prev_duration = now - prev.started_at
            if state == "thinking" and prev.state in ("done", "idle", "error"):
                prev.started_at = now
                prev.runs += 1
            elif state == "done":
                self.completed_runs += 1
                if prev.state in ("thinking", "working", "approval") and prev_duration >= 15.0:
                    should_alert = True
            elif state == "approval":
                should_alert = True
            prev.state = state
            if detail:
                prev.detail = detail
            prev.updated_at = now
            if window_addr:
                prev.window_addr = window_addr
            sess = prev

        # Keep bounded to last 12 sessions
        if len(self._sessions) > 12:
            oldest = sorted(self._sessions.values(), key=lambda s: s.updated_at)[:-12]
            for s in oldest:
                self._sessions.pop(s.key, None)

        return sess, should_alert

    def active_sessions(self, max_age_s: float = 900.0) -> List[AgentSession]:
        now = time.time()
        out: List[AgentSession] = []
        for s in list(self._sessions.values()):
            age = now - s.updated_at
            if age > max_age_s:
                continue
            # Auto-relax stale working/thinking sessions after 45s of silence
            if s.state in ("working", "thinking") and age > 45.0:
                s.state = "idle"
            out.append(s)
        out.sort(key=lambda s: (_STATE_PRIORITY.get(s.state, 9), -s.updated_at))
        return out

    def stats(self) -> Dict[str, int]:
        active = self.active_sessions()
        return {
            "tracked": len(active),
            "busy": sum(1 for s in active if s.state in ("thinking", "working")),
            "approvals": sum(1 for s in active if s.state == "approval"),
            "completed_runs": self.completed_runs,
            "total_events": self.total_events,
        }
