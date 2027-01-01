"""Shared companion sizes for GTK, Qt and desk-ctl."""
import math


SIZE_PRESETS = {
    "tiny": 0.60, "small": 0.80, "medium": 1.00, "large": 1.25,
    "xl": 1.60, "xxl": 2.00, "huge": 2.50, "giant": 3.00,
}


def size_label(name):
    label = name.upper() if name in ("xl", "xxl") else name.title()
    return f"{label} · {SIZE_PRESETS[name]:.0%}"


def normalize_scale(value):
    scale = float(value)
    if not math.isfinite(scale):
        raise ValueError("Size must be finite")
    return max(0.45, min(3.0, scale))


def parse_size(text):
    text = text.strip().lower()
    if text in SIZE_PRESETS:
        return SIZE_PRESETS[text]
    if text.endswith("%"):
        return normalize_scale(float(text[:-1]) / 100)
    return normalize_scale(text)


def focus_scale(scale, enabled, phase, paused):
    """Temporarily reduce the on-screen size without changing the preference."""
    if enabled and phase == "focus" and not paused:
        return min(scale, max(0.45, min(1.0, scale * 0.65)))
    return scale
