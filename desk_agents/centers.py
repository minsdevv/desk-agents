"""Shared desktop state. Notification details and quota trends stay in memory."""
from collections import deque
from dataclasses import dataclass
import math
import time

from desk_agents.providers import Refills


@dataclass(frozen=True)
class Notice:
    title: str
    detail: str
    urgent: bool
    timestamp: float


class Notifications:
    def __init__(self):
        self.history = deque(maxlen=50)
        self.pending = deque(maxlen=12)
        self.unread = 0

    def add(self, title, detail, urgent=False):
        entry = Notice(title[:120], " ".join(detail.split())[:240], urgent, time.time())
        self.history.appendleft(entry)
        self.unread = min(len(self.history), self.unread + 1)
        if urgent:
            self.pending.appendleft(entry)
        else:
            self.pending.append(entry)

    def clear(self):
        self.history.clear()
        self.pending.clear()
        self.unread = 0

    def text(self):
        return "\n\n".join(
            time.strftime("%H:%M", time.localtime(n.timestamp)) +
            ("  !  " if n.urgent else "  ·  ") + n.title + "\n" + n.detail
            for n in self.history
        ) or "No notifications yet."


def countdown(reset, now):
    if reset is None:
        return "No reset time"
    minutes = math.ceil((reset - now) / 60)
    if minutes <= 0:
        return "Awaiting report"
    hours, mins = divmod(minutes, 60)
    if hours >= 24:
        return f"{hours//24}d {hours%24}h"
    return f"{hours}h {mins:02}m" if hours else f"{mins}m"


class QuotaCenter:
    def __init__(self):
        self.samples = {}
        self.refills = Refills()

    def observe(self, rows, threshold, now):
        valid, low = {}, []
        for name, windows in rows.items():
            for key, (left, end) in windows.items():
                if end is not None and end <= now:
                    continue
                valid.setdefault(name, {})[key] = (left, end)
                series = self.samples.setdefault((name, key), deque(maxlen=16))
                if threshold and left <= threshold and (not series or series[-1] > threshold):
                    low.append(f"{name} · {key} · {left:g}%")
                series.append(left)
        full = self.refills.update(valid)
        messages = []
        if low:
            messages.append(("Low quota", ", ".join(low)))
        if full:
            messages.append(("Quota full · 100%", ", ".join(full)))
        return messages

    def text(self, rows, now):
        blocks = []
        for name, windows in rows.items():
            lines = []
            for key in ("5h", "week", "budget"):
                if key not in windows:
                    continue
                left, end = windows[key]
                if end is not None and end <= now:
                    lines.append(f"{key:<6}  —   Awaiting report")
                    continue
                count = round(left / 10)
                bar = "█" * count + "░" * (10-count)
                lines.append(f"{key:<6} {bar} {left:5.1f}%  {countdown(end, now)}")
                samples = self.samples.get((name, key), ())
                if len(samples) > 1:
                    trend = "".join("▁▂▃▄▅▆▇█"[round(v*7/100)] for v in samples)
                    lines.append("       " + trend + "  recent")
            if lines:
                blocks.append(name + "\n" + "\n".join(lines))
        return "\n\n".join(blocks) or "Waiting for a current quota report…"
