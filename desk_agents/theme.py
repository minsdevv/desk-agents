"""Multi-preset frosted-glass & open-source-inspired UI theming for Desk Agents.

Supports 5 live-selectable styles (``desk-ctl ui <style>``):
  1. ``frosted``     — Hyprland / Quickshell Material You live wallpaper glass (Matugen auto-sync)
  2. ``claude-warm`` — Claude Code Desktop warm charcoal + terracotta studio style (claude-pet)
  3. ``clawd-hud``   — Tactical dark-glass multi-session HUD style (clawd-on-desk)
  4. ``minimal-zen`` — Ultra-translucent borderless minimal pill style (wl_shimeji / ccpet)
  5. ``matcha-paper`` — Matcha Paper terminal with translucent ivory panels
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Tuple

QUICKSHELL_COLORS_PATH = Path.home() / ".local" / "state" / "quickshell" / "user" / "generated" / "colors.json"
HYPR_GENERAL_LUA_PATH = Path.home() / ".config" / "hypr" / "hyprland" / "general.lua"

UI_THEMES = ("frosted", "claude-warm", "clawd-hud", "minimal-zen", "matcha-paper")

THEME_META: Dict[str, Tuple[str, str]] = {
    "matcha-paper": ("Matcha Paper", "Ivory terminal with green ink"),
    "frosted": ("Frosted Material You", "Live Hyprland/Matugen glass synced to wallpaper"),
    "claude-warm": ("Claude Warm Studio", "Warm obsidian + #D97757 terracotta (Claude Code Desktop)"),
    "clawd-hud": ("Clawd Tactical HUD", "Dark slate + cyan/terracotta multi-session HUD (clawd-on-desk)"),
    "minimal-zen": ("Minimal Zen Glass", "Ultra-translucent hairline floating UI (wl_shimeji / ccpet)"),
}

DEFAULT_PALETTE: Dict[str, str] = {
    "background": "#101417",
    "surface": "#101417",
    "surface_container_lowest": "#0b0f12",
    "surface_container_low": "#181c20",
    "surface_container": "#1c2024",
    "surface_container_high": "#272a2e",
    "surface_container_highest": "#313539",
    "on_surface": "#e0e3e8",
    "on_surface_variant": "#c1c7ce",
    "outline": "#8c9198",
    "outline_variant": "#42474d",
    "primary": "#98ccf9",
    "primary_container": "#034b71",
    "on_primary": "#003350",
    "on_primary_container": "#cbe6ff",
    "secondary": "#b8c8d9",
    "secondary_container": "#394856",
    "tertiary": "#d0bfe7",
    "error": "#ffb4ab",
    "error_container": "#93000a",
    "on_error_container": "#ffdad6",
}

_PRESET_OVERRIDES: Dict[str, Dict[str, str]] = {
    "matcha-paper": {
        "surface_container_low": "#f6f3e6", "surface_container": "#f6f3e6", "on_surface": "#273626",
        "primary": "#36613c", "outline_variant": "#50724b",
    },
    "claude-warm": {
        "surface_container_lowest": "#12100e",
        "surface_container_low": "#1b1917",
        "surface_container": "#23201d",
        "surface_container_high": "#2d2926",
        "surface_container_highest": "#3a3531",
        "on_surface": "#f4efe8",
        "on_surface_variant": "#bfb6ac",
        "outline_variant": "#4b423b",
        "primary": "#d97757",
        "primary_container": "#4a271b",
        "on_primary_container": "#ffdfd3",
        "tertiary": "#e8b482",
    },
    "clawd-hud": {
        "surface_container_lowest": "#090d14",
        "surface_container_low": "#101620",
        "surface_container": "#161e2c",
        "surface_container_high": "#1f293b",
        "surface_container_highest": "#29354a",
        "on_surface": "#e6edf6",
        "on_surface_variant": "#9cb0c9",
        "outline_variant": "#30415c",
        "primary": "#67e8f9",
        "primary_container": "#0e3a4c",
        "on_primary_container": "#cffafe",
        "tertiary": "#c4b5fd",
    },
    "minimal-zen": {
        "surface_container_lowest": "#080a0d",
        "surface_container_low": "#0f1216",
        "surface_container": "#14181e",
        "surface_container_high": "#1d222a",
        "surface_container_highest": "#282e38",
        "on_surface": "#e5e9f0",
        "on_surface_variant": "#9ca3af",
        "outline_variant": "#353c47",
        "primary": "#a5b4fc",
        "primary_container": "#1e2544",
        "on_primary_container": "#e0e7ff",
        "tertiary": "#86efac",
    },
}


def _hex_to_rgb(hex_color: str, fallback: Tuple[int, int, int] = (24, 28, 32)) -> Tuple[int, int, int]:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
        except ValueError:
            pass
    return fallback


def rgba(hex_color: str, alpha: float) -> str:
    r, g, b = _hex_to_rgb(hex_color)
    return f"rgba({r}, {g}, {b}, {max(0.0, min(1.0, alpha)):.2f})"


def _read_hypr_rounding() -> int:
    try:
        if HYPR_GENERAL_LUA_PATH.is_file():
            txt = HYPR_GENERAL_LUA_PATH.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"\brounding\s*=\s*(\d+)", txt)
            if m:
                return max(8, min(24, int(m.group(1))))
    except Exception:
        pass
    return 18


@dataclass
class DesktopTheme:
    name: str
    source: str
    mtime: float
    palette: Dict[str, str]
    rounding: int = 18
    card_alpha: float = 0.74
    bubble_alpha: float = 0.86

    def bubble_colors(self) -> Tuple[Tuple[float, float, float, float], Tuple[float, float, float, float], Tuple[float, float, float, float]]:
        """Return (fill_rgba, border_rgba, text_rgba) for Cairo ToastBubbleWindow."""
        p = self.palette
        sr, sg, sb = [c / 255.0 for c in _hex_to_rgb(p["surface_container"])]
        pr, pg, pb = [c / 255.0 for c in _hex_to_rgb(p["primary"])]
        or_, og, ob = [c / 255.0 for c in _hex_to_rgb(p["outline_variant"])]
        tr, tg, tb = [c / 255.0 for c in _hex_to_rgb(p["on_surface"])]
        mix = 0.55 if self.name in ("claude-warm", "clawd-hud") else (0.25 if self.name == "minimal-zen" else 0.45)
        fill = (sr, sg, sb, self.bubble_alpha)
        border = (pr * mix + or_ * (1.0 - mix), pg * mix + og * (1.0 - mix), pb * mix + ob * (1.0 - mix), 0.68 if self.name != "minimal-zen" else 0.42)
        text = (tr, tg, tb, 0.96)
        return fill, border, text

    def css_bytes(self) -> bytes:
        p = self.palette
        rad = self.rounding
        rad_sm = max(8, rad - 6)
        ca = self.card_alpha

        surf_lowest = p["surface_container_lowest"]
        surf_low = p["surface_container_low"]
        surf_high = p["surface_container_high"]
        surf_highest = p["surface_container_highest"]
        on_surf = p["on_surface"]
        on_surf_var = p["on_surface_variant"]
        outline_var = p["outline_variant"]
        primary = p["primary"]
        primary_ctr = p["primary_container"]
        on_primary_ctr = p["on_primary_container"]
        error = p["error"]
        error_ctr = p["error_container"]
        on_error_ctr = p["on_error_container"]

        card_border = (
            rgba("#d97757", 0.55) if self.name == "claude-warm"
            else (rgba(primary, 0.48) if self.name == "clawd-hud"
                  else (rgba(outline_var, 0.36) if self.name == "minimal-zen" else rgba(outline_var, 0.65)))
        )

        css = f"""
