"""Shared radial menu layout in logical pixels."""
import math

HOLD_MS = 400
SIDE = 272
DIAMETER = 74


def actions(timer):
    focus = ("Focus", "25") if timer.phase == "idle" else (
        ("Resume", "resume") if timer.paused else ("Pause", "pause"))
    items = [("Board", "home"), ("Quota", "quota"), focus,
             ("Alerts", "alerts"), ("Settings", "settings")]
    for i, (label, action) in enumerate(items):
        angle = i * math.tau / len(items)
        radius = 96
        mid = (SIDE - DIAMETER) / 2
        yield label, action, round(mid + radius*math.sin(angle)), round(mid - radius*math.cos(angle))
    yield "×", "close", int(mid), int(mid)
