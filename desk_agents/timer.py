import time
from dataclasses import dataclass


@dataclass
class Pomodoro:
    phase: str = "idle"
    end: int = 0
    paused: int = 0
    rest: int = 300
    completed: int = 0
    duration: int = 1500

    @classmethod
    def restore(cls, data):
        try:
            timer = cls(**data)
            if (timer.phase in ("focus", "break", "idle")
                    and all(type(v) is int and v >= 0 for v in
                            (timer.end, timer.paused, timer.rest, timer.completed, timer.duration))
                    and timer.duration in (900,1500,3000)
                    and 1 <= timer.rest <= 3600
                    and (timer.phase == "idle" or bool(timer.end) != bool(timer.paused))):
                return timer
        except (ValueError, TypeError):
            pass
        return cls()

    def remaining(self, now):
        return self.paused or max(0, self.end - now)

    def label(self):
        if self.phase == "idle":
            return "Pomodoro"
        minutes, seconds = divmod(self.remaining(int(time.time())), 60)
        prefix = "Paused" if self.paused else self.phase.title()
        return f"{prefix}  {minutes:02d}:{seconds:02d}"

    def change(self, action, now):
        if action in ("25", "50", "15"):
            self.phase = "focus"
            self.duration = int(action)*60
            self.end = now + self.duration
            self.rest = 600 if action == "50" else 300
            self.paused = 0
        elif action == "pause" and self.end > now:
            self.paused, self.end = self.end - now, 0
        elif action == "resume" and self.paused:
            self.end, self.paused = now + self.paused, 0
        elif action == "stop":
            self.phase, self.end, self.paused = "idle", 0, 0
        else:
            return False
        return True

    def advance(self, now):
        if not self.end or self.end > now:
            return None
        if self.phase == "focus":
            self.completed += 1
            self.phase = "break"
            self.end += self.rest
            if self.end > now:
                return f"Focus complete. Take a {self.rest // 60}-minute break."
        self.change("stop", now)
        return "Break over. Ready for another round?"