window.reimu-transparent {{
    background-color: transparent;
}}

.chat-card-clawd {{
    background-color: {rgba(surf_low, ca)};
    color: {on_surf};
    border: 1px solid {card_border};
    border-radius: {rad}px;
    padding: 12px 13px;
}}

.chat-card-reimu {{
    background-color: {rgba(surf_low, min(0.90, ca + 0.04))};
    color: {on_surf};
    border: 1px solid rgba(226, 62, 78, 0.58);
    border-radius: {rad}px;
    padding: 12px 13px;
}}

.chat-card-cirno {{
    background-color: {rgba(surf_low, min(0.90, ca + 0.04))};
    color: {on_surf};
    border: 1px solid rgba(66, 190, 255, 0.58);
    border-radius: {rad}px;
    padding: 12px 13px;
}}

.chat-card-marisa {{
    background-color: {rgba(surf_low, min(0.90, ca + 0.04))};
    color: {on_surf};
    border: 1px solid rgba(244, 196, 48, 0.58);
    border-radius: {rad}px;
    padding: 12px 13px;
}}

/* Multi-Session Live HUD Strip (inspired by clawd-on-desk) */
.desk-control {{
    background: {rgba(surf_high, 0.55)};
    color: {on_surf_var};
    border: 1px solid {rgba(outline_var, 0.48)};
    border-radius: {rad_sm}px;
    padding: 3px 10px;
    min-height: 22px;
    font-size: 11.5px;
    font-weight: 600;
    box-shadow: none;
    text-shadow: none;
}}
.desk-control:checked {{
    background: {rgba(primary_ctr, 0.85)};
    color: {on_primary_ctr};
    border-color: {rgba(primary, 0.56)};
}}
.desk-control:hover {{
    border-color: {primary};
}}
.desk-control:disabled {{
    opacity: 0.52;
}}

