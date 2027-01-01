"""Interactive 2D Shimeji-style Multi-Character Desktop Agent (Reimu + Cirno) on Hyprland Wayland.

Pure GTK3 + GtkLayerShell + Cairo (zero OpenGL / WebKit / Electron):
  - Super lightweight (~55-80 MB RAM total for BOTH characters, ~2-4% idle CPU)
  - Direct interactivity: headpatting, poking, drag & gravity toss, autonomous roaming,
    live Reimu <-> Cirno proximity banter & danmaku, and shared Hermes Agent chat + approvals.
"""

from __future__ import annotations

import logging
import math
import random
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
gi.require_version("PangoCairo", "1.0")

from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, GtkLayerShell, Pango, PangoCairo

from desk_agents.animations import AgentMood
from desk_agents.sizing import normalize_scale
from desk_agents.characters import BANTER_SCRIPTS, CHARACTERS, CharacterSpec
from desk_agents.context_menu import build_menu
from desk_agents.quick import HOLD_MS
from desk_agents.companion_tools import CompanionTools, personality_line
from desk_agents.config import OverlayState, load_hermes_config, load_overlay_state, save_overlay_state
from desk_agents.hermes_client import HermesClient, HermesEvent
from desk_agents.hypr_ipc import (
    HyprEventListener,
    find_agent_window_address,
    focus_window,
    get_cursor_pos,
    get_monitor_size,
)
from desk_agents.ipc import IpcServer
from desk_agents.window_walk import Ledge, WindowWalk
from desk_agents.physics import CompanionPhysics, DragVelocityTracker
from desk_agents.roam_brain import (
    TOP_BAR_SAFE_Y,
    CandidateSpot,
    RoamBrain,
    ScreenSnapshot,
    capture_screen_snapshot,
    compute_perimeter_control,
    content_overlap_ratio,
    is_blocking_content,
)
from desk_agents.sessions import AgentSession, MultiSessionTracker
from desk_agents.sprite_engine import SpriteCompanionEngine
from desk_agents.theme import (
    QUICKSHELL_COLORS_PATH,
    THEME_META,
    UI_THEMES,
    DesktopTheme,
    load_desktop_theme,
)

logger = logging.getLogger("desk_agents.ui_2d")

_HOOK_SOURCE_LABELS: Dict[str, str] = {
    "claude": "✦ Claude",
    "codex": "◈ Codex",
    "antigravity": "⟡ Antigravity",
    "opencode": "⬡ OpenCode",
    "hermes": "☿ Hermes",
    "shell": "❯ Shell",
    "cli": "❯ CLI",
}

_TOOL_FRIENDLY_NAMES: Dict[str, str] = {
    "run_command": "running cmd",
    "bash": "running cmd",
    "terminal": "running cmd",
    "read_file": "reading",
    "read": "reading",
    "edit_file": "editing",
    "edit": "editing",
    "write_file": "writing",
    "write": "writing",
    "apply_patch": "patching",
    "search_web": "web search",
    "web_search": "web search",
    "grep": "searching",
    "glob": "scanning",
}


def format_hook_detail(raw: str) -> str:
    """Turn raw CLI hook detail (e.g. 'run_command: echo \"===...') into clean compact English."""
    s = (raw or "").strip()
    if not s:
        return ""
    if ":" in s:
        head, tail = s.split(":", 1)
        head_k = head.strip().lower()
        tail_s = tail.strip()
        if head_k in ("run_command", "bash", "terminal"):
            tok = tail_s.split()[0].strip("\"'`") if tail_s.split() else ""
            if (
                tok
                and len(tok) <= 14
                and tok.replace("-", "").replace("_", "").replace(".", "").isalnum()
                and tok not in ("echo", "cd", "for", "if", "test", "cat", "ls")
            ):
                return f"running {tok}"
            return "running cmd"
        friendly = _TOOL_FRIENDLY_NAMES.get(head_k, head.strip())
        if tail_s and len(tail_s) <= 22 and "\n" not in tail_s and '"' not in tail_s:
            return f"{friendly} {tail_s}"
        return friendly
    low = s.lower()
    if low in _TOOL_FRIENDLY_NAMES:
        return _TOOL_FRIENDLY_NAMES[low]
    return s[:26]


def _rounded_rect_path(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    r = max(0.0, min(r, w * 0.5, h * 0.5))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi * 0.5, 0.0)
    cr.arc(x + w - r, y + h - r, r, 0.0, math.pi * 0.5)
    cr.arc(x + r, y + h - r, r, math.pi * 0.5, math.pi)
    cr.arc(x + r, y + r, r, math.pi, math.pi * 1.5)
    cr.close_path()


class ToastBubbleWindow:
    """Decoupled, 100% click-through Cairo thought & speech bubble synced to dotfiles theme.

    Lives in its own lightweight Wayland layer window so Clawd's sprite window NEVER
    resizes or jumps sideways when thoughts/speech appear or change length.
    """

    def __init__(self, app: "ReimuCirno2DApp", spec: CharacterSpec) -> None:
        self.app = app
        self.spec = spec
        self.text: str = ""
        self.notice = ""
        self.notice_source = 0
        self.urgent = False
        self.style: str = "thought"  # "thought" (floating dots) or "speech" (curved tail)
        self.approval: bool = False
        self.accent_rgb: Tuple[float, float, float] = spec.accent_rgb
        self.flipped: bool = False  # True = opens below companion (tail/dots point UP)
        self.tail_x: float = 80.0
        self.w: int = 160
        self.h: int = 48
        self._last_mr: int = -1
        self._last_mb: int = -1

        self.win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.win.set_title(f"{spec.name} Bubble")
        self.win.set_decorated(False)
        self.win.set_resizable(False)
        _apply_transparent(self.win)
        _init_layer(
            self.win,
            namespace=f"desk-agents-toast-{spec.id}",
            layer=GtkLayerShell.Layer.TOP,
            kbd=GtkLayerShell.KeyboardMode.NONE,
        )
        self.canvas = Gtk.DrawingArea()
        self.canvas.connect("draw", self._on_draw)
        self.win.add(self.canvas)
        self.win.connect("realize", lambda *_: self._set_click_through())
        self.win.connect("size-allocate", lambda *_: self._set_click_through())

    def _set_click_through(self) -> None:
        if self.win.get_realized():
            try:
                self.win.input_shape_combine_region(cairo.Region())
            except Exception:
                pass

    def _paper_layout(self, cr, text, width):
        layout = PangoCairo.create_layout(cr)
        layout.set_font_description(Pango.FontDescription("CaskaydiaCove Nerd Font Mono 10"))
        layout.set_width(width * Pango.SCALE)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_height(-4)
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_text(text, -1)
        return layout

    def _measure(self, text: str) -> Tuple[int, int]:
        """Measure compact rounded pill dimensions for Pango text."""
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)
        cr = cairo.Context(surf)
        if self.app._theme.name == "matcha-paper" and not self.approval:
            tw, th = self._paper_layout(cr, text, 224).get_pixel_size()
            return max(150, tw + 36), th + 56
        layout = PangoCairo.create_layout(cr)
        layout.set_font_description(Pango.FontDescription("Cantarell 9.5"))
        layout.set_width(218 * Pango.SCALE)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_text(text, -1)
        tw, th = layout.get_pixel_size()
        # Pill padding: left accent dot (16px) + text + right pad (14px), plus 14px tail/dots band
        bw = max(76, min(252, tw + 34))
        bh = max(32, min(72, th + 16)) + 15
        return bw, bh

    def set_content(
        self,
        text: str,
        style: str = "thought",
        approval: bool = False,
        accent_rgb: Optional[Tuple[float, float, float]] = None,
    ) -> None:
        self.text = text.strip()
        self.style = style if style in ("thought", "speech") else "thought"
        self.approval = approval
        self.accent_rgb = accent_rgb if accent_rgb is not None else self.spec.accent_rgb
        nw, nh = self._measure(self.text) if self.text else (0, 0)
        if self.notice:
            nw = max(nw, 270)
            nh += 56
        if nw != self.w or nh != self.h:
            self.w, self.h = nw, nh
            self.canvas.set_size_request(nw, nh)
            self.win.resize(nw, nh)
        self.canvas.queue_draw()

    def alert(self, comp, title, body, urgent=False):
        if self.notice_source:
            if self.urgent and not urgent:
                return
            GLib.source_remove(self.notice_source)
        self.urgent = urgent
        self.notice = title + "\n" + " ".join(body.split())
        self.set_content(self.text if self.is_visible() else "", self.style, self.approval, self.accent_rgb)
        self.show_near(comp)
        self.notice_source = GLib.timeout_add(9000 if urgent else 6500, self.clear_alert, comp)

    def clear_alert(self, comp):
        self.notice_source = 0
        self.notice = ""
        if self.text and self.is_visible():
            self.set_content(self.text, self.style, self.approval, self.accent_rgb)
            self.reposition_near(comp)
        else:
            self.hide()
        return False

    def reposition_near(self, comp: "CompanionWindow", force: bool = False) -> None:
        max_w, max_h = self.app.monitor_size()
        # Center bubble horizontally over companion, clamped cleanly inside monitor edges!
        char_center_mr = comp.margin_right + comp.w * 0.5
        mr = max(10.0, min(float(max_w - self.w - 10), char_center_mr - self.w * 0.5))

        # Anchor bubble cleanly above companion's head WITH clearance for -16px working hops & crown sparkles!
        _vl, vis_t, _vr, vis_b = comp.engine.visual_bounds()
        was_flipped = self.flipped
        above_mb = comp.margin_bottom + (comp.h - vis_t) + 24.0
        if above_mb + self.h <= max_h - TOP_BAR_SAFE_Y - 4:
            mb = above_mb
            self.flipped = False
        else:
            mb = max(10.0, comp.margin_bottom + (comp.h - vis_b) - self.h - 6.0)
            self.flipped = True

        # Exact tail_x in bubble-local coordinates pointing right at companion's head!
        bubble_left_x = (max_w - mr) - self.w
        char_center_x = max_w - char_center_mr
        new_tail_x = max(20.0, min(float(self.w - 20), char_center_x - bubble_left_x))
        tail_changed = abs(new_tail_x - self.tail_x) > 1.5
        self.tail_x = new_tail_x

        mr_i, mb_i = int(round(mr)), int(round(mb))
        if force or mr_i != self._last_mr:
            GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.RIGHT, mr_i)
            self._last_mr = mr_i
        if force or mb_i != self._last_mb:
            GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.BOTTOM, mb_i)
            self._last_mb = mb_i
        if tail_changed or force or was_flipped != self.flipped:
            self.canvas.queue_draw()

    def show_near(self, comp: "CompanionWindow") -> None:
        self.reposition_near(comp, force=True)
        if not self.win.get_visible():
            self.win.show_all()
        self.canvas.queue_draw()

    def hide(self) -> None:
        if self.win.get_visible():
            self.win.hide()

    def is_visible(self) -> bool:
        return bool(self.win.get_visible())

    def _on_draw(self, widget: Gtk.DrawingArea, cr: cairo.Context) -> bool:
        alloc = widget.get_allocation()
        extra = 56 if self.notice else 0
        self.draw(cr, alloc.width, alloc.height - extra)
        if self.notice:
            y = alloc.height - extra + 3
            _rounded_rect_path(cr, 2, y, alloc.width-4, 51, 8)
            cr.set_source_rgba(*( (0.49, 0.24, 0.11) if self.urgent else (0.16, 0.28, 0.18) ), 0.97)
            cr.fill()
            for n, line in enumerate(self.notice.split("\n", 1)):
                layout = PangoCairo.create_layout(cr)
                layout.set_font_description(Pango.FontDescription("Monospace Bold 10" if not n else "Monospace 9"))
                layout.set_width((alloc.width-26)*Pango.SCALE)
                layout.set_ellipsize(Pango.EllipsizeMode.END)
                layout.set_text(line, -1)
                cr.move_to(13, y + 6 + 21*n)
                cr.set_source_rgb(0.99, 0.97, 0.88)
                PangoCairo.show_layout(cr, layout)
        return False

    def draw(self, cr: cairo.Context, w: int, h: int) -> None:
        cr.save()
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.restore()

        if not self.text or w < 24 or h < 24:
            return

        ar, ag, ab = self.accent_rgb

        paper = self.app._theme.name == "matcha-paper" and not self.approval
        tail_band = 15.0
        px = 2.0
        pw = max(20.0, w - 4.0)
        ph = max(20.0, h - tail_band - 2.0)
        py = (tail_band + 1.0) if self.flipped else 1.5
        rad = min(15.0, ph * 0.48)

        if self.approval:
            fill_rgba = (0.20, 0.14, 0.05, 0.92)
            border_rgba = (0.97, 0.74, 0.21, 0.90)
            text_rgba = (1.0, 0.96, 0.85, 0.98)
            ar, ag, ab = (0.97, 0.74, 0.21)
        else:
            fill_rgba, border_rgba, text_rgba = self.app._theme.bubble_colors()

        if paper:
            rad = 7
            if not self.flipped:
                py += 10
            ph -= 10
            border_rgba = (0.21, 0.38, 0.24, 0.95)

        # 1. Soft drop glow behind pill
        cr.save()
        _rounded_rect_path(cr, px, py + 1.5, pw, ph, rad)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.26)
        cr.fill()

        # 2. Main translucent frosted pill
        _rounded_rect_path(cr, px, py, pw, ph, rad)
        cr.set_source_rgba(*fill_rgba)
        cr.fill_preserve()
        cr.set_line_width(1.1)
        cr.set_source_rgba(*border_rgba)
        cr.stroke()

        # 3. Subtle top glass specular rim
        cr.save()
        _rounded_rect_path(cr, px + 1.0, py + 1.0, pw - 2.0, ph * 0.46, max(4.0, rad - 1.0))
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.045)
        cr.fill()
        cr.restore()

        # 4. Thought dots (○ •) OR smooth speech pointer pointing directly at companion!
        tx = max(px + rad, min(px + pw - rad, self.tail_x))
        if self.style == "thought":
            if not self.flipped:
                dots = ((tx - 2.0, py + ph + 4.8, 3.8), (tx + 3.0, py + ph + 11.2, 2.2))
            else:
                dots = ((tx - 2.0, py - 4.8, 3.8), (tx + 3.0, py - 11.2, 2.2))
            for dx, dy, dr in dots:
                cr.new_sub_path()
                cr.arc(dx, dy, dr, 0, math.tau)
                cr.set_source_rgba(*fill_rgba)
                cr.fill_preserve()
                cr.set_line_width(1.0)
                cr.set_source_rgba(*border_rgba)
                cr.stroke()
        else:
            if not self.flipped:
                by = py + ph - 0.5
                cr.move_to(tx - 6.0, by)
                cr.curve_to(tx - 2.0, by + 4.5, tx + 0.5, by + 7.5, tx + 2.5, by + 9.5)
                cr.curve_to(tx + 3.2, by + 5.5, tx + 4.5, by + 2.5, tx + 6.5, by)
            else:
                by = py + 0.5
                cr.move_to(tx - 6.0, by)
                cr.curve_to(tx - 2.0, by - 4.5, tx + 0.5, by - 7.5, tx + 2.5, by - 9.5)
                cr.curve_to(tx + 3.2, by - 5.5, tx + 4.5, by - 2.5, tx + 6.5, by)
            cr.close_path()
            cr.set_source_rgba(*fill_rgba)
            cr.fill_preserve()
            cr.set_line_width(1.0)
            cr.set_source_rgba(*border_rgba)
            cr.stroke()

        if paper:
            title = PangoCairo.create_layout(cr)
            title.set_font_description(Pango.FontDescription("CaskaydiaCove Nerd Font Mono Bold 10"))
            title.set_text(f"✳ {self.spec.name}", -1)
            tw, th = title.get_pixel_size()
            title_y = (py + ph if self.flipped else py) - 9
            _rounded_rect_path(cr, px + 12, title_y, tw + 10, th + 1, 3)
            cr.set_source_rgb(0.965, 0.953, 0.902)
            cr.fill()
            cr.set_source_rgba(*border_rgba)
            cr.move_to(px + 17, title_y)
            PangoCairo.show_layout(cr, title)
            layout = self._paper_layout(cr, self.text, w - 36)
            cr.move_to(18, py + (8 if self.flipped else 14))
            cr.set_source_rgba(*text_rgba)
            PangoCairo.show_layout(cr, layout)
            cr.restore()
            return

        # 5. Subtle glowing status dot on the left inside the pill
        dot_x = px + 11.5
        dot_y = py + ph * 0.5
        cr.new_sub_path()
        cr.arc(dot_x, dot_y, 5.2, 0, math.tau)
        cr.set_source_rgba(ar, ag, ab, 0.22)
        cr.fill()
        cr.new_sub_path()
        cr.arc(dot_x, dot_y, 3.0, 0, math.tau)
        cr.set_source_rgba(ar, ag, ab, 0.95)
        cr.fill()

        # 6. Crisp Pango text
        layout = PangoCairo.create_layout(cr)
        layout.set_font_description(Pango.FontDescription("Cantarell 9.5"))
        layout.set_width(int(max(40, pw - 28)) * Pango.SCALE)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_text(self.text, -1)
        _tw, th = layout.get_pixel_size()
        cr.set_source_rgba(*text_rgba)
        cr.move_to(px + 20.5, py + (ph - th) * 0.5)
        PangoCairo.show_layout(cr, layout)
        cr.restore()


