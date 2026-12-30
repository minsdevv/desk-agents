#!/usr/bin/env python3
"""Render a crisp 2x2 high-resolution visual showcase comparing all 4 Desk Agents UI themes.

Uses the real DesktopTheme palettes, real Clawd pixel sprite, and real Cairo thought-bubble
& drawer geometry so the user can visually compare and pick their favorite UI style.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Tuple

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from desk_agents.pixel_sprites import load_pixel_surfaces
from desk_agents.theme import THEME_META, UI_THEMES, DesktopTheme, _hex_to_rgb, load_desktop_theme


def _rgb(h: str) -> Tuple[float, float, float]:
    r, g, b = _hex_to_rgb(h)
    return r / 255.0, g / 255.0, b / 255.0


def _rrect(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    r = max(0.0, min(r, w * 0.5, h * 0.5))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi * 0.5, 0.0)
    cr.arc(x + w - r, y + h - r, r, 0.0, math.pi * 0.5)
    cr.arc(x + r, y + h - r, r, math.pi * 0.5, math.pi)
    cr.arc(x + r, y + r, r, math.pi, math.pi * 1.5)
    cr.close_path()


def _text(
    cr: cairo.Context,
    text: str,
    x: float,
    y: float,
    font: str,
    rgba: Tuple[float, float, float, float],
    max_w: int = -1,
) -> Tuple[int, int]:
    layout = PangoCairo.create_layout(cr)
    layout.set_font_description(Pango.FontDescription(font))
    if max_w > 0:
        layout.set_width(max_w * Pango.SCALE)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
    layout.set_text(text, -1)
    tw, th = layout.get_pixel_size()
    cr.set_source_rgba(*rgba)
    cr.move_to(x, y)
    PangoCairo.show_layout(cr, layout)
    return tw, th


def _draw_backdrop(cr: cairo.Context, x: float, y: float, w: float, h: float, seed: int) -> None:
    """Soft blurred anime-glass desktop wallpaper backdrop simulating Hyprland 3-pass blur."""
    cr.save()
    _rrect(cr, x, y, w, h, 18)
    cr.clip()

    pat = cairo.LinearGradient(x, y, x + w, y + h)
    if seed == 0:
        pat.add_color_stop_rgb(0.0, 0.14, 0.18, 0.28)
        pat.add_color_stop_rgb(0.55, 0.26, 0.20, 0.32)
        pat.add_color_stop_rgb(1.0, 0.12, 0.21, 0.28)
    elif seed == 1:
        pat.add_color_stop_rgb(0.0, 0.18, 0.14, 0.14)
        pat.add_color_stop_rgb(0.55, 0.28, 0.18, 0.15)
        pat.add_color_stop_rgb(1.0, 0.12, 0.11, 0.13)
    elif seed == 2:
        pat.add_color_stop_rgb(0.0, 0.08, 0.13, 0.22)
        pat.add_color_stop_rgb(0.55, 0.12, 0.22, 0.30)
        pat.add_color_stop_rgb(1.0, 0.14, 0.12, 0.26)
    else:
        pat.add_color_stop_rgb(0.0, 0.11, 0.13, 0.18)
        pat.add_color_stop_rgb(0.55, 0.18, 0.18, 0.24)
        pat.add_color_stop_rgb(1.0, 0.09, 0.12, 0.16)
    cr.set_source(pat)
    cr.rectangle(x, y, w, h)
    cr.fill()

    # Soft bokeh orbs behind glass
    for bx, by, br, col in (
        (x + w * 0.22, y + h * 0.28, 120, (0.58, 0.78, 0.98, 0.16)),
        (x + w * 0.76, y + h * 0.65, 145, (0.85, 0.47, 0.34, 0.16)),
        (x + w * 0.55, y + h * 0.22, 95, (0.82, 0.65, 0.95, 0.12)),
    ):
        rg = cairo.RadialGradient(bx, by, 4, bx, by, br)
        rg.add_color_stop_rgba(0.0, *col)
        rg.add_color_stop_rgba(1.0, col[0], col[1], col[2], 0.0)
        cr.set_source(rg)
        cr.arc(bx, by, br, 0, math.tau)
        cr.fill()

    # Subtle simulated terminal text lines behind translucent card
    for row in range(11):
        ly = y + 72 + row * 31
        cr.set_source_rgba(1, 1, 1, 0.05)
        cr.rectangle(x + 28, ly, 160 + ((row * 47) % 180), 6)
        cr.fill()
    cr.restore()

    _rrect(cr, x, y, w, h, 18)
    cr.set_source_rgba(1, 1, 1, 0.10)
    cr.set_line_width(1.0)
    cr.stroke()


def _draw_panel(
    cr: cairo.Context,
    theme: DesktopTheme,
    clawd_surf: cairo.ImageSurface,
    ox: float,
    oy: float,
    pw: float,
    ph: float,
    idx: int,
) -> None:
    _draw_backdrop(cr, ox, oy, pw, ph, idx)

    p = theme.palette
    rad = theme.rounding
    rad_sm = max(8, rad - 6)
    sl_r, sl_g, sl_b = _rgb(p["surface_container_low"])
    sw_r, sw_g, sw_b = _rgb(p["surface_container_lowest"])
    sh_r, sh_g, sh_b = _rgb(p["surface_container_high"])
    pr_r, pr_g, pr_b = _rgb(p["primary"])
    pc_r, pc_g, pc_b = _rgb(p["primary_container"])
    opc_r, opc_g, opc_b = _rgb(p["on_primary_container"])
    ov_r, ov_g, ov_b = _rgb(p["outline_variant"])
    on_r, on_g, on_b = _rgb(p["on_surface"])
    onv_r, onv_g, onv_b = _rgb(p["on_surface_variant"])

    # Panel title banner
    title, subtitle = THEME_META[theme.name]
    _text(cr, f"{idx + 1}. {title}  (`desk-ctl ui {theme.name}`)", ox + 20, oy + 14, "Cantarell Bold 11.5", (0.96, 0.97, 0.99, 0.96))
    _text(cr, subtitle, ox + 20, oy + 36, "Cantarell 9.2", (0.76, 0.80, 0.86, 0.86))

    # --- Chat Drawer Card (left side of panel) ---
    cx, cy, cw, ch = ox + 22, oy + 64, 386, 350
    _rrect(cr, cx, cy, cw, ch, rad)
    cr.set_source_rgba(sl_r, sl_g, sl_b, theme.card_alpha)
    cr.fill_preserve()
    if theme.name == "claude-warm":
        cr.set_source_rgba(0.85, 0.47, 0.34, 0.62)
    elif theme.name == "clawd-hud":
        cr.set_source_rgba(pr_r, pr_g, pr_b, 0.56)
    elif theme.name == "minimal-zen":
        cr.set_source_rgba(ov_r, ov_g, ov_b, 0.38)
    else:
        cr.set_source_rgba(ov_r, ov_g, ov_b, 0.68)
    cr.set_line_width(1.2)
    cr.stroke()

    # Header: Clawd pill + Online badge + action buttons
    hx, hy = cx + 13, cy + 12
    _rrect(cr, hx, hy, 78, 26, rad_sm)
    cr.set_source_rgba(0.85, 0.47, 0.34, 0.24)
    cr.fill_preserve()
    cr.set_source_rgba(0.85, 0.47, 0.34, 0.82)
    cr.set_line_width(1.0)
    cr.stroke()
    _text(cr, "✦ Clawd", hx + 11, hy + 5, "Cantarell Bold 9.5", (1.0, 0.89, 0.84, 0.98))

    _rrect(cr, hx + 86, hy + 2, 102, 22, 11)
    cr.set_source_rgba(pc_r, pc_g, pc_b, 0.56)
    cr.fill_preserve()
    cr.set_source_rgba(pr_r, pr_g, pr_b, 0.42)
    cr.stroke()
    _text(cr, "● Hermes Online", hx + 95, hy + 5, "Cantarell 8.5", (opc_r, opc_g, opc_b, 0.96))

    for bi, sym in enumerate(("＋", "✕")):
        bx = cx + cw - 64 + bi * 28
        _rrect(cr, bx, hy + 1, 24, 24, max(6, rad_sm - 2))
        cr.set_source_rgba(sh_r, sh_g, sh_b, 0.52)
        cr.fill_preserve()
        cr.set_source_rgba(ov_r, ov_g, ov_b, 0.40)
        cr.stroke()
        _text(cr, sym, bx + 7, hy + 4, "Cantarell 9", (onv_r, onv_g, onv_b, 0.92))

    # Multi-Session Live HUD Strip (clawd-on-desk style!)
    sx, sy, sw_box, sh_box = cx + 13, hy + 34, cw - 26, 30
    _rrect(cr, sx, sy, sw_box, sh_box, rad_sm)
    cr.set_source_rgba(sw_r, sw_g, sw_b, 0.46)
    cr.fill_preserve()
    cr.set_source_rgba(ov_r, ov_g, ov_b, 0.34)
    cr.stroke()

    pills = [
        ("⟡ Agy/desk ●", (pc_r, pc_g, pc_b, 0.58), (pr_r, pr_g, pr_b, 0.55), (opc_r, opc_g, opc_b, 0.96)),
        ("◈ Codex ⚠", (0.96, 0.71, 0.24, 0.26), (0.97, 0.74, 0.21, 0.85), (1.0, 0.91, 0.64, 0.98)),
        ("✦ Claude ✓", (0.18, 0.63, 0.38, 0.24), (0.29, 0.87, 0.50, 0.48), (0.71, 0.96, 0.81, 0.96)),
    ]
    px_cur = sx + 6
    for plbl, bg, bd, fg in pills:
        pw_p = 112 if "Agy" in plbl else (92 if "Codex" in plbl else 96)
        _rrect(cr, px_cur, sy + 4, pw_p, 22, 11)
        cr.set_source_rgba(*bg)
        cr.fill_preserve()
        cr.set_source_rgba(*bd)
        cr.set_line_width(1.0)
        cr.stroke()
        _text(cr, plbl, px_cur + 9, sy + 7, "Cantarell Bold 8.4", fg)
        px_cur += pw_p + 6

    # Transcript container
    tx, ty, tw_box, th_box = cx + 13, sy + 38, cw - 26, 192
    _rrect(cr, tx, ty, tw_box, th_box, rad_sm)
    cr.set_source_rgba(sw_r, sw_g, sw_b, 0.42)
    cr.fill_preserve()
    cr.set_source_rgba(ov_r, ov_g, ov_b, 0.32)
    cr.stroke()

    # Clawd message
    _rrect(cr, tx + 10, ty + 10, tw_box - 34, 48, max(6, rad_sm - 1))
    cr.set_source_rgba(sh_r, sh_g, sh_b, 0.62)
    cr.fill()
    cr.set_source_rgba(0.85, 0.47, 0.34, 0.95)
    cr.rectangle(tx + 10, ty + 13, 3, 42)
    cr.fill()
    _text(cr, "Ready. Ask me to inspect code, run commands, or monitor your active CLI agents.", tx + 21, ty + 17, "Cantarell 9.2", (on_r, on_g, on_b, 0.95), max_w=int(tw_box - 54))

    # User message
    _rrect(cr, tx + 72, ty + 68, tw_box - 82, 32, rad_sm)
    cr.set_source_rgba(pc_r, pc_g, pc_b, 0.50)
    cr.fill_preserve()
    cr.set_source_rgba(pr_r, pr_g, pr_b, 0.28)
    cr.stroke()
    _text(cr, "Check failing tests in desk-agents", tx + 83, ty + 76, "Cantarell 9.2", (opc_r, opc_g, opc_b, 0.96))

    # Clawd reply + tool bar
    _rrect(cr, tx + 10, ty + 110, tw_box - 34, 42, max(6, rad_sm - 1))
    cr.set_source_rgba(sh_r, sh_g, sh_b, 0.62)
    cr.fill()
    cr.set_source_rgba(0.85, 0.47, 0.34, 0.95)
    cr.rectangle(tx + 10, ty + 113, 3, 36)
    cr.fill()
    _text(cr, "All 12 tests passed in 0.8s. Zero warnings in desk-agents-ui.service.", tx + 21, ty + 116, "Cantarell 9.2", (on_r, on_g, on_b, 0.95), max_w=int(tw_box - 54))

    _rrect(cr, tx + 10, ty + 160, tw_box - 20, 22, max(6, rad_sm - 2))
    cr.set_source_rgba(pc_r, pc_g, pc_b, 0.35)
    cr.fill_preserve()
    cr.set_source_rgba(pr_r, pr_g, pr_b, 0.36)
    cr.stroke()
    _text(cr, "⚙ Clawd running: pytest -q", tx + 18, ty + 163, "Monospace 8.3", (opc_r, opc_g, opc_b, 0.95))

    # Input row
    iy = ty + th_box + 9
    _rrect(cr, cx + 13, iy, cw - 92, 30, rad_sm)
    cr.set_source_rgba(sw_r, sw_g, sw_b, 0.58)
    cr.fill_preserve()
    cr.set_source_rgba(pr_r, pr_g, pr_b, 0.62)
    cr.stroke()
    _text(cr, "Ask Clawd or run a command...", cx + 24, iy + 7, "Cantarell 9.0", (onv_r, onv_g, onv_b, 0.65))

    _rrect(cr, cx + cw - 72, iy, 59, 30, rad_sm)
    cr.set_source_rgb(0.851, 0.467, 0.341)
    cr.fill()
    _text(cr, "Send", cx + cw - 57, iy + 7, "Cantarell Bold 9.3", (0.09, 0.08, 0.07, 1.0))

    _text(cr, "Enter send · Esc hide · SUPER+R · 3 agents · 14 runs", cx + 15, iy + 36, "Cantarell 8.0", (onv_r, onv_g, onv_b, 0.72))

    # --- Right side of panel: Clawd + Decoupled Thought Bubble ---
    bx, by, bw, bh = ox + 422, oy + 180, 178, 34
    fill_rgba, border_rgba, text_rgba = theme.bubble_colors()
    _rrect(cr, bx, by, bw, bh, 15)
    cr.set_source_rgba(*fill_rgba)
    cr.fill_preserve()
    cr.set_source_rgba(*border_rgba)
    cr.set_line_width(1.1)
    cr.stroke()

    # Glass specular sheen on thought bubble
    _rrect(cr, bx + 1, by + 1, bw - 2, bh * 0.45, 14)
    cr.set_source_rgba(1, 1, 1, 0.05)
    cr.fill()

    # Glowing status dot + clean text
    cr.new_sub_path()
    cr.arc(bx + 14, by + bh * 0.5, 5.2, 0, math.tau)
    cr.set_source_rgba(0.85, 0.47, 0.34, 0.25)
    cr.fill()
    cr.new_sub_path()
    cr.arc(bx + 14, by + bh * 0.5, 3.0, 0, math.tau)
    cr.set_source_rgba(0.85, 0.47, 0.34, 0.96)
    cr.fill()
    _text(cr, "⟡ Agy · running pytest", bx + 24, by + 9, "Cantarell 8.8", text_rgba)

    # Floating thought dots trailing down to Clawd
    for dx, dy, dr in ((bx + bw * 0.54, by + bh + 6.5, 4.0), (bx + bw * 0.57, by + bh + 14.5, 2.3)):
        cr.new_sub_path()
        cr.arc(dx, dy, dr, 0, math.tau)
        cr.set_source_rgba(*fill_rgba)
        cr.fill_preserve()
        cr.set_source_rgba(*border_rgba)
        cr.set_line_width(1.0)
        cr.stroke()

    # Real Clawd pixel sprite + soft ground shadow
    clawd_x = ox + 462
    clawd_y = oy + 240
    cr.save()
    cr.translate(clawd_x + 48, clawd_y + 84)
    cr.scale(1.0, 0.28)
    sg = cairo.RadialGradient(0, 0, 2, 0, 0, 42)
    sg.add_color_stop_rgba(0, 0, 0, 0, 0.42)
    sg.add_color_stop_rgba(1, 0, 0, 0, 0.0)
    cr.set_source(sg)
    cr.arc(0, 0, 42, 0, math.tau)
    cr.fill()
    cr.restore()

    sw_s, sh_s = clawd_surf.get_width(), clawd_surf.get_height()
    scale = 96.0 / max(sw_s, 1)
    cr.save()
    cr.translate(clawd_x, clawd_y)
    cr.scale(scale, scale)
    cr.set_source_surface(clawd_surf, 0, 0)
    cr.get_source().set_filter(cairo.FILTER_NEAREST)
    cr.paint()
    cr.restore()

    # Speech bubble demo underneath Clawd
    sby = oy + 345
    _rrect(cr, bx + 12, sby, bw - 20, 32, 14)
    cr.set_source_rgba(*fill_rgba)
    cr.fill_preserve()
    cr.set_source_rgba(*border_rgba)
    cr.set_line_width(1.1)
    cr.stroke()
    # Upward curved speech tail pointing to Clawd
    tx_t = bx + bw * 0.52
    cr.move_to(tx_t - 6, sby + 0.5)
    cr.curve_to(tx_t - 2, sby - 4.5, tx_t + 0.5, sby - 7.5, tx_t + 2.5, sby - 9.5)
    cr.curve_to(tx_t + 3.2, sby - 5.5, tx_t + 4.5, sby - 2.5, tx_t + 6.5, sby + 0.5)
    cr.close_path()
    cr.set_source_rgba(*fill_rgba)
    cr.fill_preserve()
    cr.set_source_rgba(*border_rgba)
    cr.stroke()

    cr.new_sub_path()
    cr.arc(bx + 26, sby + 16, 3.0, 0, math.tau)
    cr.set_source_rgba(0.49, 0.88, 0.66, 0.96)
    cr.fill()
    _text(cr, "✦ Claude · done!", bx + 36, sby + 8, "Cantarell 8.8", text_rgba)


def main() -> int:
    out_paths = [
        ROOT / "assets" / "ui_styles_preview.png",
    ]
    W, H = 1280, 920
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    cr = cairo.Context(surf)

    # Dark canvas frame
    cr.set_source_rgb(0.055, 0.067, 0.082)
    cr.rectangle(0, 0, W, H)
    cr.fill()

    _text(
        cr,
        "✦ Desk Agents — UI Theme Showcase (Switch live via: desk-ctl ui <name>)",
        24,
        14,
        "Cantarell Bold 14",
        (0.95, 0.96, 0.98, 0.98),
    )

    clawd_surf = load_pixel_surfaces("clawd")["idle"]
    pw, ph = 612, 424
    coords = [(20, 50), (648, 50), (20, 484), (648, 484)]
    for idx, tname in enumerate(UI_THEMES[:len(coords)]):
        theme = load_desktop_theme(tname)
        ox, oy = coords[idx]
        _draw_panel(cr, theme, clawd_surf, ox, oy, pw, ph, idx)

    for p in out_paths:
        p.parent.mkdir(parents=True, exist_ok=True)
        surf.write_to_png(str(p))
        print("Wrote:", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