.session-strip {{
    background-color: {rgba(surf_lowest, 0.42)};
    border: 1px solid {rgba(outline_var, 0.34)};
    border-radius: {rad_sm}px;
    padding: 4px 6px;
}}

.session-pill {{
    background-color: {rgba(surf_high, 0.55)};
    color: {on_surf_var};
    border: 1px solid {rgba(outline_var, 0.36)};
    border-radius: 999px;
    padding: 2px 8px;
    min-height: 20px;
    font-size: 10.6px;
    font-weight: 600;
}}

.session-pill:hover {{
    background-color: {rgba(surf_highest, 0.85)};
    color: {on_surf};
}}

.session-pill-busy {{
    background-color: {rgba(primary_ctr, 0.55)};
    color: {on_primary_ctr};
    border-color: {rgba(primary, 0.52)};
}}

.session-pill-approval {{
    background-color: rgba(244, 182, 60, 0.28);
    color: #ffe8a3;
    border-color: rgba(248, 188, 52, 0.88);
}}

.session-pill-done {{
    background-color: rgba(46, 160, 96, 0.22);
    color: #b4f5cf;
    border-color: rgba(74, 222, 128, 0.45);
}}

.session-pill-error {{
    background-color: {rgba(error_ctr, 0.65)};
    color: {on_error_ctr};
    border-color: {rgba(error, 0.65)};
}}

.speaker-pill {{
    background: {rgba(surf_high, 0.52)};
    color: {on_surf_var};
    border: 1px solid {rgba(outline_var, 0.42)};
    border-radius: {rad_sm}px;
    min-width: 14px;
    padding: 3px 7px;
    font-size: 12px;
    font-weight: 600;
}}

.speaker-pill:hover {{
    background: {rgba(surf_highest, 0.78)};
    color: {on_surf};
}}

.speaker-pill-clawd-active {{
    background: rgba(217, 119, 87, 0.24);
    color: #ffe2d6;
    border-color: rgba(217, 119, 87, 0.78);
}}

.speaker-pill-reimu-active {{
    background: rgba(218, 48, 66, 0.28);
    color: #ffe3e6;
    border-color: rgba(236, 78, 94, 0.80);
}}

.speaker-pill-cirno-active {{
    background: rgba(46, 168, 245, 0.26);
    color: #dff5ff;
    border-color: rgba(84, 204, 255, 0.80);
}}

.speaker-pill-marisa-active {{
    background: rgba(244, 196, 48, 0.22);
    color: #fff6cf;
    border-color: rgba(244, 196, 48, 0.78);
}}

.reimu-status-badge {{
    color: {on_surf_var};
    font-size: 10.6px;
    padding: 2px 9px;
    border-radius: 999px;
    background-color: {rgba(surf_high, 0.60)};
    border: 1px solid {rgba(outline_var, 0.30)};
}}

.reimu-status-ok {{
    color: {on_primary_ctr};
    background-color: {rgba(primary_ctr, 0.52)};
    border-color: {rgba(primary, 0.40)};
}}

.reimu-status-warn {{
    color: #ffe599;
    background-color: rgba(217, 119, 87, 0.26);
    border-color: rgba(217, 119, 87, 0.50);
}}

.reimu-icon-btn {{
    background: {rgba(surf_high, 0.48)};
    color: {on_surf_var};
    border: 1px solid {rgba(outline_var, 0.38)};
    border-radius: {max(6, rad_sm - 2)}px;
    padding: 2px 8px;
    min-height: 24px;
    min-width: 24px;
    font-size: 11.5px;
}}

.reimu-icon-btn:hover {{
    background: {rgba(surf_highest, 0.82)};
    color: {on_surf};
}}