def _run_once(fn, *args) -> None:
    """Schedule *fn* on the GTK main thread exactly once (always returns False so GLib never spins)."""
    def _wrapper() -> bool:
        fn(*args)
        return False

    GLib.idle_add(_wrapper)


def _apply_transparent(win: Gtk.Window) -> None:
    screen = win.get_screen()
    visual = screen.get_rgba_visual()
    if visual is not None and screen.is_composited():
        win.set_visual(visual)
    win.set_app_paintable(True)
    win.get_style_context().add_class("reimu-transparent")


def _init_layer(
    win: Gtk.Window,
    namespace: str,
    layer: GtkLayerShell.Layer,
    kbd: GtkLayerShell.KeyboardMode,
) -> None:
    GtkLayerShell.init_for_window(win)
    GtkLayerShell.set_namespace(win, namespace)
    GtkLayerShell.set_layer(win, layer)
    GtkLayerShell.set_keyboard_mode(win, kbd)
    GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.RIGHT, True)
    GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.BOTTOM, True)
    GtkLayerShell.set_exclusive_zone(win, -1)


class CompanionWindow:
    """One interactive 2D/Pixel Shimeji character window (Reimu, Cirno, Clawd, Marisa, YinYang)."""

    def __init__(self, app: "ReimuCirno2DApp", spec: CharacterSpec) -> None:
        self.app = app
        self.spec = spec
        initial_style = "pixel" if app.state.mode == "pixel" else app.state.char_styles.get(spec.id, "2d")
        self.w, self.h = self._dims_for(initial_style, app.state.display_scale())
        self.engine = SpriteCompanionEngine(spec, canvas_w=self.w, canvas_h=self.h, style=initial_style)
        # Re-sync dimensions in case character fell back to pixel (e.g. clawd/marisa/yinyang)
        self.w, self.h = self._dims_for(self.engine.style, app.state.display_scale())
        self.engine.set_canvas_size(self.w, self.h)
        self.engine.roam_enabled = app.state.roam_enabled
        self.engine.roam_area = app.state.roam_area
        self.engine.pinned = app.state.pinned
        if spec.id == "clawd":
            self.engine.doze_after_seconds = math.inf
        self.engine.gravity_mode = app.state.gravity_enabled
        self.engine.base_opacity = app.state.sprite_opacity
        self.engine._cur_opacity = app.state.sprite_opacity

        self.physics = CompanionPhysics()
        self._drag_vel = DragVelocityTracker()

        pos = app.state.positions.get(spec.id, {"margin_right": 28, "margin_bottom": 18})
        self.margin_right: float = float(pos.get("margin_right", 28))
        self.margin_bottom: float = float(pos.get("margin_bottom", 18))

        self._pressed_at = 0.0
        self._window_resume = 0.0
        self._right_hold = 0
        self._pointer_down: bool = False
        self._dragging: bool = False
        self._drag_start_cursor: Optional[Tuple[int, int]] = None
        self._drag_start_local = (0.0, 0.0)
        self._drag_start_margins = (self.margin_right, self.margin_bottom)
        self._last_cursor_x: float = 0.0
        self._drag_last_apply_ts: float = 0.0
        self._toast_hide_id: int = 0
        self._last_applied_mr: int = -1
        self._last_applied_mb: int = -1
        self._last_dodge_at: float = 0.0
        # Track last AI-chosen spot for online learning feedback!
        self._ai_spot: Optional[CandidateSpot] = None
        self._ai_spot_time: float = 0.0
        self._ai_spot_rewarded: bool = False

        # Strictly fixed-size transparent sprite layer (NEVER resizes on toast -> ZERO jumping!)
        self.win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.win.set_title(f"{spec.name} 2D Companion")
        self.win.set_decorated(False)
        self.win.set_resizable(False)
        _apply_transparent(self.win)
        _init_layer(
            self.win,
            namespace=f"desk-agents-2d-{spec.id}",
            layer=GtkLayerShell.Layer.TOP,
            kbd=GtkLayerShell.KeyboardMode.NONE,
        )

        # Transparent 2D Cairo canvas (sole child -> exact fixed size!)
        self.canvas = Gtk.DrawingArea()
        self.canvas.set_size_request(self.w, self.h)
        self.canvas.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.ENTER_NOTIFY_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        self.canvas.connect("draw", self._on_draw)
        self.canvas.connect("button-press-event", self._on_press)
        self.canvas.connect("button-release-event", self._on_release)
        self.canvas.connect("motion-notify-event", self._on_motion)
        self.canvas.connect("enter-notify-event", self._on_enter)
        self.canvas.connect("leave-notify-event", self._on_leave)
        self.win.connect("realize", lambda *_: self.update_input_region())
        self.win.add(self.canvas)

        # Decoupled, 100% click-through floating thought/speech bubble window
        self.toast_win = ToastBubbleWindow(app, spec)
        self.picture = None
        self.load_picture(app.state.pictures.get(spec.id))

        self.apply_margins()

    def load_picture(self, path):
        if not path:
            self.picture = None
        else:
            try:
                image = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 512, 512, True)
                self.picture = image.apply_embedded_orientation()
            except (GLib.Error, ValueError, TypeError):
                return False
        self.canvas.queue_draw()
        return True

    def choose_picture(self, reset=False):
        if reset:
            self.load_picture(None)
            self.app.state.pictures.pop(self.spec.id, None)
        else:
            dialog = Gtk.FileChooserNative.new("Choose agent image", None,
                                              Gtk.FileChooserAction.OPEN, "Select", "Cancel")
            images = Gtk.FileFilter()
            images.set_name("PNG / JPEG")
            images.add_mime_type("image/png")
            images.add_mime_type("image/jpeg")
            dialog.add_filter(images)
            path = dialog.get_filename() if dialog.run() == Gtk.ResponseType.ACCEPT else None
            dialog.destroy()
            if not path:
                return
            if not self.load_picture(path):
                self.show_toast("Unable to load that image.")
                return
            self.app.state.pictures[self.spec.id] = path
        save_overlay_state(self.app.state)

    def update_input_region(self) -> None:
        """Carve tight click-through input region around visible sprite silhouette only."""
        if not self.win.get_realized():
            return
        try:
            hx, hy, hw, hh = self.engine.sprite_hitbox(pad=2 if self.engine.window_walk else 10)
            reg = cairo.Region(cairo.RectangleInt(hx, hy, hw, hh))
            self.win.input_shape_combine_region(reg)
        except Exception:
            pass

    @staticmethod
    def _dims_for(style: str, scale: float) -> tuple[int, int]:
        # Generous transparent jump/squish/tilt headroom around sprite so limbs NEVER clip!
        base_w, base_h = (160, 152) if style == "pixel" else (268, 280)
        s = normalize_scale(scale)
        return max(72, int(round(base_w * s))), max(68, int(round(base_h * s)))

    def apply_style_and_scale(self, style: str, scale: float) -> str:
        # Keep the visible bottom centre anchored even as transparent padding changes.
        l, _, r, b = self.engine.visual_bounds()
        anchor_x = self.margin_right + self.w - (l+r)/2
        anchor_y = self.margin_bottom + self.h - b
        actual = style if style == self.engine.style else self.engine.set_style(style)
        self.w, self.h = self._dims_for(actual, scale)
        self.engine.set_canvas_size(self.w, self.h)
        l, _, r, b = self.engine.visual_bounds()
        self.margin_right = anchor_x - self.w + (l+r)/2
        self.margin_bottom = anchor_y - self.h + b
        self.engine.cancel_waypoint()
        self.canvas.set_size_request(self.w, self.h)
        self.win.resize(self.w, self.h)
        self.update_input_region()
        self.apply_margins(force=True)
        self.canvas.queue_draw()
        return actual

    def margin_limits(self, top_pad: float = 4.0, edge_pad: float = 4.0) -> Tuple[float, float, float, float]:
        """Compute (min_mr, max_mr, min_mb, max_mb) from visible silhouette so full screen & top area are reachable."""
        max_w, max_h = self.app.monitor_size()
        vl, vt, vr, vb = self.engine.visual_bounds()
        min_mr = edge_pad - float(self.w - vr)
        max_mr = float(max_w) - edge_pad - float(self.w - vl)
        min_mb = edge_pad - float(self.h - vb)
        max_mb = float(max_h) - top_pad - float(self.h - vt)
        return min_mr, max(min_mr, max_mr), min_mb, max(min_mb, max_mb)

    def floor_margin_bottom(self) -> float:
        """Ground floor margin_bottom where companion's visible feet rest 8px above the bottom edge."""
        _vl, _vt, _vr, vb = self.engine.visual_bounds()
        return 8.0 - float(self.h - vb)

    def apply_margins(self, force: bool = False) -> None:
        min_mr, max_mr, min_mb, max_mb = self.margin_limits(top_pad=4.0, edge_pad=4.0)
        self.margin_right = max(min_mr, min(max_mr, self.margin_right))
        self.margin_bottom = max(min_mb, min(max_mb, self.margin_bottom))
        mr_i = int(round(self.margin_right))
        mb_i = int(round(self.margin_bottom))
        moved = False
        if force or mr_i != self._last_applied_mr:
            GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.RIGHT, mr_i)
            self._last_applied_mr = mr_i
            moved = True
        if force or mb_i != self._last_applied_mb:
            GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.BOTTOM, mb_i)
            self._last_applied_mb = mb_i
            moved = True
        if moved and self.toast_win.is_visible():
            self.toast_win.reposition_near(self)

    def show_toast(
        self,
        text: str,
        duration_sec: float = 3.2,
        approval: bool = False,
        style: str = "speech",
        accent_rgb: Optional[Tuple[float, float, float]] = None,
    ) -> None:
        if self._toast_hide_id:
            GLib.source_remove(self._toast_hide_id)
            self._toast_hide_id = 0
        txt = (text or "").strip()
        if not txt:
            self.toast_win.hide()
            return
        self.toast_win.set_content(txt, style=style, approval=approval, accent_rgb=accent_rgb)
        if self.win.get_visible():
            self.toast_win.show_near(self)
        if duration_sec > 0.0:
            self._toast_hide_id = GLib.timeout_add(int(duration_sec * 1000), self._hide_toast)

    def _hide_toast(self) -> bool:
        self._toast_hide_id = 0
        if self.toast_win.notice and self.toast_win.is_visible():
            self.toast_win.set_content("")
            self.toast_win.reposition_near(self)
        else:
            self.toast_win.hide()
        return False

    def show(self) -> None:
        self.apply_margins(force=True)
        self.win.show_all()
        self.update_input_region()

    def hide(self) -> None:
        if self._right_hold:
            GLib.source_remove(self._right_hold)
            self._right_hold = 0
        self._pointer_down = self._dragging = self.engine.dragging = False
        self._drag_vel.reset()
        if self._toast_hide_id:
            GLib.source_remove(self._toast_hide_id)
            self._toast_hide_id = 0
        self.toast_win.hide()
        self.engine.particles.clear()
        self.win.hide()

    def is_visible(self) -> bool:
        return bool(self.win.get_visible())

    def _on_draw(self, widget: Gtk.DrawingArea, cr) -> bool:
        alloc = widget.get_allocation()
        if self.picture is None:
            self.engine.draw(cr, alloc.width, alloc.height)
        else:
            x, y, right, bottom = self.engine.visual_bounds()
            w, h = self.picture.get_width(), self.picture.get_height()
            scale = min((right-x)/w, (bottom-y)/h)
            cr.save()
            cr.set_operator(cairo.OPERATOR_CLEAR)
            cr.paint()
            cr.set_operator(cairo.OPERATOR_OVER)
            cr.translate((x + right - w*scale)/2, bottom - h*scale)
            cr.scale(scale, scale)
            Gdk.cairo_set_source_pixbuf(cr, self.picture, 0, 0)
            cr.paint_with_alpha(self.app.state.sprite_opacity)
            cr.restore()
        return False

    def _on_enter(self, _w, _ev) -> bool:
        self.engine.hovered = True
        self.engine.idle_seconds = 0.0
        self.canvas.queue_draw()
        return False

    def _on_leave(self, _w, _ev) -> bool:
        self.engine.hovered = False
        self.canvas.queue_draw()
        return False

    def _open_quick_actions(self):
        from desk_agents.quick_gtk import open_wheel
        self._right_hold = 0
        if self.is_visible() and not self._pointer_down:
            open_wheel(self)
        return False

    def _on_press(self, _w, ev: Gdk.EventButton) -> bool:
        if ev.button != 3 and self.engine.wake_up():
            if self.spec.id == "clawd":
                self.engine.cancel_waypoint()
                self.app.tools.greet()
            self.app._set_tick_rate(33)
        if ev.button == 3:
            if not self._right_hold and not self._pointer_down:
                self._right_hold = GLib.timeout_add(HOLD_MS, self._open_quick_actions)
            return True
        if ev.button == 2:
            _, line = self.engine.trigger_poke()
            self.show_toast(line, duration_sec=3.0, style="speech")
            if not self.app.state.pinned:
                self.toss(vx=random.uniform(-220.0, 220.0), vy=-380.0, keep_mood=True)
            return True
        if ev.button == 1:
            if self._pointer_down:
                return True
            self._pressed_at = time.monotonic()
            self._throw_drag = bool(getattr(ev, "state", 0) & Gdk.ModifierType.CONTROL_MASK)
            self._pending_motion = False
            self._pointer_down = True
            self.physics.stop()
            self.engine.falling = False
            self.engine.physics_vx = self.engine.physics_vy = 0.0
            self.engine.cancel_waypoint()
            self.engine.roam_vx = self.engine.roam_vy = 0.0
            self.engine._roam_moving = False
            self.engine._roam_timer = max(self.engine._roam_timer, 8.0)
            self._dragging = False
            # CRITICAL on Wayland: Gdk ev.x_root/y_root are surface-local, NOT global screen coords!
            # Use true global Hyprland cursorpos (~0.1ms) so dragging never oscillates or stalls!
            self._drag_start_cursor = get_cursor_pos()
            self._drag_start_local = (ev.x, ev.y)
            self._drag_start_margins = (self.margin_right, self.margin_bottom)
            self._last_cursor_x = float(self._drag_start_cursor[0]) if self._drag_start_cursor else 0.0
            self._drag_last_apply_ts = 0.0
            self._drag_vel.reset()
            if self._drag_start_cursor is not None:
                self._drag_vel.push(time.monotonic(), self._drag_start_cursor[0], self._drag_start_cursor[1])
            return True
        return False

    def _on_motion(self, _w, ev: Gdk.EventMotion) -> bool:
        if not self._pointer_down:
            pat_line = self.engine.on_pointer_hover(ev.x, ev.y)
            if pat_line:
                if self.spec.id == "clawd":
                    pat_line = personality_line(self.app.state.personality, "pat", time.localtime().tm_hour)
                if pat_line:
                    self.show_toast(pat_line, duration_sec=3.0, style="speech")
                self._reward_ai_spot(+1.0)
            return False

        # Rate-limit Wayland drag commits to ~60Hz (16ms) so 1000Hz mice NEVER stall Hyprland!
        now = time.monotonic()
        if self._dragging and (now - self._drag_last_apply_ts) < 0.016:
            self._pending_motion = True
            return True
        self._pending_motion = False
        self._drag_last_apply_ts = now

        cur = get_cursor_pos() if self._drag_start_cursor is not None else None
        # Never mix local Wayland samples into a global velocity history.
        if cur is None and self._drag_start_cursor is not None:
            return True
        if cur is not None:
            dx = float(cur[0] - self._drag_start_cursor[0])
            dy = float(cur[1] - self._drag_start_cursor[1])
            cur_x = float(cur[0])
            cur_y = float(cur[1])
            target_mr = self._drag_start_margins[0] - dx
            target_mb = self._drag_start_margins[1] - dy
        else:
            # Reconstruct displacement from the moving layer's origin.
            dx = self._drag_start_margins[0] - self.margin_right + ev.x - self._drag_start_local[0]
            dy = self._drag_start_margins[1] - self.margin_bottom + ev.y - self._drag_start_local[1]
            cur_x, cur_y = dx, dy
            target_mr = self._drag_start_margins[0] - dx
            target_mb = self._drag_start_margins[1] - dy

        self._drag_vel.push(now, cur_x, cur_y)

        if not self._dragging and math.hypot(dx, dy) > 6.0:
            if self.engine.window_walk:
                before = self.margin_right, self.margin_bottom
                self._detach_window()
                shift_x, shift_y = self.margin_right - before[0], self.margin_bottom - before[1]
                self._drag_start_margins = (self._drag_start_margins[0] + shift_x, self._drag_start_margins[1] + shift_y)
                target_mr += shift_x
                target_mb += shift_y
            self._dragging = True
            self.engine.dragging = True
            self.engine.falling = False
            self.engine.physics_vx = 0.0
            self.engine.physics_vy = 0.0
            self.physics.stop()
            self.engine.cancel_waypoint()
            self.toast_win.hide()
            self.app._set_tick_rate(33)
            # If user drags companion away quickly after an AI move -> teach RoamBrain negative reward!
            if self._ai_spot is not None and not self._ai_spot_rewarded and (now - self._ai_spot_time) < 35.0:
                self._reward_ai_spot(-1.0)
            self.engine.set_mood(AgentMood.DRAGGING)

        if self._dragging:
            self.engine.drag_vx = max(-90.0, min(90.0, (cur_x - self._last_cursor_x) * 2.2))
            self._last_cursor_x = cur_x
            self.margin_right = target_mr
            self.margin_bottom = target_mb
            self.apply_margins()
            if self.app.chat_win.get_visible() and self.app.active_speaker == self.spec.id:
                self.app.position_chat_window()
        return True

    def toss(
        self,
        vx: Optional[float] = None,
        vy: Optional[float] = None,
        keep_mood: bool = False,
    ) -> None:
        """Launch companion into a physical 2D arc with gravity, bounce & window-platform landing."""
        if self.app.state.pinned or self._pointer_down or self.engine.dragging:
            return
        self._detach_window()
        self._window_resume = time.monotonic() + 5
        if vx is None:
            vx = random.choice((-1.0, 1.0)) * random.uniform(360.0, 720.0)
        if vy is None:
            vy = -random.uniform(620.0, 920.0)
        self.engine.wake_up()
        self.engine.cancel_waypoint()
        self.engine.roam_vx = 0.0
        self.engine.roam_vy = 0.0
        self.engine._roam_moving = False
        self.physics.launch(vx, vy, gravity_enabled=self.app.state.gravity_enabled)
        self.engine.falling = self.physics.active
        self.engine.physics_vx = self.physics.vx
        self.engine.physics_vy = self.physics.vy
        if abs(vx) > 60.0:
            self.engine.facing_left = vx < 0.0
        self.engine.trigger_hop_stretch(min(1.2, max(0.55, math.hypot(vx, vy) / 850.0)))
        if not keep_mood:
            self.engine.set_mood(AgentMood.HAPPY, duration=1.8)
        self._last_dodge_at = time.monotonic() + 12.0
        self.app._set_tick_rate(33)

    def _on_release(self, _w, ev: Gdk.EventButton) -> bool:
        if ev.button == 3:
            if self._right_hold:
                GLib.source_remove(self._right_hold)
                self._right_hold = 0
                self.app.show_context_menu(self.spec.id, ev)
            return True
        if ev.button != 1 or not self._pointer_down:
            return False
        # Apply any final motion skipped by the Wayland commit limiter.
        if self._dragging and self._pending_motion and self._drag_start_cursor is not None:
            self._drag_last_apply_ts = 0
            self._on_motion(_w, ev)
        self._pointer_down = False
        was_drag = self._dragging
        self._dragging = False
        self._drag_start_cursor = None
        self.engine.dragging = False
        self.engine.drag_vx = 0.0
        now = time.monotonic()
        vx, vy = self._drag_vel.velocity(now) if self._throw_drag else (0.0, 0.0)
        self._drag_vel.reset()

        if not was_drag and now - self._pressed_at >= 0.4:
            # Holding still is neither a click nor a flick.
            self.app._bg_screen_dirty.set()
            return True
        if was_drag:
            self._window_resume = now + 8
            if math.hypot(vx, vy) < 180:
                vx = vy = 0.0
            # Give user 25s grace period so auto-dodge respects manual placement!
            self._last_dodge_at = now + 25.0
            spd = math.hypot(vx, vy)
            max_w, max_h = self.app.monitor_size()
            windows = self.app._last_snap.windows if self.app._last_snap is not None else ()
            already_supported = False
            if self.app.state.gravity_enabled and spd < 105.0:
                already_supported, _ = self.physics.has_support(
                    self.margin_right, self.margin_bottom, max_w, max_h,
                    self.w, self.h, self.engine.visual_bounds(), windows,
                )

            if not self.app.state.pinned and not already_supported and self.physics.launch(
                vx, vy, gravity_enabled=self.app.state.gravity_enabled,
            ):
                self.engine.falling = True
                self.engine.physics_vx = self.physics.vx
                self.engine.physics_vy = self.physics.vy
                if abs(vx) > 80.0:
                    self.engine.facing_left = vx < 0.0
                if spd > 340.0:
                    self.engine.trigger_hop_stretch(min(1.2, spd / 850.0))
                    self.engine.set_mood(AgentMood.HAPPY, duration=1.6)
                self.app._set_tick_rate(33)
            else:
                self.physics.stop()
                self.engine.falling = False
                self.engine.physics_vx = 0.0
                self.engine.physics_vy = 0.0
                self.engine.set_mood(AgentMood.IDLE)
                self.engine.trigger_landing_squish(0.75)
                self.show_toast(random.choice(self.spec.drop_lines), duration_sec=2.2, style="speech")
                self.app.persist_positions()
                self.app.maybe_trigger_proximity_banter()
        elif self.spec.id == "clawd" and getattr(ev, "state", 0) & Gdk.ModifierType.SHIFT_MASK:
            self.app.tools.show_board()
        else:
            # Short click: open chat focused on this character, or poke if already focused!
            if self.app.chat_win.get_visible() and self.app.active_speaker == self.spec.id:
                _, line = self.engine.trigger_poke()
                self.show_toast(line, duration_sec=2.8, style="speech")
            else:
                self.engine.set_mood(AgentMood.HAPPY, duration=1.4)
                self.app.set_active_speaker(self.spec.id)
                self.app.show_chat(focus=True)
        return True

    def _reward_ai_spot(self, reward: float) -> None:
        if self._ai_spot is not None and not self._ai_spot_rewarded:
            self._ai_spot_rewarded = True
            feat = self._ai_spot.features
            threading.Thread(target=self.app.brain.record_feedback, args=(feat, reward), daemon=True).start()

    def move_to_ai_spot(self, spot: CandidateSpot) -> None:
        if (self.engine.mood == AgentMood.SLEEPY or self._pointer_down or self.engine.window_walk
                or self.app.state.pinned or self.app._menu_open or self.engine.dragging
                or self.physics.active or not self.is_visible()):
            return
        self._ai_spot = spot
        self._ai_spot_time = time.monotonic()
        self._ai_spot_rewarded = False
        ctrl = compute_perimeter_control(
            self.margin_right,
            self.margin_bottom,
            spot.margin_right,
            spot.margin_bottom,
            self.app._last_snap if self.app.state.avoid_content else None,
            self.w,
            self.h,
            vis_bounds=self.engine.visual_bounds(),
        )
        self.engine.set_waypoint(
            self.margin_right,
            self.margin_bottom,
            spot.margin_right,
            spot.margin_bottom,
            ctrl=ctrl,
        )

    def _detach_window(self) -> None:
        if not self.engine.window_walk:
            return
        self.engine.window_walk = None
        l, t, r, b = self.engine.visual_bounds()
        self.margin_right += (l+r-self.w) / 2
        self.margin_bottom += (t+b-self.h) / 2
        self.update_input_region()
        self.apply_margins()
        self.canvas.queue_draw()

    def sync_window(self, snap) -> None:
        if self.spec.id != "clawd" or self._pointer_down or self.app.state.pinned or self.engine.mood == AgentMood.SLEEPY:
            return
        mode = self.app.state.window_mode
        ledge = Ledge.select(snap, self.w) if mode != "off" else None
        if not ledge:
            self._detach_window()
            return
        if self.physics.active or time.monotonic() < self._window_resume:
            return
        if not self.engine.window_walk:
            l, t, r, b = self.engine.visual_bounds()
            self.margin_right -= (l+r-self.w) / 2
            self.margin_bottom -= (t+b-self.h) / 2
            self.engine.cancel_waypoint()
            self.engine.ghost_fade = False
            self.engine.window_walk = WindowWalk()
            self._ai_spot = None
            self.update_input_region()
        self.ledge = ledge

    def _step_window(self, dt):
        if self.engine.mood == AgentMood.SLEEPY or self.app.state.pinned or self.app.chat_win.get_visible() or self.engine.hovered:
            return
        walk = self.engine.window_walk
        old = walk.pixel, walk.angle
        mw, mh = self.app.monitor_size()
        cx, cy = mw - self.margin_right - self.w/2, mh - self.margin_bottom - self.h/2
        x, y = walk.advance(self.ledge, self.app.state.window_mode, cx, cy, dt)
        self.margin_right, self.margin_bottom = mw - x - self.w/2, mh - y - self.h/2
        if old != (walk.pixel, walk.angle):
            self.update_input_region()
        self.apply_margins()

    def step(self, dt: float) -> None:
        if not self.is_visible():
            return
        self.engine.paused_for_menu = self.app._menu_open
        if self.app._menu_open:
            # Keep facial animation alive without advancing the physical position.
            self.engine.step(dt)
            if self.engine.visual_state_changed():
                self.canvas.queue_draw()
            return
        if self._pointer_down and not self._dragging:
            return
        if self.spec.id == "clawd" and self.engine.mood == AgentMood.IDLE and not self._pointer_down:
            delay = self.app.state.auto_sleep
            if (delay and self.engine.idle_seconds >= delay * 60 and not self.physics.active
                    and not self.app.chat_win.get_visible() and not self.engine.hovered
                    and not self.app._active_run_id and not self.app._starting_run):
                self.app.tools.sleep(True)
        roam_dx, roam_dy, _ = self.engine.step(dt)

        # Positive reinforcement if user left companion peacefully at AI spot for >90s
        if (
            self._ai_spot is not None
            and not self._ai_spot_rewarded
            and not self.engine.is_moving_to_waypoint()
            and (time.monotonic() - self._ai_spot_time) > 90.0
        ):
            self._reward_ai_spot(+0.75)

        # Priority 1: 2D Rigid-Body Physics (throw/fling, gravity, 4-wall bounce & Hyprland window platforms!)
        if self.engine.window_walk:
            self._step_window(dt)
        elif self.physics.active:
            max_w, max_h = self.app.monitor_size()
            windows = self.app._last_snap.windows if self.app._last_snap is not None else ()
            res = self.physics.step(
                dt,
                self.margin_right,
                self.margin_bottom,
                max_w,
                max_h,
                self.w,
                self.h,
                self.engine.visual_bounds(),
                windows,
                gravity_enabled=self.app.state.gravity_enabled,
                top_pad=4.0,
                edge_pad=4.0,
            )
            self.margin_right = res.margin_right
            self.margin_bottom = res.margin_bottom
            self.engine.falling = res.active
            self.engine.physics_vx = self.physics.vx
            self.engine.physics_vy = self.physics.vy

            for imp in res.impacts:
                if imp.kind in ("floor", "platform"):
                    self.engine.trigger_landing_squish(imp.strength)
                elif imp.kind == "wall_left":
                    self.engine.trigger_wall_bonk(hit_right=False, strength=imp.strength)
                elif imp.kind == "wall_right":
                    self.engine.trigger_wall_bonk(hit_right=True, strength=imp.strength)
                elif imp.kind == "ceiling":
                    self.engine.trigger_ceiling_bonk(imp.strength)

            self.apply_margins()
            if res.settled:
                if self.engine.mood == AgentMood.DRAGGING:
                    self.engine.set_mood(AgentMood.IDLE)
                if res.on_platform:
                    self.show_toast("Perched on window!", duration_sec=2.0, style="thought")
                else:
                    self.show_toast(random.choice(self.spec.drop_lines), duration_sec=2.2, style="speech")
                self.app.persist_positions()
                self.app.maybe_trigger_proximity_banter()
        # Priority 2: Smooth cubic ease-in-out curved waypoint glide (AI brain or window perch!)
        elif self.engine.is_moving_to_waypoint():
            wp = self.engine.sample_waypoint(dt)
            if wp is not None:
                self.margin_right, self.margin_bottom, arrived = wp
                snap = self.app._last_snap
                if snap is not None and self.app.state.avoid_content:
                    self.engine.ghost_fade = (
                        content_overlap_ratio(
                            snap, self.w, self.h, self.margin_right, self.margin_bottom,
                            active_only=False, vis_bounds=self.engine.visual_bounds(),
                        ) > 0.20
                    )
                self.apply_margins()
                if arrived:
                    self.engine.ghost_fade = False
                    if self.app.state.gravity_enabled and snap is not None:
                        mw, mh = self.app.monitor_size()
                        self.physics.has_support(
                            self.margin_right, self.margin_bottom, mw, mh,
                            self.w, self.h, self.engine.visual_bounds(), snap.windows,
                        )
                    self.app.persist_positions()
                    self.app.maybe_trigger_proximity_banter()
        # Priority 3: Safe organic local stroll between AI scans (walks along floor & window ledges!)
        elif abs(roam_dx) > 0.01 or abs(roam_dy) > 0.01:
            min_mr, max_mr, min_mb, max_mb = self.margin_limits(top_pad=10.0, edge_pad=8.0)
            next_mr = self.margin_right - roam_dx
            if next_mr < min_mr or next_mr > max_mr:
                self.engine.roam_vx = -self.engine.roam_vx
                self.engine.facing_left = self.engine.roam_vx < 0
                next_mr = max(min_mr, min(max_mr, next_mr))

            next_mb = self.margin_bottom
            if abs(roam_dy) > 0.01 and not self.app.state.gravity_enabled:
                next_mb = self.margin_bottom + roam_dy
                if next_mb < min_mb or next_mb > max_mb:
                    self.engine.roam_vy = -self.engine.roam_vy
                    next_mb = max(min_mb, min(max_mb, next_mb))

            # If walking along a Hyprland window top with gravity ON, turn around or playfully hop off the ledge!
            fell_off_ledge = False
            if self.app.state.gravity_enabled and self.physics.on_platform and self.physics.platform_rect is not None:
                pwx, _pwy, pww = self.physics.platform_rect
                mw, _mh = self.app.monitor_size()
                vl, _vt, vr, _vb = self.engine.visual_bounds()
                next_cx = mw - next_mr - self.w + (vl + vr) * 0.5
                if next_cx < pwx + 8.0 or next_cx > pwx + pww - 8.0:
                    if random.random() < 0.35:
                        # Playfully step off the window edge and fall with gravity!
                        self.physics.start_fall(vx=self.engine.roam_vx * 1.4, vy=-110.0)
                        self.engine.falling = True
                        self.engine.roam_vx = 0.0
                        self.engine._roam_moving = False
                        self.app._set_tick_rate(33)
                        fell_off_ledge = True
                    else:
                        self.engine.roam_vx = -self.engine.roam_vx
                        self.engine.facing_left = self.engine.roam_vx < 0
                        next_mr = self.margin_right

            snap = self.app._last_snap
            if not fell_off_ledge and snap is not None and self.app.state.avoid_content:
                vb = self.engine.visual_bounds()
                cur_ov = content_overlap_ratio(snap, self.w, self.h, self.margin_right, self.margin_bottom, active_only=False, vis_bounds=vb)
                nxt_ov = content_overlap_ratio(snap, self.w, self.h, next_mr, next_mb, active_only=False, vis_bounds=vb)
                if nxt_ov > max(0.18, cur_ov + 0.03):
                    # Bounce gently back along the safe margin instead of crossing over code/text!
                    self.engine.roam_vx = -self.engine.roam_vx
                    self.engine.roam_vy = -self.engine.roam_vy
                    self.engine.facing_left = self.engine.roam_vx < 0
                    next_mr, next_mb = self.margin_right, self.margin_bottom

            self.margin_right = next_mr
            self.margin_bottom = next_mb
            self.apply_margins()

        # Dirty-frame skip: only redraw Cairo & commit Wayland frame when pixels actually change!
        if self.engine.visual_state_changed():
            self.canvas.queue_draw()