.reimu-chat-scroll {{
    background-color: {rgba(surf_lowest, 0.42)};
    border-radius: {rad_sm}px;
    border: 1px solid {rgba(outline_var, 0.32)};
}}

.msg-user {{
    background-color: {rgba(primary_ctr, 0.48)};
    color: {on_primary_ctr};
    border: 1px solid {rgba(primary, 0.25)};
    border-radius: {rad_sm}px;
    padding: 7px 11px;
    margin: 4px 7px 4px 38px;
    font-size: 13px;
}}

.msg-clawd {{
    background-color: {rgba(surf_high, 0.58)};
    color: {on_surf};
    border-left: 2.5px solid #d97757;
    border-radius: {max(6, rad_sm - 1)}px;
    padding: 7px 11px;
    margin: 4px 16px 4px 7px;
    font-size: 13px;
}}

.msg-reimu {{
    background-color: {rgba(surf_high, 0.58)};
    color: {on_surf};
    border-left: 2.5px solid #e24254;
    border-radius: {max(6, rad_sm - 1)}px;
    padding: 7px 11px;
    margin: 4px 16px 4px 7px;
    font-size: 13px;
}}

.msg-cirno {{
    background-color: {rgba(surf_high, 0.58)};
    color: {on_surf};
    border-left: 2.5px solid #42beff;
    border-radius: {max(6, rad_sm - 1)}px;
    padding: 7px 11px;
    margin: 4px 16px 4px 7px;
    font-size: 13px;
}}

.msg-marisa {{
    background-color: {rgba(surf_high, 0.58)};
    color: {on_surf};
    border-left: 2.5px solid #f4c430;
    border-radius: {max(6, rad_sm - 1)}px;
    padding: 7px 11px;
    margin: 4px 16px 4px 7px;
    font-size: 13px;
}}

.reimu-tool-bar {{
    background-color: {rgba(primary_ctr, 0.34)};
    border: 1px solid {rgba(primary, 0.36)};
    border-radius: {max(6, rad_sm - 2)}px;
    padding: 5px 10px;
    color: {on_primary_ctr};
    font-family: monospace;
    font-size: 11.0px;
}}

.reimu-approval-card {{
    background-color: rgba(44, 30, 12, 0.86);
    border: 1px solid rgba(244, 182, 60, 0.88);
    border-radius: {rad_sm}px;
    padding: 9px 11px;
    color: #fff4d6;
}}

.reimu-approval-cmd {{
    background-color: {rgba(surf_lowest, 0.72)};
    color: #ffe299;
    border-radius: 8px;
    padding: 5px 8px;
    font-family: monospace;
    font-size: 11.3px;
}}

.reimu-btn-approve {{
    background: #2f9e5b;
    color: #ffffff;
    border: none;
    border-radius: 9px;
    padding: 4px 10px;
    font-weight: 600;
    font-size: 11.4px;
}}

.reimu-btn-session {{
    background: #c7861c;
    color: #ffffff;
    border: none;
    border-radius: 9px;
    padding: 4px 10px;
    font-weight: 600;
    font-size: 11.4px;
}}

.reimu-btn-deny {{
    background: {error_ctr};
    color: {on_error_ctr};
    border: 1px solid {rgba(error, 0.45)};
    border-radius: 9px;
    padding: 4px 10px;
    font-weight: 600;
    font-size: 11.4px;
}}

.reimu-input-entry {{
    background: {rgba(surf_lowest, 0.72)};
    color: {on_surf};
    border: 1px solid {rgba(outline_var, 0.52)};
    border-radius: {rad_sm}px;
    padding: 6px 11px;
    font-size: 13px;
}}

.reimu-input-entry:focus {{
    border-color: {primary};
}}

.send-btn-clawd {{
    background: #d97757;
    color: #161311;
    border: none;
    border-radius: {rad_sm}px;
    padding: 6px 15px;
    font-weight: 700;
    font-size: 12.1px;
}}

.send-btn-clawd:hover {{
    background: #e6896b;
}}

.send-btn-reimu {{
    background: #d82b3e;
    color: #ffffff;
    border: none;
    border-radius: {rad_sm}px;
    padding: 6px 15px;
    font-weight: 700;
    font-size: 12.1px;
}}

.send-btn-cirno {{
    background: #2ca9f5;
    color: #081826;
    border: none;
    border-radius: {rad_sm}px;
    padding: 6px 15px;
    font-weight: 700;
    font-size: 12.1px;
}}