class ReimuCirno2DApp:
    """Multi-character interactive 2D Touhou Desktop Agent (Reimu + Cirno) backed by Hermes."""

    def __init__(
        self,
        only_char: Optional[str] = None,
        start_open: bool = False,
        force_style: Optional[str] = None,
    ) -> None:
        self.state: OverlayState = load_overlay_state()
        if force_style in ("2d", "pixel"):
            self.state.mode = force_style
            for cid in CHARACTERS:
                self.state.char_styles[cid] = force_style if cid in ("reimu", "cirno") else "pixel"
        if only_char in CHARACTERS:
            self.state.enabled_characters = [only_char]
            self.state.active_speaker = only_char

        self.hermes_cfg = load_hermes_config()
        self.hermes = HermesClient(self.hermes_cfg)
        self.brain = RoamBrain()
        self.sessions = MultiSessionTracker()
        self.active_speaker: str = self.state.active_speaker
        # Ensure active speaker defaults to an enabled companion on startup
        if self.state.enabled_characters and self.active_speaker not in self.state.enabled_characters:
            self.active_speaker = self.state.enabled_characters[0]
            self.state.active_speaker = self.active_speaker

        # Run / approval / menu / banter state
        self._starting_run = False
        self._active_run_id: Optional[str] = None
        self._active_run_speaker: str = self.active_speaker
        self._stream_cancel: Optional[threading.Event] = None
        self._streaming_label: Optional[Gtk.Label] = None
        self._streaming_buf: str = ""
        self._sending_approval = None
        self._pending_approval: Optional[Dict[str, Any]] = None
        self._hermes_online: bool = False
        self._snooze_id = 0
        self._menu_open: bool = False
        self._active_menu: Optional[Gtk.Widget] = None
        self._last_tick: float = time.monotonic()
        self._next_banter_at: float = time.monotonic() + 28.0
        self._last_banter_at: float = 0.0
        self._monitor_origin = (0, 0)
        self._workspace_key = None
        self._cached_monitor_size: Optional[tuple[int, int]] = None
        self._monitor_cache_at: float = 0.0

        # Apply selected UI theme (defaults to Hyprland/Matugen frosted glass, hot-reloads on wallpaper change!)
        self._theme: DesktopTheme = load_desktop_theme(self.state.ui_theme)
        self._css_provider = Gtk.CssProvider()
        self._css_provider.load_from_data(self._theme.css_bytes())
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), self._css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        # Lazily instantiate companion windows (only creates Wayland surfaces for active characters!)
        self.companions: Dict[str, CompanionWindow] = {}
        for cid in self.state.enabled_characters:
            if cid in CHARACTERS:
                self._get_comp(cid)
        self._get_comp(self.active_speaker)
        self._build_chat_window()
        self.set_active_speaker(self.active_speaker)

        self.tools = CompanionTools(self)
        GLib.timeout_add_seconds(15, self.start_quota_monitor)

        # IPC server for Hyprland hotkeys & desk-ctl
        self.ipc = IpcServer(self._handle_ipc)
        self.ipc.start()

        # Preserve a timed hide across process restarts.
        if self.state.snooze_until:
            self._arm_snooze()
        if self.state.visible:
            for cid in self.state.enabled_characters:
                if cid in CHARACTERS:
                    self._get_comp(cid).show()

        # Deep-sleep, event-driven Hyprland .socket2.sock listener & zero-stall background worker
        self._tick_id: int = 0
        self._tick_ms: int = 0
        self._health_id: int = 0
        self._brain_id: int = 0
        self._last_snap: Optional[ScreenSnapshot] = None
        self._hidden_by_fullscreen: bool = False
        self._bg_stop = threading.Event()
        self._bg_awake = threading.Event()
        self._bg_screen_dirty = threading.Event()
        self._bg_screen_dirty.set()
        self._hypr_events = HyprEventListener(self._on_hypr_event)
        threading.Thread(target=self._bg_ipc_loop, name="desk-hypr-bg", daemon=True).start()
        self._sync_sleep_state()
        if start_open:
            self.show_chat(focus=True)

    def _on_hypr_event(self, _ev_name: str, _ev_data: str) -> None:
        """Called instantaneously from Hyprland .socket2.sock on fullscreen/window/workspace changes."""
        self._bg_screen_dirty.set()

    def _get_comp(self, char_id: str) -> CompanionWindow:
        cid = char_id if char_id in CHARACTERS else "clawd"
        comp = self.companions.get(cid)
        if comp is None:
            comp = CompanionWindow(self, CHARACTERS[cid])
            self.companions[cid] = comp
        return comp

    def _is_char_visible(self, char_id: str) -> bool:
        comp = self.companions.get(char_id)
        return bool(comp is not None and comp.is_visible())

    def reload_theme(self, force: bool = False) -> bool:
        """Hot-reload GTK CSS & bubble colors (auto-syncs Matugen wallpaper colors in frosted mode)."""
        if self.state.ui_theme == "frosted":
            try:
                cur_mtime = QUICKSHELL_COLORS_PATH.stat().st_mtime if QUICKSHELL_COLORS_PATH.is_file() else 0.0
            except OSError:
                cur_mtime = 0.0
            if not force and cur_mtime == self._theme.mtime and self._theme.name == "frosted":
                return False
        elif not force and self._theme.name == self.state.ui_theme:
            return False
        self._theme = load_desktop_theme(self.state.ui_theme)
        self._css_provider.load_from_data(self._theme.css_bytes())
        self._sync_theme_layout()
        for c in self.companions.values():
            toast = c.toast_win
            if toast.is_visible():
                toast.set_content(toast.text, toast.style, toast.approval, toast.accent_rgb)
                toast.reposition_near(c, force=True)
        return True

    def set_ui_theme(self, theme_name: str) -> str:
        name = theme_name.strip().lower()
        if name not in UI_THEMES:
            return self.state.ui_theme
        self.state.ui_theme = name
        save_overlay_state(self.state)
        self.reload_theme(force=True)
        title = THEME_META[name][0]
        if self._is_char_visible(self.active_speaker):
            self._get_comp(self.active_speaker).show_toast(f"Theme: {title}", duration_sec=2.4, style="thought")
        return name

    def _set_tick_rate(self, ms: int, from_tick: bool = False) -> None:
        if ms == self._tick_ms and self._tick_id:
            return
        if self._tick_id:
            if not from_tick:
                GLib.source_remove(self._tick_id)
            self._tick_id = 0
        self._tick_ms = ms
        if ms > 0:
            self._last_tick = time.monotonic()
            self._tick_id = GLib.timeout_add(ms, self._on_tick)

    def _desired_tick_ms(self) -> int:
        interval = self._animation_interval()
        if interval and self.state.power_saver and not any(c._pointer_down for c in self.companions.values()):
            return max(interval, 80)
        return interval

    def _animation_interval(self) -> int:
        vis = [c for c in self.companions.values() if c.is_visible()]
        if not vis:
            return 0
        if self._menu_open:
            return 66
        if any(
            c.engine.dragging
            or c.engine.falling
            or c.physics.active
            or (c.engine.window_walk and (c.engine.window_walk.moving or c.engine.window_walk.stage != "seat")
                and not self.state.pinned
                and not self.chat_win.get_visible() and not c.engine.hovered and not c._pointer_down)
            or c.engine.is_spring_active()
            or c.engine.is_moving_to_waypoint()
            for c in vis
        ):
            return 33
        # Seated window sprites only blink and swing their legs twice per second.
        if all(c.engine.window_walk for c in vis):
            return 250
        if any(
            c.engine.mood in (AgentMood.WORKING, AgentMood.APPROVAL, AgentMood.TALKING, AgentMood.HAPPY, AgentMood.ANNOYED)
            or abs(c.engine.roam_vx) > 0.1 or abs(c.engine.roam_vy) > 0.1
            for c in vis
        ):
            return 66
        if all(c.engine.mood == AgentMood.SLEEPY for c in vis):
            return 400
        return 180

    def _sync_sleep_state(self) -> None:
        """Stop ALL timers, event listener & bg thread on manual hide -> literal 0.00% CPU."""
        self.tools.sync_listener()
        if not self._is_char_visible("clawd"):
            self.tools.close_board()
        awake = (
            any(c.is_visible() for c in self.companions.values())
            or self.chat_win.get_visible()
            or self._active_run_id is not None
        )
        if awake:
            self._set_tick_rate(self._desired_tick_ms())
            if not self._health_id:
                self._check_hermes_health_async()
                self._health_id = GLib.timeout_add_seconds(25, self._periodic_health)
            if not self._brain_id:
                self._brain_id = GLib.timeout_add_seconds(150, self._periodic_brain_scan)
            self._hypr_events.start()
            if not self._bg_awake.is_set():
                self._bg_screen_dirty.set()
            self._bg_awake.set()
        else:
            self._set_tick_rate(0)
            for attr in ("_health_id", "_brain_id"):
                tid = getattr(self, attr)
                if tid:
                    GLib.source_remove(tid)
                    setattr(self, attr, 0)
            if self._hidden_by_fullscreen:
                # Event-driven wake via .socket2.sock when exiting fullscreen (0 polling!)
                self._hypr_events.start()
                self._bg_awake.set()
            else:
                self._hypr_events.stop()
                self._bg_awake.clear()

    def _bg_ipc_loop(self) -> None:
        """Event-driven background Hyprland worker (0ms GTK stalls, 0% CPU when hidden)."""
        last_guard = 0.0
        while not self._bg_stop.is_set():
            self._bg_awake.wait()
            if self._bg_stop.is_set():
                return

            now = time.monotonic()
            # 1. Instant event-driven screen guard (triggered by .socket2.sock) + 12s safety fallback
            clawd = self.companions.get("clawd")
            follow = (self.state.window_mode != "off" and not self.state.pinned
                      and not self._hidden_by_fullscreen and not self._menu_open
                      and clawd is not None and "clawd" in self.state.enabled_characters)
            if self._bg_screen_dirty.is_set() or (now - last_guard) >= (0.8 if follow else 12.0):
                self._bg_screen_dirty.clear()
                last_guard = now
                snap = capture_screen_snapshot(use_screenshot=False, include_cursor=False, monitor_origin=self._monitor_origin)
                _run_once(self._apply_screen_guard, snap)

            # Reuse the cursor sample for both eye tracking and proximity avoidance.
            if (
                not self._hidden_by_fullscreen
                and clawd is not None
                and "clawd" in self.state.enabled_characters
                and not clawd.engine.dragging
                and clawd.engine.mood != AgentMood.SLEEPY
                and (self._menu_open or (not clawd.engine.window_walk and clawd.engine.mood in (AgentMood.IDLE, AgentMood.THINKING))
                     or (self.state.smart_dodge and not self.state.pinned))
            ):
                cpos = get_cursor_pos()
                if cpos is not None:
                    _run_once(self._apply_clawd_eye_target, cpos[0], cpos[1])

            # Wait on dirty event OR short eye-track interval (when hidden by fullscreen, block until .socket2.sock event!)
            wait_sec = 30.0 if self._hidden_by_fullscreen else 0.90
            if (clawd and self.state.smart_dodge and not self.state.pinned and not self._menu_open
                    and not self._hidden_by_fullscreen and "clawd" in self.state.enabled_characters
                    and clawd.engine.mood != AgentMood.SLEEPY):
                wait_sec = 0.35
            if self._menu_open and clawd and not self._hidden_by_fullscreen:
                wait_sec = 0.08
            if self.state.power_saver:
                wait_sec = max(wait_sec, 0.18 if self._menu_open else 0.75)
            self._bg_screen_dirty.wait(timeout=wait_sec)

    def _apply_clawd_eye_target(self, cx: int, cy: int) -> None:
        clawd = self.companions.get("clawd")
        if clawd is None or not clawd.is_visible() or clawd.engine.dragging or clawd._pointer_down:
            return
        mw, mh = self.monitor_size()
        ox, oy = self._monitor_origin
        cx, cy = cx-ox, cy-oy
        char_x = mw - clawd.margin_right - clawd.w * 0.5
        char_y = mh - clawd.margin_bottom - clawd.h * 0.5
        if not self._menu_open:
            self.tools.dodge((cx, cy), pointer=True)
        if clawd.engine.set_eye_target(cx - char_x, cy - char_y):
            clawd.canvas.queue_draw()

    def remember_layout(self):
        key = self._workspace_key
        if not key or not self.state.remember_workspaces:
            return
        profiles = self.state.workspace_profiles
        profiles[key] = {
            "scale": self.state.sprite_scale,
            "positions": {cid: [round(c.margin_right), round(c.margin_bottom)]
                          for cid, c in self.companions.items()},
        }
        if len(profiles) > 64:
            del profiles[next(iter(profiles))]

    def sync_workspace(self, snap):
        if not self.state.remember_workspaces:
            self._workspace_key = None
            return
        if snap.workspace is None or self._menu_open or any(c._pointer_down for c in self.companions.values()):
            return
        key = f"{snap.origin[0]},{snap.origin[1]}/{snap.workspace}"
        if key == self._workspace_key:
            return
        self.remember_layout()
        self._workspace_key = key
        profile = self.state.workspace_profiles.get(key)
        if not isinstance(profile, dict):
            return
        positions = profile.get("positions")
        if not isinstance(positions, dict):
            return
        try:
            scale = normalize_scale(profile["scale"])
        except (KeyError, TypeError, ValueError, OverflowError):
            return
        for cid, comp in self.companions.items():
            comp.physics.stop()
            comp.engine.falling = False
            comp.engine.cancel_waypoint()
            if scale != self.state.sprite_scale:
                comp.apply_style_and_scale(comp.engine.style, self.state.display_scale(scale))
            pair = positions.get(cid)
            if isinstance(pair, list) and len(pair) == 2 and all(type(x) is int for x in pair):
                comp.margin_right, comp.margin_bottom = pair
                comp.apply_margins()
        self.state.sprite_scale = scale
        if self.chat_win.get_visible():
            self.position_chat_window()
        if self.tools.board_visible():
            self.tools.dashboard.sync_settings()

    def _apply_screen_guard(self, snap: ScreenSnapshot) -> None:
        """Apply background Hyprland snapshot on GTK main thread (zero socket I/O here!)."""
        self.reload_theme(force=False)
        self.monitor_size()
        if snap.origin != getattr(self, "_monitor_origin", (0, 0)):
            return
        self.sync_workspace(snap)
        self._last_snap = snap

        # An explicitly opened dashboard has the same priority as chat.
        should_hide = self.state.hide_on_fullscreen and snap.fullscreen
        if should_hide:
            if (not self._menu_open and not self.chat_win.get_visible()
                    and not self.tools.board_visible()
                    and any(c.is_visible() for c in self.companions.values())):
                self._hidden_by_fullscreen = True
                for c in self.companions.values():
                    c.hide()
                self._sync_sleep_state()
                return
        elif self._hidden_by_fullscreen:
            self._hidden_by_fullscreen = False
            if self.state.visible:
                for cid in self.state.enabled_characters:
                    if cid in CHARACTERS:
                        self._get_comp(cid).show()
            self._sync_sleep_state()
            return

        clawd = self.companions.get("clawd")
        if clawd and clawd.is_visible() and not self._menu_open:
            clawd.sync_window(snap)

        # 2. Loss-of-support gravity drop: if Hyprland window underneath closed/moved, fall naturally!
        mw, mh = self.monitor_size()
        if self.state.gravity_enabled and not self.state.pinned and not self._menu_open and not self.chat_win.get_visible():
            for comp in self.companions.values():
                if (
                    not comp.is_visible()
                    or comp.engine.mood == AgentMood.SLEEPY
                    or comp._pointer_down or comp.engine.window_walk
                    or comp.engine.dragging
                    or comp.physics.active
                    or comp.engine.is_moving_to_waypoint()
                ):
                    continue
                supported, _plat = comp.physics.has_support(
                    comp.margin_right, comp.margin_bottom, mw, mh,
                    comp.w, comp.h, comp.engine.visual_bounds(), snap.windows,
                )
                if not supported:
                    comp.physics.start_fall()
                    comp.engine.falling = True
                    self._set_tick_rate(33)

        # 3. Smart content avoidance: dodge if covering visible window text/code interior
        if not self.state.avoid_content or self.state.pinned or self.chat_win.get_visible() or self._menu_open:
            return
        now = time.monotonic()
        for comp in self.companions.values():
            if not comp.is_visible() or comp.engine.mood == AgentMood.SLEEPY or comp._pointer_down or comp.engine.window_walk or comp.engine.dragging or comp.engine.falling or comp.physics.active or comp.engine.is_moving_to_waypoint():
                continue
            vb = comp.engine.visual_bounds()
            ov = content_overlap_ratio(snap, comp.w, comp.h, comp.margin_right, comp.margin_bottom, active_only=False, vis_bounds=vb)
            comp.engine.ghost_fade = (ov > 0.20)
            if (
                is_blocking_content(snap, comp.w, comp.h, comp.margin_right, comp.margin_bottom, vis_bounds=vb)
                and (now - comp._last_dodge_at) > 4.0
            ):
                spot = self.brain.choose_spot(
                    comp.w, comp.h, comp.margin_right, comp.margin_bottom,
                    roam_area=self.state.roam_area,
                    use_screenshot=False,
                    snap=snap,
                    prefer_nearby=True,
                    vis_bounds=vb,
                    grounded_only=self.state.gravity_enabled,
                )
                if spot is not None:
                    dist = math.hypot(spot.margin_right - comp.margin_right, spot.margin_bottom - comp.margin_bottom)
                    new_ov = content_overlap_ratio(snap, comp.w, comp.h, spot.margin_right, spot.margin_bottom, active_only=False, vis_bounds=vb)
                    if dist > 28.0 and new_ov + 0.05 < ov:
                        comp._last_dodge_at = now
                        comp.move_to_ai_spot(spot)
                        self._set_tick_rate(33)

    def _periodic_brain_scan(self) -> bool:
        if self.state.roam_enabled and not self.state.pinned and not self._menu_open and self._active_run_id is None and not self.chat_win.get_visible():
            self.trigger_brain_scan(announce=False)
        return True

    def trigger_brain_scan(self, announce: bool = False) -> None:
        """Run RoamBrain screen scan on a background thread and glide companions along perimeter paths."""
        targets = [c for c in self.companions.values() if c.is_visible() and c.engine.mood != AgentMood.SLEEPY and not c._pointer_down and not c.engine.window_walk and not c.engine.dragging and not c.engine.falling]
        if not targets:
            return
        area = self.state.roam_area

        def _worker() -> None:
            snap = capture_screen_snapshot(use_screenshot=True, monitor_origin=self._monitor_origin)
            for comp in targets:
                spot = self.brain.choose_spot(
                    comp.w, comp.h, comp.margin_right, comp.margin_bottom,
                    roam_area=area, use_screenshot=False, snap=snap,
                    vis_bounds=comp.engine.visual_bounds(),
                    grounded_only=self.state.gravity_enabled,
                )
                if spot is not None:
                    def _apply(c=comp, sp=spot, sn=snap):
                        if not announce and time.monotonic() < c._window_resume:
                            return
                        self._last_snap = sn
                        c.move_to_ai_spot(sp)
                        if announce:
                            label = {"perch": "window perch", "corner": "open corner", "edge": "clean margin", "open": "open space"}.get(sp.kind, sp.kind)
                            c.show_toast(f"AI picked: {label} ({sp.score:+.2f})", duration_sec=2.6, style="thought")
                    _run_once(_apply)

        threading.Thread(target=_worker, name="desk-roam-brain", daemon=True).start()

    def monitor_size(self) -> tuple[int, int]:
        now = time.monotonic()
        if self._cached_monitor_size is not None and (now - self._monitor_cache_at) < 5.0:
            return self._cached_monitor_size
        display = Gdk.Display.get_default()
        if display and display.get_n_monitors() > 0:
            companion = self.companions.get(self.active_speaker)
            surface = companion.win.get_window() if companion else None
            monitor = display.get_monitor_at_window(surface) if surface else None
            g = (monitor or display.get_primary_monitor() or display.get_monitor(0)).get_geometry()
            self._monitor_origin = (g.x, g.y)
            self._cached_monitor_size = (g.width, g.height)
            self._monitor_cache_at = now
            return self._cached_monitor_size
        return 1920, 1080

    def persist_positions(self) -> None:
        if self.state.remember_workspaces:
            self.remember_layout()
        for cid, comp in self.companions.items():
            self.state.positions[cid] = {
                "margin_right": int(round(comp.margin_right)),
                "margin_bottom": int(round(comp.margin_bottom)),
            }
        save_overlay_state(self.state)

    # ------------------------------------------------------------------
    # Tick & Live Reimu <-> Cirno Banter
    # ------------------------------------------------------------------

    def _on_tick(self) -> bool:
        now = time.monotonic()
        dt = now - self._last_tick
        self._last_tick = now

        for comp in self.companions.values():
            comp.step(dt)

        # Dynamically dial tick frequency down when idle/dozing, up when moving/active
        want_ms = self._desired_tick_ms()
        if want_ms != self._tick_ms:
            self._set_tick_rate(want_ms, from_tick=True)
            return False

        # Periodic lively banter when both Reimu & Cirno are visible and idle!
        if not self._menu_open and now >= self._next_banter_at and self._active_run_id is None:
            self._next_banter_at = now + random.uniform(55.0, 95.0)
            if self._is_char_visible("reimu") and self._is_char_visible("cirno"):
                self.trigger_banter()
        return True

    def start_quota_monitor(self):
        self.tools.monitor_quota()
        self.tools.check_daily()
        GLib.timeout_add_seconds(3600, self.tools.check_daily)
        GLib.timeout_add_seconds(300, self.tools.monitor_quota)
        return False

    def _notify_alert_async(self, title: str, body: str, urgent: bool = False) -> None:
        if not self.state.alerts_enabled:
            return
        self.tools.notify(title, body, urgent)

    def handle_external_hook(self, event: str, source: str = "cli", detail: str = "", cwd: str = "") -> None:
        """React to external CLI agent lifecycle hooks & update Multi-Session Live HUD."""
        ev = event.lower().strip()
        src_key = (source or "cli").strip().lower()
        clean_det = format_hook_detail(detail)
        sess, should_alert = self.sessions.record(src_key, ev, clean_det, cwd=cwd)

        # Resolve Hyprland terminal window address in background for one-click jump
        if (not sess.window_addr and self.state.visible and not self._hidden_by_fullscreen
                and time.monotonic() >= sess.next_lookup):
            sess.next_lookup = time.monotonic() + 10
            def _resolve_win(s: AgentSession = sess) -> None:
                addr = find_agent_window_address(s.source, s.project)
                if addr:
                    s.window_addr = addr
            threading.Thread(target=_resolve_win, daemon=True).start()

        if self.chat_win.get_visible():
            self._refresh_session_hud()

        if should_alert:
            if sess.state == "approval":
                self._notify_alert_async(
                    f"⚠ {sess.display_name} needs approval",
                    clean_det or sess.project or "Waiting for command confirmation",
                    urgent=True,
                )
            elif sess.state == "done":
                self._notify_alert_async(
                    f"✓ {sess.display_name} finished",
                    sess.project or "Task completed",
                    urgent=False,
                )

        target = self.companions.get(self.active_speaker)
        if target is None or not target.is_visible():
            vis = [c for c in self.companions.values() if c.is_visible()]
            target = vis[0] if vis else None
        if target is None or not target.is_visible():
            return  # respect hidden deep-sleep state!

        quiet = target.spec.id == "clawd" and self.state.personality == "quiet"
        if quiet and sess.state in ("working", "thinking", "done"):
            return
        if target.engine.wake_up():
            target.engine.cancel_waypoint()
            self._bg_screen_dirty.set()
        tag = f"{_HOOK_SOURCE_LABELS.get(src_key, source)} · " if source else ""
        info = clean_det if clean_det else ""

        if ev in ("start", "thinking", "prompt"):
            target.engine.set_mood(AgentMood.THINKING, duration=12.0)
            target.show_toast(
                f"{tag}{info or 'thinking...'}",
                duration_sec=3.2,
                style="thought",
                accent_rgb=(0.60, 0.80, 0.98),
            )
        elif ev in ("tool", "working", "pre-tool", "busy"):
            target.engine.set_mood(AgentMood.WORKING, duration=10.0)
            target.show_toast(
                f"{tag}{info or 'running tool'}",
                duration_sec=3.6,
                style="thought",
                accent_rgb=(0.85, 0.47, 0.34),
            )
        elif ev in ("approval", "permission", "waiting"):
            target.engine.set_mood(AgentMood.APPROVAL, duration=30.0)
            target.show_toast(
                f"{tag}approval needed" + (f" ({info})" if info else ""),
                duration_sec=7.0,
                approval=True,
                style="speech",
                accent_rgb=(0.97, 0.74, 0.21),
            )
        elif ev in ("done", "complete", "stop", "success"):
            target.engine.set_mood(AgentMood.HAPPY, duration=2.4)
            target.show_toast(
                tag + (personality_line(self.state.personality, "done", time.localtime().tm_hour) or "Done."),
                duration_sec=2.8,
                style="speech",
                accent_rgb=(0.49, 0.88, 0.66),
            )
        elif ev in ("error", "fail", "failed"):
            target.engine.set_mood(AgentMood.ANNOYED, duration=3.0)
            target.show_toast(
                f"{tag}error" + (f": {info}" if info else ""),
                duration_sec=4.0,
                style="speech",
                accent_rgb=(1.0, 0.71, 0.67),
            )
        elif ev in ("sleep", "sleepy", "doze"):
            target.engine.set_mood(AgentMood.SLEEPY)
        else:
            target.engine.set_mood(AgentMood.IDLE)
        self._set_tick_rate(self._desired_tick_ms())

    def maybe_trigger_proximity_banter(self) -> None:
        now = time.monotonic()
        if now - self._last_banter_at < 12.0 or self._active_run_id is not None:
            return
        if not (self._is_char_visible("reimu") and self._is_char_visible("cirno")):
            return
        r = self.companions["reimu"]
        c = self.companions["cirno"]
        if abs(r.margin_right - c.margin_right) < 280.0 and abs(r.margin_bottom - c.margin_bottom) < 120.0:
            self.trigger_banter()

    def trigger_banter(self) -> None:
        if not (self._is_char_visible("reimu") and self._is_char_visible("cirno")):
            return
        r = self.companions["reimu"]
        c = self.companions["cirno"]
        self._last_banter_at = time.monotonic()

        # Face each other on screen! (larger margin_right = further left)
        cirno_is_left = c.margin_right > r.margin_right
        c.engine.facing_left = not cirno_is_left
        r.engine.facing_left = cirno_is_left

        starter_id, starter_line, resp_id, resp_line = random.choice(BANTER_SCRIPTS)
        starter = self.companions[starter_id]
        responder = self.companions[resp_id]

        starter.engine.set_mood(AgentMood.HAPPY if starter_id == "cirno" else AgentMood.THINKING, duration=3.0)
        starter.engine.trigger_danmaku_at(towards_left=starter.engine.facing_left)
        starter.show_toast(starter_line, duration_sec=4.0)

        def _reply() -> bool:
            if responder.is_visible() and self._active_run_id is None:
                responder.engine.set_mood(
                    AgentMood.ANNOYED if resp_id == "reimu" else AgentMood.HAPPY,
                    duration=3.0,
                )
                responder.engine.trigger_danmaku_at(towards_left=responder.engine.facing_left)
                responder.show_toast(resp_line, duration_sec=4.2)
            return False

        GLib.timeout_add(2100, _reply)

    # ------------------------------------------------------------------
    # Chat & Approval Drawer (Shared between Reimu & Cirno)
    # ------------------------------------------------------------------

    def _build_chat_window(self) -> None:
        self.chat_win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.chat_win.set_title("Desk Agents Chat")
        self.chat_win.set_decorated(False)
        self.chat_win.set_resizable(False)
        self.chat_win.set_size_request(416, 454)
        _apply_transparent(self.chat_win)
        _init_layer(
            self.chat_win,
            namespace="desk-agents-chat",
            layer=GtkLayerShell.Layer.OVERLAY,
            kbd=GtkLayerShell.KeyboardMode.ON_DEMAND,
        )
        self.chat_win.connect("key-press-event", self._on_chat_key)

        self.chat_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.chat_card.get_style_context().add_class("chat-card-clawd")
        self.chat_win.add(self.chat_card)

        # Header with dynamic multi-agent speaker pills (ONLY shows agents currently visible on screen!)
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self._speaker_pills: Dict[str, Gtk.Button] = {}
        for cid in ("clawd", "reimu", "cirno", "marisa", "yinyang"):
            sp = CHARACTERS[cid]
            btn = Gtk.Button(label=f"{sp.icon} {sp.name}")
            btn.get_style_context().add_class("speaker-pill")
            btn.connect("clicked", lambda *_, c=cid: self.set_active_speaker(c))
            header.pack_start(btn, False, False, 0)
            self._speaker_pills[cid] = btn

        self.status_badge = Gtk.Label(label="● ...")
        self.status_badge.get_style_context().add_class("reimu-status-badge")
        header.pack_start(self.status_badge, False, False, 4)

        btn_close = Gtk.Button(label="✕")
        btn_close.set_tooltip_text("Hide drawer (Esc)")
        btn_close.get_style_context().add_class("reimu-icon-btn")
        btn_close.connect("clicked", lambda *_: self.hide_chat())
        header.pack_end(btn_close, False, False, 0)

        btn_new = Gtk.Button(label="＋")
        btn_new.set_tooltip_text("New Hermes session")
        btn_new.get_style_context().add_class("reimu-icon-btn")
        btn_new.connect("clicked", lambda *_: self._start_new_session())
        header.pack_end(btn_new, False, False, 0)
        self.new_btn = btn_new
        self.status_badge.set_ellipsize(Pango.EllipsizeMode.END)
        self.status_badge.set_max_width_chars(20)
        self.workspace = Gtk.Frame()
        self.workspace.get_style_context().add_class("workspace")
        self.header_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.header_box.add(header)
        shortcuts = Gtk.Box(spacing=6, homogeneous=True)
        board = Gtk.Button(label="Dashboard ↗")
        board.set_tooltip_text("Sessions and quota · Shift + click Clawd")
        board.connect("clicked", lambda *_: self.tools.show_board())
        self.quick_timer = Gtk.Button()
        self.quick_timer.connect("clicked", lambda *_: self.tools.focus(self.quick_action()))
        for button in (board, self.quick_timer):
            button.get_style_context().add_class("desk-control")
            shortcuts.add(button)
        self.header_box.add(shortcuts)
        self.workspace.add(self.header_box)
        self.chat_card.pack_start(self.workspace, False, False, 0)

        self.controls = controls = Gtk.Box(spacing=6, homogeneous=True)
        self._controls = {}
        for key, label, handler in (
            ("pinned", "Pin", self.set_pinned),
            ("gravity_enabled", "Gravity", self.set_physics_gravity),
            ("alerts_enabled", "Alerts", self.set_alerts_enabled),
        ):
            button = Gtk.ToggleButton(label=label)
            button.get_style_context().add_class("desk-control")
            button.connect("toggled", self._on_control, key, handler)
            controls.pack_start(button, True, True, 0)
            self._controls[key] = button
        self._sync_controls()
        self.chat_card.pack_start(controls, False, False, 0)

        # Live Multi-Agent Sessions HUD strip (clawd-on-desk style: click pill -> jump to terminal!)
        self.session_strip = Gtk.Grid(column_spacing=5, row_spacing=4, column_homogeneous=True)
        self.session_strip.get_style_context().add_class("session-strip")
        self.chat_card.pack_start(self.session_strip, False, False, 0)

        # Transcript scroll
        self.chat_scroll = Gtk.ScrolledWindow()
        self.chat_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.chat_scroll.get_style_context().add_class("reimu-chat-scroll")
        self.msg_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.msg_list.set_margin_top(6)
        self.msg_list.set_margin_bottom(6)
        self.chat_scroll.add(self.msg_list)
        self.chat_card.pack_start(self.chat_scroll, True, True, 0)

        # Tool bar
        self.tool_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.tool_bar.get_style_context().add_class("reimu-tool-bar")
        self.tool_label = Gtk.Label(label="")
        self.tool_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.tool_label.set_xalign(0.0)
        self.tool_bar.pack_start(self.tool_label, True, True, 0)
        self.chat_card.pack_start(self.tool_bar, False, False, 0)

        # Inline Approval Card
        self.approval_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.approval_card.get_style_context().add_class("reimu-approval-card")
        self.approval_title = Gtk.Label(label="⚠ Approval required before running:")
        self.approval_title.set_xalign(0.0)
        self.approval_card.pack_start(self.approval_title, False, False, 0)

        self.approval_cmd = Gtk.Label(label="")
        self.approval_cmd.set_line_wrap(True)
        self.approval_cmd.set_xalign(0.0)
        self.approval_cmd.set_selectable(True)
        self.approval_cmd.get_style_context().add_class("reimu-approval-cmd")
        details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        details.pack_start(self.approval_cmd, False, False, 0)

        self.approval_reason = Gtk.Label(label="")
        self.approval_reason.set_line_wrap(True)
        self.approval_reason.set_xalign(0.0)
        details.pack_start(self.approval_reason, False, False, 0)
        for label in (self.approval_cmd, self.approval_reason):
            label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
            label.set_max_width_chars(40)
        approval_scroll = Gtk.ScrolledWindow()
        approval_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        approval_scroll.set_min_content_height(94)
        approval_scroll.add(details)
        self.approval_scroll = approval_scroll
        self.approval_card.pack_start(approval_scroll, True, True, 0)

        ap_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for lbl, cls, choice in (
            ("✓ Approve once", "reimu-btn-approve", "once"),
            ("✓ Allow session", "reimu-btn-session", "session"),
            ("✕ Deny", "reimu-btn-deny", "deny"),
        ):
            b = Gtk.Button(label=lbl)
            b.get_style_context().add_class(cls)
            b.connect("clicked", lambda *_, ch=choice: self._submit_approval(ch))
            ap_btns.pack_start(b, True, True, 0)
        self.approval_card.pack_start(ap_btns, False, False, 0)
        self.chat_card.pack_start(self.approval_card, False, False, 0)

        # Input row
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        row.get_style_context().add_class("composer")
        self.prompt = Gtk.Label(label="❯")
        self.prompt.set_no_show_all(True)
        row.pack_start(self.prompt, False, False, 0)
        self.entry = Gtk.Entry()
        self.entry.get_style_context().add_class("reimu-input-entry")
        self.entry.connect("activate", lambda *_: self._on_send_clicked())
        row.pack_start(self.entry, True, True, 0)

        self.send_btn = Gtk.Button(label="Send")
        self.send_btn.get_style_context().add_class("send-btn-clawd")
        self.send_btn.connect("clicked", lambda *_: self._on_send_clicked())
        row.pack_start(self.send_btn, False, False, 0)

        self.stop_btn = Gtk.Button(label="■ Stop")
        self.stop_btn.get_style_context().add_class("reimu-stop-btn")
        self.stop_btn.connect("clicked", lambda *_: self._on_stop_clicked())
        row.pack_start(self.stop_btn, False, False, 0)
        self.chat_card.pack_start(row, False, False, 0)

        footer = Gtk.Box(spacing=5)
        self.footer_label = Gtk.Label()
        self.footer_label.set_xalign(0.0)
        self.footer_label.get_style_context().add_class("chat-hint-footer")
        footer.pack_start(self.footer_label, True, True, 0)
        self.copy_btn = Gtk.Button(label="Copy reply")
        self.copy_btn.set_sensitive(False)
        self.copy_btn.set_tooltip_text("Copy the last completed reply (Ctrl+Shift+C)")
        self.copy_btn.get_style_context().add_class("desk-control")
        self.copy_btn.connect("clicked", lambda *_: self._copy_reply())
        self._last_reply = ""
        footer.pack_end(self.copy_btn, False, False, 0)
        self.chat_card.pack_start(footer, False, False, 0)

        self._sync_theme_layout()
        init_sp = self.active_speaker if self.active_speaker in CHARACTERS else "clawd"
        self._append_message(init_sp, CHARACTERS[init_sp].greeting)

    def _sync_theme_layout(self) -> None:
        paper = self.state.ui_theme == "matcha-paper"
        ctx = self.chat_card.get_style_context()
        if paper:
            ctx.add_class("matcha")
        else:
            ctx.remove_class("matcha")
        self.workspace.set_label(" Desk Agents " if paper else None)
        self.workspace.set_shadow_type(Gtk.ShadowType.IN if paper else Gtk.ShadowType.NONE)
        self.prompt.set_visible(paper)
        self.status_badge.set_xalign(1 if paper else 0.5)
        self.status_badge.get_parent().set_child_packing(
            self.status_badge, paper, paper, 4, Gtk.PackType.START
        )
        parent = self.header_box if paper else self.chat_card
        if self.session_strip.get_parent() != parent:
            self.session_strip.get_parent().remove(self.session_strip)
            parent.pack_start(self.session_strip, False, False, 0)
        self.chat_card.reorder_child(self.controls, 5 if paper else 1)
        if not paper:
            self.chat_card.reorder_child(self.session_strip, 2)
        self.chat_win.set_size_request(437 if paper else 416, 454)
        for row in self.msg_list.get_children():
            self._style_message(row)
        self._sync_controls()
        if self.chat_win.get_visible():
            self._refresh_session_hud()
            self.position_chat_window()

    def _style_message(self, row) -> None:
        prefix, label = row.get_children()
        paper = self.state.ui_theme == "matcha-paper"
        prefix.set_visible(paper)
        user = row.get_style_context().has_class("terminal-user")
        label.set_halign(Gtk.Align.FILL if paper else (Gtk.Align.END if user else Gtk.Align.START))

    def _sync_controls(self) -> None:
        for key, button in self._controls.items():
            enabled = getattr(self.state, key)
            button.set_active(enabled)
            label = button.get_label().removeprefix("✓ ")
            button.set_label(("✓ " if enabled and self.state.ui_theme == "matcha-paper" else "") + label)

    def _on_control(self, button, key, handler) -> None:
        enabled = button.get_active()
        if enabled != getattr(self.state, key):
            handler(enabled)

    def _copy_reply(self) -> None:
        if self._last_reply:
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(self._last_reply, -1)
            self.copy_btn.set_label("Copied")

    def _jump_to_session(self, sess: AgentSession) -> None:
        def _do() -> None:
            addr = sess.window_addr or find_agent_window_address(sess.source, sess.project)
            if addr:
                sess.window_addr = addr
                focus_window(addr)
        threading.Thread(target=_do, daemon=True).start()

    def _refresh_session_hud(self) -> None:
        """Render live external CLI agent session pills inside chat drawer (click to focus window)."""
        for child in list(self.session_strip.get_children()):
            self.session_strip.remove(child)
        active = self.sessions.active_sessions()[:4]
        stats = self.sessions.stats()
        self.footer_label.set_text(
            f"Enter send · Esc hide · {stats['tracked']} sessions" if self.state.ui_theme == "matcha-paper"
            else f"Enter to send   ·   Esc to hide   ·   {stats['busy']} busy"
        )
        if not active:
            self.session_strip.hide()
            return
        for index, sess in enumerate(active):
            dot = {"approval": "⚠", "working": "●", "thinking": "◐", "done": "✓", "error": "✕"}.get(sess.state, "○")
            proj = f"  ·  {sess.project}" if sess.project else ""
            btn = Gtk.Button(label=f"{dot}  {sess.display_name}{proj}")
            btn.set_tooltip_text(f"{sess.display_name} ({sess.state}) · {sess.detail or sess.project or 'active'} — click to jump to window")
            ctx = btn.get_style_context()
            ctx.add_class("session-pill")
            if sess.state == "approval":
                ctx.add_class("session-pill-approval")
            elif sess.state in ("working", "thinking"):
                ctx.add_class("session-pill-busy")
            elif sess.state == "done":
                ctx.add_class("session-pill-done")
            elif sess.state == "error":
                ctx.add_class("session-pill-error")
            btn.connect("clicked", lambda *_, s=sess: self._jump_to_session(s))
            btn.get_child().set_ellipsize(Pango.EllipsizeMode.END)
            btn.set_hexpand(True)
            self.session_strip.attach(btn, index % 2, index // 2, 2 if len(active) == 1 else 1, 1)
        self.session_strip.show_all()

    def set_active_speaker(self, char_id: str) -> None:
        if char_id not in CHARACTERS:
            return
        self.active_speaker = char_id
        self.state.active_speaker = char_id
        save_overlay_state(self.state)

        theme = char_id if char_id in ("clawd", "reimu", "cirno", "marisa") else "clawd"
        card_ctx = self.chat_card.get_style_context()
        send_ctx = self.send_btn.get_style_context()
        for t in ("clawd", "reimu", "cirno", "marisa"):
            card_ctx.remove_class(f"chat-card-{t}")
            send_ctx.remove_class(f"send-btn-{t}")
        card_ctx.add_class(f"chat-card-{theme}")
        send_ctx.add_class(f"send-btn-{theme}")

        for cid, btn in self._speaker_pills.items():
            bctx = btn.get_style_context()
            for t in ("clawd", "reimu", "cirno", "marisa"):
                bctx.remove_class(f"speaker-pill-{t}-active")
            if cid == char_id:
                bctx.add_class(f"speaker-pill-{theme}-active")

        spec = CHARACTERS[char_id]
        self.entry.set_placeholder_text(f"Message {spec.name}…")

        if self.chat_win.get_visible():
            self._sync_speaker_pills()
            self.position_chat_window()

    def _sync_speaker_pills(self) -> None:
        """Show speaker pills ONLY for agents currently visible on screen (hides absent agents)."""
        visible_ids = {cid for cid, comp in self.companions.items() if comp.is_visible()}
        if not visible_ids:
            visible_ids = {self.active_speaker}
        for cid, btn in self._speaker_pills.items():
            spec = CHARACTERS[cid]
            btn.set_label(f"{spec.icon} {spec.name}" if cid == self.active_speaker else spec.icon)
            btn.set_tooltip_text(spec.name)
            if cid in visible_ids or cid == self.active_speaker:
                btn.show()
            else:
                btn.hide()

    def position_chat_window(self) -> None:
        comp = self._get_comp(self.active_speaker)
        max_w, max_h = self.monitor_size()
        minimum, _ = self.chat_win.get_preferred_size()
        chat_w, chat_h = max(416, minimum.width), max(454, minimum.height)
        bubble_mr = max(14, min(max_w - chat_w - 14, int(comp.margin_right)))
        # Smart flip: open snugly ABOVE companion's head in lower half, BELOW feet in upper half!
        _vl, vis_t, _vr, vis_b = comp.engine.visual_bounds()
        above_mb = int(comp.margin_bottom + (comp.h - vis_t) + 18)
        if above_mb + chat_h <= max_h - TOP_BAR_SAFE_Y - 8:
            bubble_mb = above_mb
        else:
            bubble_mb = max(14, int(comp.margin_bottom + (comp.h - vis_b) - chat_h - 14))
        GtkLayerShell.set_margin(self.chat_win, GtkLayerShell.Edge.RIGHT, bubble_mr)
        GtkLayerShell.set_margin(self.chat_win, GtkLayerShell.Edge.BOTTOM, bubble_mb)

    def quick_action(self):
        timer = self.tools.timer
        return "25" if timer.phase == "idle" else ("resume" if timer.paused else "pause")

    def sync_quick_timer(self):
        labels = {"25": "Focus 25 min", "pause": "Pause timer", "resume": "Resume timer"}
        self.quick_timer.set_label(labels[self.quick_action()])

    def show_chat(self, focus: bool = True) -> None:
        self.sync_quick_timer()
        self.tools.close_board()
        if not any(c.is_visible() for c in self.companions.values()):
            self.show_all_enabled()
        elif not self._is_char_visible(self.active_speaker):
            self.toggle_character(self.active_speaker, force_show=True)
        self.chat_card.show_all()
        self._sync_speaker_pills()
        self._refresh_session_hud()
        if not self.tool_label.get_text():
            self.tool_bar.hide()
        if self._pending_approval is None:
            self.approval_card.hide()
        self.chat_scroll.set_min_content_height(96 if self._pending_approval else 216)
        self._sync_run_buttons()
        self.chat_win.show()
        self.position_chat_window()
        if focus:
            self.entry.grab_focus()

    def hide_chat(self) -> None:
        self.chat_win.hide()
        self._bg_screen_dirty.set()

    def toggle_chat(self) -> None:
        if self.chat_win.get_visible():
            self.hide_chat()
        else:
            self.show_chat(focus=True)

    def _on_chat_key(self, _w, ev: Gdk.EventKey) -> bool:
        shortcut = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
        if ev.state & shortcut == shortcut and ev.keyval in (Gdk.KEY_c, Gdk.KEY_C):
            self._copy_reply()
            return True
        if ev.keyval == Gdk.KEY_Escape:
            self.hide_chat()
            return True
        return False

    def _append_message(self, role: str, text: str) -> Gtk.Label:
        lbl = Gtk.Label(label=text)
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        lbl.set_xalign(0.0)
        lbl.set_selectable(True)
        lbl.set_max_width_chars(42)
        lbl.set_halign(Gtk.Align.END if role == "user" else Gtk.Align.START)
        cls = "msg-user" if role == "user" else f"msg-{role if role in ('clawd', 'reimu', 'cirno', 'marisa') else 'clawd'}"
        lbl.get_style_context().add_class(cls)
        row = Gtk.Box(spacing=9)
        row.get_style_context().add_class("terminal-line")
        if role == "user":
            row.get_style_context().add_class("terminal-user")
        prefix = Gtk.Label(label="❯" if role == "user" else "●")
        prefix.set_yalign(0)
        prefix.set_no_show_all(True)
        row.pack_start(prefix, False, False, 0)
        row.pack_start(lbl, True, True, 0)
        self.msg_list.pack_start(row, False, False, 0)
        self._style_message(row)
        row.show_all()
        GLib.idle_add(self._scroll_to_bottom)
        return lbl

    def _update_reply(self, text: str) -> None:
        adj = self.chat_scroll.get_vadjustment()
        at_bottom = adj.get_upper() - adj.get_page_size() - adj.get_value() <= 24
        self._streaming_label.set_text(text)
        if at_bottom:
            GLib.idle_add(self._scroll_to_bottom)

    def _scroll_to_bottom(self) -> bool:
        adj = self.chat_scroll.get_vadjustment()
        adj.set_value(adj.get_upper() - adj.get_page_size())
        return False

    def _set_status_badge(self, text: str, level: str = "normal") -> None:
        self.status_badge.set_text(text)
        self.status_badge.set_tooltip_text(text)
        ctx = self.status_badge.get_style_context()
        ctx.remove_class("reimu-status-ok")
        ctx.remove_class("reimu-status-warn")
        if level == "ok":
            ctx.add_class("reimu-status-ok")
        elif level == "warn":
            ctx.add_class("reimu-status-warn")

    # ------------------------------------------------------------------
    # Visibility, Context Menu & Character Toggles
    # ------------------------------------------------------------------

    def toggle_character(self, char_id: str, force_show: bool = False) -> None:
        if char_id not in CHARACTERS:
            return
        self._cancel_snooze()
        comp = self._get_comp(char_id)
        if comp.is_visible() and not force_show:
            comp.hide()
            if char_id in self.state.enabled_characters:
                self.state.enabled_characters.remove(char_id)
        else:
            comp.show()
            if char_id not in self.state.enabled_characters:
                self.state.enabled_characters.append(char_id)
            comp.engine.set_mood(AgentMood.HAPPY, duration=1.8)
            comp.show_toast(comp.spec.greeting[:52], duration_sec=3.0, style="speech")
        self.state.visible = any(c.is_visible() for c in self.companions.values())
        # If the hidden character was the active speaker, switch speaker to a remaining visible agent
        if not self._is_char_visible(self.active_speaker):
            remaining = [cid for cid, c in self.companions.items() if c.is_visible()]
            if remaining:
                self.set_active_speaker(remaining[0])
        if self.chat_win.get_visible():
            self._sync_speaker_pills()
        save_overlay_state(self.state)
        self._sync_sleep_state()

    def _cancel_snooze(self) -> None:
        if self._snooze_id:
            GLib.source_remove(self._snooze_id)
            self._snooze_id = 0
        self.state.snooze_until = 0

    def _arm_snooze(self) -> None:
        remaining = max(1, min(86400, math.ceil(self.state.snooze_until - time.time())))
        self._snooze_id = GLib.timeout_add_seconds(remaining, self._wake_snooze)

    def _wake_snooze(self) -> bool:
        self._snooze_id = 0
        if self.state.snooze_until > time.time():
            self._arm_snooze()
        elif self.state.snooze_until:
            self.show_all_enabled()
        return False

    def snooze(self, minutes: int) -> None:
        self._cancel_snooze()
        if not minutes:
            self.show_all_enabled()
            return
        self.state.snooze_until = math.ceil(time.time() + 60 * minutes)
        self._arm_snooze()
        self._hide_overlay()

    def show_all_enabled(self) -> None:
        self._cancel_snooze()
        self._hidden_by_fullscreen = False
        self.state.visible = True
        if not self.state.enabled_characters:
            self.state.enabled_characters = ["clawd"]
        for cid in self.state.enabled_characters:
            if cid in CHARACTERS:
                comp = self._get_comp(cid)
                comp.show()
                comp.engine.set_mood(AgentMood.HAPPY, duration=1.5)
        if self.chat_win.get_visible():
            self._sync_speaker_pills()
        save_overlay_state(self.state)
        self._sync_sleep_state()

    def hide_all(self) -> None:
        self._cancel_snooze()
        self._hide_overlay()

    def _hide_overlay(self) -> None:
        if self._active_menu is not None:
            if isinstance(self._active_menu, Gtk.Window):
                self._active_menu.close()
            else:
                self._active_menu.popdown()
        self._hidden_by_fullscreen = False
        self.state.visible = False
        self.chat_win.hide()
        for c in self.companions.values():
            c.hide()
        save_overlay_state(self.state)
        self._sync_sleep_state()

    def toggle_visible(self) -> None:
        if any(c.is_visible() for c in self.companions.values()):
            self.hide_all()
        else:
            self.show_all_enabled()

    def set_window_mode(self, mode: str) -> None:
        self.state.window_mode = mode
        clawd = self.companions.get("clawd")
        if clawd:
            clawd._window_resume = 0
            if mode == "off":
                clawd._detach_window()
        save_overlay_state(self.state)
        self._bg_screen_dirty.set()

    def set_roam_mode(self, mode: Optional[str] = None) -> tuple[bool, str]:
        if mode is None:
            self.state.roam_enabled = not self.state.roam_enabled
        elif mode == "off":
            self.state.roam_enabled = False
        elif mode in ("screen", "edge"):
            self.state.roam_enabled = True
            self.state.roam_area = mode
        if self.state.window_mode != "off":
            self.set_window_mode("off")
        for c in self.companions.values():
            c.engine.roam_enabled = self.state.roam_enabled
            c.engine.roam_area = self.state.roam_area
            if not self.state.roam_enabled:
                c.engine.roam_vx = 0.0
                c.engine.roam_vy = 0.0
        save_overlay_state(self.state)
        if not self.state.roam_enabled:
            msg = "Roaming: OFF"
        elif self.state.roam_area == "screen":
            msg = "Roaming: Full screen"
        else:
            msg = "Roaming: Bottom edge"
        if self._is_char_visible(self.active_speaker):
            self._get_comp(self.active_speaker).show_toast(msg, duration_sec=2.4, style="thought")
        return self.state.roam_enabled, self.state.roam_area

    def toggle_roam(self) -> None:
        self.set_roam_mode(None)

    def set_pinned(self, enabled: Optional[bool] = None) -> bool:
        self.state.pinned = (not self.state.pinned) if enabled is None else bool(enabled)
        for c in self.companions.values():
            c.engine.pinned = self.state.pinned
            if self.state.pinned:
                c.engine.cancel_waypoint()
                c.engine.roam_vx = 0.0
                c.engine.roam_vy = 0.0
                c.physics.stop()
                c.engine.falling = False
                c.engine.physics_vx = c.engine.physics_vy = 0.0
                c.engine.ghost_fade = False
        self.persist_positions()
        self._sync_controls()
        self.tools.sync_listener()
        self._bg_screen_dirty.set()
        if self._is_char_visible(self.active_speaker):
            self._get_comp(self.active_speaker).show_toast(
                "Position pinned" if self.state.pinned else "Position unpinned",
                duration_sec=2.2,
                style="thought",
            )
        return self.state.pinned

    def set_alerts_enabled(self, enabled: Optional[bool] = None) -> bool:
        self.state.alerts_enabled = (not self.state.alerts_enabled) if enabled is None else bool(enabled)
        self._sync_controls()
        save_overlay_state(self.state)
        if self._is_char_visible(self.active_speaker):
            self._get_comp(self.active_speaker).show_toast(
                "Agent alerts: ON" if self.state.alerts_enabled else "Agent alerts: OFF",
                duration_sec=2.2,
                style="thought",
            )
        return self.state.alerts_enabled

    def set_physics_gravity(self, enabled: Optional[bool] = None) -> bool:
        self.state.gravity_enabled = (not self.state.gravity_enabled) if enabled is None else bool(enabled)
        self._sync_controls()
        save_overlay_state(self.state)
        mw, mh = self.monitor_size()
        windows = self._last_snap.windows if self._last_snap is not None else ()
        for c in self.companions.values():
            c.engine.gravity_mode = self.state.gravity_enabled
            if self.state.gravity_enabled and not self.state.pinned and c.is_visible() and not c._pointer_down and not c.engine.window_walk and not c.engine.dragging:
                supported, _ = c.physics.has_support(
                    c.margin_right, c.margin_bottom, mw, mh,
                    c.w, c.h, c.engine.visual_bounds(), windows,
                )
                if not supported:
                    c.physics.start_fall()
                    c.engine.falling = True
                    self._set_tick_rate(33)
        msg = (
            "Physics: Gravity + Platforms"
            if self.state.gravity_enabled
            else "Physics: Zero-G Float (flick to glide)"
        )
        if self._is_char_visible(self.active_speaker):
            self._get_comp(self.active_speaker).show_toast(msg, duration_sec=2.6, style="thought")
        return self.state.gravity_enabled

    def toggle_gravity(self) -> None:
        self.set_physics_gravity(None)

    def set_sprite_opacity(self, opacity: float) -> float:
        val = max(0.35, min(1.0, float(opacity)))
        self.state.sprite_opacity = val
        for c in self.companions.values():
            c.engine.base_opacity = val
            c.engine._cur_opacity = val
            c.canvas.queue_draw()
        save_overlay_state(self.state)
        if self._is_char_visible(self.active_speaker):
            self._get_comp(self.active_speaker).show_toast(f"Opacity: {int(round(val * 100))}%", duration_sec=2.0, style="thought")
        return val

    def set_avoid_content(self, enabled: Optional[bool] = None) -> bool:
        self.state.avoid_content = (not self.state.avoid_content) if enabled is None else bool(enabled)
        save_overlay_state(self.state)
        if not self.state.avoid_content:
            for c in self.companions.values():
                c.engine.ghost_fade = False
        if self._is_char_visible(self.active_speaker):
            self._get_comp(self.active_speaker).show_toast(
                "Avoid content: ON" if self.state.avoid_content else "Avoid content: OFF",
                duration_sec=2.2,
                style="thought",
            )
        return self.state.avoid_content

    def set_hide_on_fullscreen(self, enabled: Optional[bool] = None) -> bool:
        self.state.hide_on_fullscreen = (not self.state.hide_on_fullscreen) if enabled is None else bool(enabled)
        self._bg_screen_dirty.set()
        save_overlay_state(self.state)
        if self._is_char_visible(self.active_speaker):
            self._get_comp(self.active_speaker).show_toast(
                "Hide on fullscreen: ON" if self.state.hide_on_fullscreen else "Hide on fullscreen: OFF",
                duration_sec=2.2,
                style="thought",
            )
        return self.state.hide_on_fullscreen

    def show_context_menu(self, char_id: str, ev: Gdk.EventButton) -> None:
        if self._active_menu is not None:
            return
        menu = build_menu(self, char_id)
        self._active_menu = menu
        self._menu_open = True
        self._set_tick_rate(self._desired_tick_ms())
        self._bg_screen_dirty.set()

        def dismissed(*_args):
            if self._active_menu is not menu:
                return
            self._active_menu = None
            self._menu_open = False
            for comp in self.companions.values():
                comp._last_dodge_at = max(comp._last_dodge_at, time.monotonic() + 2.5)
            self._set_tick_rate(self._desired_tick_ms())
            self._bg_screen_dirty.set()
            # GTK dispatches the selected action after deactivation.
            _run_once(menu.destroy)

        menu.connect("deactivate", dismissed)
        menu.connect("hide", dismissed)
        menu.show_all()
        menu.popup_at_pointer(ev)

    # ------------------------------------------------------------------
    # Hermes Gateway Integration (/v1/runs, SSE, Tool Progress, Approvals)
    # ------------------------------------------------------------------

    def _periodic_health(self) -> bool:
        self._check_hermes_health_async()
        return True

    def _check_hermes_health_async(self) -> None:
        def _run() -> None:
            ok, info = self.hermes.health(timeout=2.5)
            GLib.idle_add(self._on_health_result, ok, info)

        threading.Thread(target=_run, daemon=True).start()

    def _on_health_result(self, ok: bool, _info: dict) -> bool:
        self._hermes_online = ok
        if not self._starting_run and self._active_run_id is None:
            self._set_status_badge("● Hermes Online" if ok else "● Hermes Offline", "ok" if ok else "warn")
        return False

    def _sync_run_buttons(self) -> None:
        running = self._active_run_id is not None
        self.new_btn.set_sensitive(not running and not self._starting_run)
        self.send_btn.set_visible(not running)
        self.send_btn.set_sensitive(not self._starting_run)
        self.stop_btn.set_visible(running)

    def _start_new_session(self) -> None:
        if self._starting_run or self._active_run_id is not None:
            return
        self._last_reply = ""
        self.copy_btn.set_label("Copy reply")
        self.copy_btn.set_sensitive(False)
        self.state.session_id = None
        save_overlay_state(self.state)
        for child in list(self.msg_list.get_children()):
            self.msg_list.remove(child)
        spec = CHARACTERS[self.active_speaker]
        self._append_message(self.active_speaker, spec.greeting)
        self._get_comp(self.active_speaker).engine.set_mood(AgentMood.HAPPY, duration=1.5)

    def _on_send_clicked(self) -> None:
        prompt = self.entry.get_text().strip()
        if not prompt or self._starting_run or self._active_run_id is not None:
            return
        self.entry.set_text("")
        speaker_id = self.active_speaker
        spec = CHARACTERS[speaker_id]
        comp = self._get_comp(speaker_id)

        self._active_run_speaker = speaker_id
        self._append_message("user", prompt)
        self._streaming_buf = ""
        self._streaming_label = self._append_message(speaker_id, "...")
        self._starting_run = True
        self._sync_run_buttons()
        self._set_status_badge(f"● {spec.name} thinking...", "warn")
        comp.engine.set_mood(AgentMood.THINKING)
        comp.show_toast(random.choice(spec.working_lines), duration_sec=0.0, style="thought")

        wire_prompt = f"{spec.hermes_prompt_prefix}{prompt}" if spec.hermes_prompt_prefix else prompt

        current_sid = self.state.session_id

        def _dispatch() -> None:
            sid = current_sid
            try:
                sid = sid or self.hermes.create_session("Desk Agents")
                run_id, resolved_sid, err = self.hermes.start_run(wire_prompt, session_id=sid)
            except Exception as exc:
                run_id, resolved_sid, err = None, sid, str(exc)
            GLib.idle_add(self._on_run_started, run_id, resolved_sid or sid, err)

        threading.Thread(target=_dispatch, daemon=True).start()

    def _on_run_started(self, run_id: Optional[str], sid: Optional[str], err: Optional[str]) -> bool:
        self._starting_run = False
        if sid and sid != self.state.session_id:
            self.state.session_id = sid
            save_overlay_state(self.state)
        if err or not run_id:
            self._finish_run_ui(error=err or "Could not connect to Hermes Gateway.")
            return False
        self._active_run_id = run_id
        self._sync_run_buttons()
        self._stream_cancel = self.hermes.stream_run_async(
            run_id,
            on_event=lambda ev: GLib.idle_add(self._on_hermes_event, run_id, ev),
            on_done=lambda stream_err: GLib.idle_add(self._on_stream_closed, run_id, stream_err),
        )
        return False

    def _on_hermes_event(self, run_id: str, ev: HermesEvent) -> bool:
        if run_id != self._active_run_id or (ev.run_id and ev.run_id != run_id):
            return False
        comp = self._get_comp(self._active_run_speaker)
        kind = ev.kind

        if kind == "reasoning.available":
            comp.engine.set_mood(AgentMood.THINKING)
            self._set_status_badge(f"● {comp.spec.name} thinking...", "warn")

        elif kind == "tool.started":
            tool_name = ev.tool or "tool"
            preview = f" — {ev.preview[:60]}" if ev.preview else ""
            comp.engine.set_mood(AgentMood.WORKING)
            self._set_status_badge(f"⚙ {tool_name}", "warn")
            self.tool_label.set_text(f"⚙ {comp.spec.name} running: {tool_name}{preview}")
            if self.chat_win.get_visible():
                self.tool_bar.show_all()
            comp.show_toast(f"☿ Hermes · {format_hook_detail(tool_name)}", duration_sec=0.0, style="thought")

        elif kind == "tool.completed":
            tool_name = ev.tool or "tool"
            if ev.raw.get("error"):
                self.tool_label.set_text(f"✕ {tool_name} failed")
                comp.engine.set_mood(AgentMood.ANNOYED, duration=1.5, return_to=AgentMood.THINKING)
            else:
                self.tool_label.set_text(f"✓ {tool_name} done")
                comp.engine.set_mood(AgentMood.THINKING)

        elif kind == "approval.request":
            self._sending_approval = None
            self.approval_scroll.get_vadjustment().set_value(0)
            self._pending_approval = {
                "run_id": ev.run_id or self._active_run_id,
                "request_id": ev.request_id,
                "command": ev.command or "(system command)",
                "reason": ev.reason,
            }
            comp.engine.set_mood(AgentMood.APPROVAL)
            self._set_status_badge("⚠ Approval needed", "warn")
            self.approval_cmd.set_text(self._pending_approval["command"])
            self.approval_reason.set_text(self._pending_approval["reason"] or "Hermes requires confirmation before executing.")
            comp.show_toast("Approval required!", duration_sec=0.0, approval=True, style="speech")
            self.show_chat(focus=False)
            self.approval_card.show_all()

        elif kind == "approval.responded":
            self._sending_approval = None
            self._pending_approval = None
            self.approval_card.hide()
            comp.engine.set_mood(AgentMood.WORKING)
            self._set_status_badge("● Executing...", "warn")

        elif kind == "message.delta":
            if ev.delta:
                self._streaming_buf += ev.delta
                if self._streaming_label is not None:
                    self._update_reply(self._streaming_buf)
                comp.engine.set_mood(AgentMood.TALKING)
                self._set_status_badge(f"● {comp.spec.name} replying...", "ok")

        elif kind == "run.completed":
            self._finish_run_ui(final_text=ev.text or self._streaming_buf or "(Completed)")

        elif kind in ("run.failed", "run.interrupted"):
            self._finish_run_ui(error=ev.error or "Task failed or interrupted.")

        elif kind == "run.cancelled":
            self._finish_run_ui(final_text=self._streaming_buf or "(Task stopped.)")

        return False

    def _on_stream_closed(self, run_id: str, stream_err: Optional[str]) -> bool:
        if self._active_run_id == run_id:
            if stream_err:
                self._finish_run_ui(error=f"Stream disconnected: {stream_err}")
            else:
                self._finish_run_ui(final_text=self._streaming_buf or "(Completed)")
        return False

    def _finish_run_ui(self, final_text: Optional[str] = None, error: Optional[str] = None) -> None:
        comp = self._get_comp(self._active_run_speaker)
        other_id = "cirno" if self._active_run_speaker == "reimu" else "reimu"
        other = self.companions.get(other_id)

        self._active_run_id = None
        self._stream_cancel = None
        self._sending_approval = None
        self._pending_approval = None
        self.approval_card.hide()
        self.chat_scroll.set_min_content_height(216)
        self.tool_bar.hide()
        self.tool_label.set_text("")
        self._sync_run_buttons()
        if not self.state.visible:
            self._sync_sleep_state()

        if error:
            if self._streaming_label is not None:
                self._update_reply(f"⚠ {error}")
            else:
                self._append_message(self._active_run_speaker, f"⚠ {error}")
            comp.engine.set_mood(AgentMood.ANNOYED, duration=3.0)
            self._set_status_badge("● Error", "warn")
            comp.show_toast("Hit a snag...", duration_sec=3.5, style="speech")
        else:
            txt = (final_text or "").strip()
            if txt:
                self._last_reply = txt
                self.copy_btn.set_label("Copy reply")
                self.copy_btn.set_sensitive(True)
            if self._streaming_label is not None:
                self._update_reply(txt)
            elif txt:
                self._append_message(self._active_run_speaker, txt)
            comp.engine.set_mood(AgentMood.HAPPY, duration=2.4)
            self._set_status_badge("● Hermes Online", "ok")
            comp.show_toast(txt.splitlines()[0][:58] if txt else "Done!", duration_sec=4.0, style="speech")
            # Sidekick cheer!
            if other is not None and other.is_visible():
                other.engine.set_mood(AgentMood.HAPPY, duration=2.0)
                if other_id == "cirno":
                    other.show_toast("Nice, though I'm still the strongest! ⑨", duration_sec=3.0, style="speech")

        self._streaming_label = None

    def _submit_approval(self, choice: str) -> None:
        ap = self._pending_approval
        if not ap or not ap.get("run_id"):
            return
        run_id, req_id = ap["run_id"], ap.get("request_id") or None
        self.approval_card.hide()
        self._pending_approval = None
        self._sending_approval = ap

        def _result(ok: bool, msg: str) -> None:
            if self._sending_approval is not ap or self._active_run_id != run_id:
                return
            self._sending_approval = None
            if not ok:
                self._pending_approval = ap
                self._set_status_badge("⚠ Retry approval", "warn")
                self.show_chat(focus=False)
                self._get_comp(self._active_run_speaker).show_toast(f"Approval error: {msg}", 4.0)
            else:
                self._set_status_badge("● Decision sent", "ok")

        def _send() -> None:
            ok, msg = self.hermes.resolve_approval(run_id, choice, request_id=req_id)
            _run_once(_result, ok, msg)

        threading.Thread(target=_send, daemon=True).start()

    def _on_stop_clicked(self) -> None:
        run_id = self._active_run_id
        if not run_id:
            return
        if self._stream_cancel:
            self._stream_cancel.set()
        threading.Thread(target=lambda: self.hermes.stop_run(run_id), daemon=True).start()
        self._finish_run_ui(final_text=self._streaming_buf or "(Task stopped.)")

    def set_global_style(self, style: str) -> None:
        if style not in ("2d", "pixel"):
            return
        self.state.mode = style
        for cid, comp in self.companions.items():
            actual = comp.apply_style_and_scale(style, self.state.display_scale())
            self.state.char_styles[cid] = actual
        for cid in CHARACTERS:
            if cid not in self.companions:
                self.state.char_styles[cid] = style if cid in ("reimu", "cirno") else "pixel"
        self.persist_positions()
        if self.chat_win.get_visible():
            self.position_chat_window()
        if self._is_char_visible(self.active_speaker):
            self._get_comp(self.active_speaker).show_toast(
                "Switched to Pixel Buddy!" if style == "pixel" else "Switched to 2D Chibi!",
                duration_sec=2.4,
                style="thought",
            )

    def set_char_style(self, char_id: str, style: str) -> str:
        comp = self._get_comp(char_id)
        actual = comp.apply_style_and_scale(style, self.state.display_scale())
        self.state.char_styles[char_id] = actual
        self.persist_positions()
        return actual

    def set_sprite_scale(self, scale: float) -> float:
        self.state.sprite_scale = normalize_scale(scale)
        self.update_display_scale()
        return self.state.sprite_scale

    def update_display_scale(self):
        scale = self.state.display_scale()
        for comp in self.companions.values():
            if (comp.w, comp.h) != comp._dims_for(comp.engine.style, scale):
                comp.apply_style_and_scale(comp.engine.style, scale)
        self.persist_positions()
        self._bg_screen_dirty.set()
        if self.chat_win.get_visible():
            self.position_chat_window()

    # ------------------------------------------------------------------
    # IPC Command Handler
    # ------------------------------------------------------------------

    def _handle_ipc(self, req: Dict[str, Any]) -> Dict[str, Any]:
        cmd = str(req.get("cmd") or "").strip().lower()
        target_char = str(req.get("char") or self.active_speaker).lower()
        if target_char not in CHARACTERS:
            target_char = self.active_speaker

        if cmd == "dashboard":
            _run_once(self.tools.close_board if req.get("close") else self.tools.show_board)
            return {"ok": True}
        if cmd == "focus":
            action = req.get("action", "status")
            if action == "status":
                timer = self.tools.timer
                return {"ok": True, "phase": timer.phase, "remaining": timer.remaining(int(time.time())),
                        "paused": bool(timer.paused), "completed": timer.completed}
            timer = self.tools.timer
            if action in ("15", "25", "50") and timer.phase != "idle":
                return {"ok": False, "error": "Stop the current timer first"}
            if (action == "pause" and not timer.end) or (action == "resume" and not timer.paused):
                return {"ok": False, "error": "Timer is not in the required state"}
            if action not in ("15", "25", "50", "pause", "resume", "stop"):
                return {"ok": False, "error": "Expected 15, 25, 50, pause, resume, stop or status"}
            _run_once(self.tools.focus, action)
            return {"ok": True, "action": action}
        if cmd in ("personality", "smart", "sleep"):
            value = req.get("value")
            if cmd == "personality" and value in ("calm", "playful", "quiet"):
                _run_once(self.tools.personality, value)
            elif cmd == "smart" and value in ("on", "off"):
                _run_once(self.tools.smart, value == "on")
            elif cmd == "sleep" and value in ("now", "wake"):
                _run_once(self.tools.sleep, value == "now")
            elif cmd == "sleep" and value in ("3", "10", "30", "off"):
                _run_once(self.tools.auto_sleep, 0 if value == "off" else int(value))
            else:
                return {"ok": False, "error": "Invalid setting. See desk-ctl help."}
            return {"ok": True, "value": value}
        if cmd == "snooze":
            minutes = req.get("minutes", 15)
            if type(minutes) is not int or not 0 <= minutes <= 1440:
                return {"ok": False, "error": "Expected 1–1440 minutes or 0 to restore"}
            _run_once(self.snooze, minutes)
            return {"ok": True, "minutes": minutes}
        if cmd == "toggle":
            _run_once(self.toggle_visible)
            return {"ok": True, "action": "toggle"}
        if cmd == "show":
            _run_once(self.show_all_enabled)
            return {"ok": True, "action": "show"}
        if cmd == "hide":
            _run_once(self.hide_all)
            return {"ok": True, "action": "hide"}
        if cmd == "chat":
            if req.get("char") in CHARACTERS:
                _run_once(self.set_active_speaker, req["char"])
            _run_once(self.toggle_chat)
            return {"ok": True, "action": "chat"}
        if cmd in CHARACTERS:
            _run_once(self.toggle_character, cmd)
            return {"ok": True, "toggled": cmd}
        if cmd == "model_set":
            style = str(req.get("style") or "2d").lower()
            if style in ("2d", "pixel"):
                _run_once(self.set_global_style, style)
                return {"ok": True, "mode": style}
            if style == "3d":
                self.state.mode = "3d"
                save_overlay_state(self.state)
                return {"ok": True, "mode": "3d", "restart_needed": True}
            return {"ok": False, "error": f"Unknown model type: {style}"}
        if cmd == "model_char":
            cid = str(req.get("char") or "").lower()
            style = str(req.get("style") or "pixel").lower()
            if cid not in CHARACTERS:
                return {"ok": False, "error": f"Unknown character: {cid}"}
            _run_once(self.set_char_style, cid, style)
            return {"ok": True, "char": cid, "style": style}
        if cmd == "model_size":
            try:
                scale = normalize_scale(req.get("scale", 1.0))
            except (ValueError, TypeError, OverflowError):
                return {"ok": False, "error": "Invalid model size"}
            _run_once(self.set_sprite_scale, scale)
            return {"ok": True, "scale": scale}
        if cmd == "model_add":
            cid = str(req.get("char") or "").lower()
            if cid not in CHARACTERS:
                return {"ok": False, "error": f"Unknown character: {cid}"}
            _run_once(self.toggle_character, cid, True)
            return {"ok": True, "added": cid}
        if cmd == "model_remove":
            cid = str(req.get("char") or "").lower()
            if cid not in CHARACTERS:
                return {"ok": False, "error": f"Unknown character: {cid}"}
            def _hide_one():
                if self._is_char_visible(cid):
                    self.toggle_character(cid, False)
            _run_once(_hide_one)
            return {"ok": True, "removed": cid}
        if cmd == "model_list":
            return {
                "ok": True,
                "mode": self.state.mode,
                "scale": self.state.sprite_scale,
                "glb_path": self.state.glb_path,
                "available_modes": ["2d", "pixel", "3d"],
                "characters": {
                    cid: {
                        "name": spec.name,
                        "visible": self._is_char_visible(cid),
                        "style": self.companions[cid].engine.style if cid in self.companions else self.state.char_styles.get(cid, "pixel"),
                        "size": [self.companions[cid].w, self.companions[cid].h] if cid in self.companions else list(CompanionWindow._dims_for(self.state.char_styles.get(cid, "pixel"), self.state.sprite_scale)),
                    }
                    for cid, spec in CHARACTERS.items()
                },
            }
        if cmd == "banter":
            _run_once(self.trigger_banter)
            return {"ok": True, "action": "banter"}
        if cmd == "hook":
            ev_name = str(req.get("event") or "idle")
            source = str(req.get("source") or "cli")
            detail = str(req.get("detail") or "")
            cwd = str(req.get("cwd") or "")
            _run_once(self.handle_external_hook, ev_name, source, detail, cwd)
            return {"ok": True, "hook": ev_name, "source": source}
        if cmd == "sessions":
            live = self.sessions.active_sessions()
            return {
                "ok": True,
                "stats": self.sessions.stats(),
                "sessions": [
                    {
                        "source": s.source,
                        "project": s.project,
                        "state": s.state,
                        "detail": s.detail,
                        "window_addr": s.window_addr,
                        "age": s.elapsed_str(),
                    }
                    for s in live
                ],
            }
        if cmd == "brain_scan":
            _run_once(self.trigger_brain_scan, True)
            return {"ok": True, "action": "brain_scan"}
        if cmd == "brain_status":
            return {"ok": True, "brain": self.brain.info()}
        if cmd == "window":
            mode = req.get("mode", self.state.window_mode)
            if mode not in ("walk", "sit", "off"):
                return {"ok": False, "error": "Expected walk, sit or off"}
            if "mode" in req:
                _run_once(self.set_window_mode, mode)
            comp = self.companions.get("clawd")
            walk = comp.engine.window_walk if comp else None
            return {"ok": True, "mode": mode, "pinned": self.state.pinned,
                    "stage": walk.stage if walk else None, "held": bool(comp and comp._pointer_down)}
        if cmd == "roam":
            rmode = req.get("area")
            _run_once(self.set_roam_mode, rmode)
            return {"ok": True, "action": "roam", "area": rmode or "toggle"}
        if cmd == "pin":
            en = req.get("enabled")
            _run_once(self.set_pinned, en)
            return {"ok": True, "pinned": (not self.state.pinned) if en is None else bool(en)}
        if cmd == "alerts":
            en = req.get("enabled")
            _run_once(self.set_alerts_enabled, en)
            return {"ok": True, "alerts_enabled": (not self.state.alerts_enabled) if en is None else bool(en)}
        if cmd == "ui_theme":
            tname = str(req.get("theme") or "frosted").lower()
            if tname not in UI_THEMES:
                return {"ok": False, "error": f"Unknown theme '{tname}'. Available: {', '.join(UI_THEMES)}"}
            _run_once(self.set_ui_theme, tname)
            return {"ok": True, "ui_theme": tname, "available_themes": list(UI_THEMES)}
        if cmd == "opacity":
            val = max(0.35, min(1.0, float(req.get("opacity", 0.92))))
            _run_once(self.set_sprite_opacity, val)
            return {"ok": True, "sprite_opacity": val}
        if cmd == "avoid":
            en = req.get("enabled")
            _run_once(self.set_avoid_content, en)
            return {"ok": True, "avoid_content": (not self.state.avoid_content) if en is None else bool(en)}
        if cmd == "fullscreen":
            en = req.get("enabled")
            _run_once(self.set_hide_on_fullscreen, en)
            return {"ok": True, "hide_on_fullscreen": (not self.state.hide_on_fullscreen) if en is None else bool(en)}
        if cmd == "theme":
            act = str(req.get("action") or "reload").lower()
            if act == "reload":
                _run_once(self.reload_theme, True)
            return {
                "ok": True,
                "ui_theme": self.state.ui_theme,
                "available_themes": list(UI_THEMES),
                "source": self._theme.source,
                "rounding": self._theme.rounding,
                "primary": self._theme.palette.get("primary"),
                "surface": self._theme.palette.get("surface_container_low"),
            }
        if cmd in ("gravity", "physics"):
            en = req.get("enabled")
            _run_once(self.set_physics_gravity, en)
            next_g = (not self.state.gravity_enabled) if en is None else bool(en)
            return {"ok": True, "physics": "gravity" if next_g else "float", "gravity_enabled": next_g}
        if cmd == "toss":
            if self.state.pinned:
                return {"ok": False, "error": "Unpin first with desk-ctl pin off."}
            vx = req.get("vx")
            vy = req.get("vy")
            vx_f = float(vx) if vx is not None else None
            vy_f = float(vy) if vy is not None else None
            _run_once(lambda: self._get_comp(target_char).toss(vx=vx_f, vy=vy_f))
            return {"ok": True, "action": "toss", "char": target_char}
        if cmd == "poke":
            def _do_poke():
                comp = self._get_comp(target_char)
                _, line = comp.engine.trigger_poke()
                comp.show_toast(line, duration_sec=3.0, style="speech")
                if not self.state.pinned:
                    comp.toss(vx=random.uniform(-180.0, 180.0), vy=-340.0, keep_mood=True)
            _run_once(_do_poke)
            return {"ok": True, "char": target_char}
        if cmd == "pose":
            mood_name = str(req.get("mood") or "happy").lower()
            try:
                mood = AgentMood(mood_name)
            except ValueError:
                return {"ok": False, "error": f"Unknown mood: {mood_name}"}
            dur = 0.0 if mood in (AgentMood.IDLE, AgentMood.SLEEPY) else 4.0
            def _apply_pose():
                self._get_comp(target_char).engine.set_mood(mood, duration=dur)
                self._sync_sleep_state()
            _run_once(_apply_pose)
            return {"ok": True, "char": target_char, "mood": mood.value}
        if cmd == "say":
            msg = str(req.get("text") or "").strip()
            if msg:
                _run_once(lambda: self._get_comp(target_char).show_toast(msg, duration_sec=4.5, style="speech"))
            return {"ok": True, "char": target_char}
        if cmd == "status":
            return {
                "ok": True,
                "mode": self.state.mode,
                "visible": any(c.is_visible() for c in self.companions.values()),
                "characters": {
                    cid: {
                        "visible": self._is_char_visible(cid),
                        "mood": self.companions[cid].engine.mood.value if cid in self.companions else "idle",
                        "margin_right": int(round(self.companions[cid].margin_right)) if cid in self.companions else self.state.positions.get(cid, {}).get("margin_right", 28),
                        "margin_bottom": int(round(self.companions[cid].margin_bottom)) if cid in self.companions else self.state.positions.get(cid, {}).get("margin_bottom", 18),
                    }
                    for cid in CHARACTERS
                },
                "active_speaker": self.active_speaker,
                "chat_open": self.chat_win.get_visible(),
                "dashboard_open": self.tools.board_visible(),
                "ui_theme": self.state.ui_theme,
                "window_mode": self.state.window_mode,
                "roam_enabled": self.state.roam_enabled,
                "roam_area": self.state.roam_area,
                "pinned": self.state.pinned,
                "avoid_content": self.state.avoid_content,
                "hide_on_fullscreen": self.state.hide_on_fullscreen,
                "alerts_enabled": self.state.alerts_enabled,
                "hidden_by_fullscreen": self._hidden_by_fullscreen,
                "sprite_opacity": self.state.sprite_opacity,
                "theme_source": self._theme.source,
                "theme_primary": self._theme.palette.get("primary"),
                "sessions": self.sessions.stats(),
                "personality": self.state.personality,
                "smart_dodge": self.state.smart_dodge,
                "input_guard": bool(self.tools.listener),
                "auto_sleep_minutes": self.state.auto_sleep,
                "pomodoro": self.tools.timer.label(),
                "snooze_remaining": max(0, math.ceil(self.state.snooze_until - time.time())),
                "sleeping": self._tick_id == 0 and not self._menu_open,
                "gravity_enabled": self.state.gravity_enabled,
                "hermes_online": self._hermes_online,
                "starting_run": self._starting_run,
                "active_run_id": self._active_run_id,
            }
        if cmd == "quit":
            _run_once(self.quit)
            return {"ok": True}
        return {"ok": False, "error": f"Unknown command: {cmd}"}

    def quit(self, *_args) -> None:
        self.tools.close_board()
        self._bg_stop.set()
        self._bg_awake.set()
        self._bg_screen_dirty.set()
        self._hypr_events.stop()
        if self._stream_cancel:
            self._stream_cancel.set()
        self.persist_positions()
        self.ipc.stop()
        Gtk.main_quit()

    def run(self) -> None:
        Gtk.main()