.send-btn-marisa {{
    background: #e5b726;
    color: #1c1810;
    border: none;
    border-radius: {rad_sm}px;
    padding: 6px 15px;
    font-weight: 700;
    font-size: 12.1px;
}}

.chat-hint-footer {{
    color: {rgba(on_surf_var, 0.72)};
    font-size: 11px;
}}

.reimu-stop-btn {{
    background: {rgba(error_ctr, 0.85)};
    color: {on_error_ctr};
    border: 1px solid {rgba(error, 0.55)};
    border-radius: {rad_sm}px;
    padding: 6px 12px;
    font-weight: 700;
    font-size: 12px;
}}
"""
        if self.name == "matcha-paper":
            css += Path(__file__).with_name("matcha.css").read_text(encoding="utf-8")
        css += """
.dashboard.matcha .desk-control { background: #e1e9d4; color: #365331; }
.dashboard.matcha .desk-control:hover { background: #cbdab8; }
.dashboard.matcha progressbar progress { background: #447449; border: none; }
.dashboard.matcha progressbar trough { background: #ccd3bf; border: none; }
.dashboard .quota-low { color: #ed895a; font-weight: bold; }
.dashboard.matcha .quota-low { color: #a23e21; }
.dashboard .board-title { font-weight: bold; font-size: 15px; }
.quick-wheel { background: rgba(37, 60, 39, 0.72); border-radius: 136px; }
.quick-wheel button {
    color: #263e27; background: #f7f4e8; border: 2px solid #8baa78;
    border-radius: 37px; min-width: 0; min-height: 0; padding: 0;
    box-shadow: none; text-shadow: none; font: bold 12px monospace;
}
.quick-wheel button.wheel-close { background: #304d33; color: #fffced; font-size: 22px; }
.quick-wheel button:hover, .quick-wheel button:focus { background: #d5edb7; color: #243b25; }
.dashboard .center-text { font-family: monospace; font-size: 12px; }
.dashboard stackswitcher button { transition: none; padding: 4px; min-width: 0; font-size: 12px; }
.dashboard.matcha stackswitcher button:checked { background: #385c39; color: #fffced; }
.dashboard.matcha scale highlight { background: #427049; }
.dashboard.matcha scale value { color: #365331; }
.dashboard.matcha check { background: #faf8ed; border: 1px solid #73886d; border-radius: 4px; }
.dashboard.matcha check:checked { background: #385c39; color: #fffced; }
.dashboard.matcha checkbutton, .dashboard.matcha scale { color: #30482e; }
.dashboard .board-meta { font-size: 12px; }
.dashboard .board-row {
    background: rgba(120,140,128,0.13);
    border: 1px solid rgba(135,150,135,0.35);
    border-radius: 7px; padding: 7px 10px;
    color: inherit; box-shadow: none; text-shadow: none;
}
.dashboard .board-row:hover { background: rgba(120,158,110,0.26); }
.dashboard .board-row.attention { border-left: 3px solid #d97757; }
.dashboard .desk-control { min-height: 27px; }
"""
        return css.encode("utf-8")


def load_desktop_theme(
    theme_name: str = "frosted",
    colors_path: Path = QUICKSHELL_COLORS_PATH,
) -> DesktopTheme:
    name = theme_name if theme_name in UI_THEMES else "frosted"
    palette = dict(DEFAULT_PALETTE)
    source = f"preset:{name}"
    mtime = 0.0

    if name == "frosted" and colors_path.is_file():
        try:
            st = colors_path.stat()
            raw = json.loads(colors_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if isinstance(v, str) and v.startswith("#"):
                        palette[k] = v
                source = str(colors_path)
                mtime = st.st_mtime
        except Exception:
            pass
    elif name in _PRESET_OVERRIDES:
        palette.update(_PRESET_OVERRIDES[name])

    rounding_map = {
        "frosted": _read_hypr_rounding(),
        "claude-warm": 14,
        "clawd-hud": 12,
        "minimal-zen": 16,
        "matcha-paper": 12,
    }
    alpha_map = {
        "frosted": (0.74, 0.86),
        "claude-warm": (0.88, 0.92),
        "clawd-hud": (0.82, 0.88),
        "minimal-zen": (0.64, 0.78),
        "matcha-paper": (0.88, 0.91),
    }
    ca, ba = alpha_map[name]
    return DesktopTheme(
        name=name,
        source=source,
        mtime=mtime,
        palette=palette,
        rounding=rounding_map[name],
        card_alpha=ca,
        bubble_alpha=ba,
    )
