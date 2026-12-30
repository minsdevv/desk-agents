"""Native GTK3 + GtkLayerShell + OpenGL 3D Reimu Desktop Overlay for Hyprland Wayland.

Ultra-lightweight (~40-65 MB RAM total):
  - Transparent Wayland layer-shell mascot window (KeyboardMode.NONE, never steals focus)
  - Companion speech-bubble chat & tool/approval drawer (KeyboardMode.ON_DEMAND when open)
  - Live Hermes Gateway SSE integration (/v1/runs, tool progress, inline approval)
"""

from __future__ import annotations

import logging
import math
import threading
import time
from typing import Any, Dict, List, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")

from gi.repository import Gdk, GLib, Gtk, GtkLayerShell, Pango

from desk_agents.animations import AgentMood, ReimuAnimator
from desk_agents.config import OverlayState, load_hermes_config, load_overlay_state, save_overlay_state
from desk_agents.gl_renderer import ReimuGLRenderer
from desk_agents.glb_loader import load_glb
from desk_agents.hermes_client import HermesClient, HermesEvent
from desk_agents.ipc import IpcServer

logger = logging.getLogger("desk_agents.ui")

_CSS = b"""
window.reimu-transparent {
    background-color: transparent;
}

.reimu-toast {
    background-color: rgba(24, 14, 18, 0.90);
    color: #fff6f0;
    border: 1.5px solid rgba(226, 62, 78, 0.85);
    border-radius: 14px;
    padding: 7px 12px;
    font-size: 12.5px;
    box-shadow: 0 4px 16px rgba(0, 0, 0, 0.45);
}

.reimu-toast-approval {
    background-color: rgba(34, 24, 12, 0.95);
    border-color: rgba(246, 188, 56, 0.95);
    color: #fff3d1;
}

.reimu-bubble-card {
    background-color: rgba(20, 13, 17, 0.93);
    color: #fbf4ee;
    border: 1.5px solid rgba(218, 54, 70, 0.78);
    border-radius: 16px;
    padding: 10px 12px;
    box-shadow: 0 10px 28px rgba(0, 0, 0, 0.52);
}

.reimu-header-title {
    color: #ffd7d9;
    font-weight: 700;
    font-size: 13.5px;
}

.reimu-status-badge {
    color: #e2b8be;
    font-size: 11px;
    padding: 2px 8px;
    border-radius: 999px;
    background-color: rgba(218, 54, 70, 0.22);
}

.reimu-status-ok {
    color: #a8f0c6;
    background-color: rgba(46, 160, 96, 0.22);
}

.reimu-status-warn {
    color: #ffe28a;
    background-color: rgba(235, 170, 32, 0.26);
}

.reimu-icon-btn {
    background: rgba(255, 255, 255, 0.06);
    color: #f4d8dc;
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 8px;
    padding: 2px 8px;
    min-height: 24px;
    min-width: 26px;
    font-size: 12px;
}

.reimu-icon-btn:hover {
    background: rgba(218, 54, 70, 0.34);
    border-color: rgba(235, 82, 96, 0.7);
}

.reimu-chat-scroll {
    background-color: rgba(12, 8, 11, 0.52);
    border-radius: 10px;
    border: 1px solid rgba(255, 255, 255, 0.07);
}

.reimu-msg-user {
    background-color: rgba(188, 42, 58, 0.34);
    color: #fff6f4;
    border-radius: 11px;
    padding: 7px 10px;
    margin: 4px 6px 4px 36px;
    font-size: 12.5px;
}

.reimu-msg-agent {
    background-color: rgba(255, 246, 240, 0.08);
    color: #f9eee8;
    border-left: 2.5px solid #e24254;
    border-radius: 10px;
    padding: 7px 10px;
    margin: 4px 20px 4px 6px;
    font-size: 12.5px;
}

.reimu-tool-bar {
    background-color: rgba(218, 54, 70, 0.16);
    border: 1px solid rgba(226, 72, 88, 0.42);
    border-radius: 9px;
    padding: 5px 9px;
    color: #ffd5da;
    font-size: 11.5px;
}

.reimu-approval-card {
    background-color: rgba(46, 30, 10, 0.94);
    border: 1.5px solid #f4b63c;
    border-radius: 11px;
    padding: 8px 10px;
    color: #fff4d6;
}

.reimu-approval-cmd {
    background-color: rgba(0, 0, 0, 0.45);
    color: #ffe299;
    border-radius: 6px;
    padding: 5px 8px;
    font-family: monospace;
    font-size: 11.5px;
}

.reimu-btn-approve {
    background: #2f9e5b;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 4px 10px;
    font-weight: 600;
    font-size: 11.5px;
}

.reimu-btn-approve:hover {
    background: #39b86c;
}

.reimu-btn-session {
    background: #c7861c;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 4px 10px;
    font-weight: 600;
    font-size: 11.5px;
}

.reimu-btn-deny {
    background: #b82937;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 4px 10px;
    font-weight: 600;
    font-size: 11.5px;
}

.reimu-input-entry {
    background-color: rgba(14, 9, 13, 0.88);
    color: #fff7f2;
    border: 1.5px solid rgba(255, 255, 255, 0.16);
    border-radius: 10px;
    padding: 6px 10px;
    font-size: 12.5px;
}

.reimu-input-entry:focus {
    border-color: #e4485a;
}

.reimu-send-btn {
    background: linear-gradient(135deg, #d82b3e, #a51828);
    color: #ffffff;
    border: none;
    border-radius: 10px;
    padding: 6px 14px;
    font-weight: 700;
    font-size: 12.5px;
}

.reimu-send-btn:hover {
    background: linear-gradient(135deg, #ee3b4f, #bd2032);
}

.reimu-stop-btn {
    background: #7b2430;
    color: #ffdce0;
    border: 1px solid #d94c5c;
    border-radius: 10px;
    padding: 6px 12px;
    font-weight: 700;
    font-size: 12px;
}
"""


def _run_once(fn, *args) -> None:
    def _wrapper() -> bool:
        fn(*args)
        return False

    GLib.idle_add(_wrapper)


def _apply_transparent_visual(win: Gtk.Window) -> None:
    screen = win.get_screen()
    visual = screen.get_rgba_visual()
    if visual is not None and screen.is_composited():
        win.set_visual(visual)
    win.set_app_paintable(True)
    win.get_style_context().add_class("reimu-transparent")


def _init_layer_window(
    win: Gtk.Window,
    namespace: str,
    layer: GtkLayerShell.Layer,
    keyboard_mode: GtkLayerShell.KeyboardMode,
) -> None:
    GtkLayerShell.init_for_window(win)
    GtkLayerShell.set_namespace(win, namespace)
    GtkLayerShell.set_layer(win, layer)
    GtkLayerShell.set_keyboard_mode(win, keyboard_mode)
    GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.RIGHT, True)
    GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.BOTTOM, True)
    GtkLayerShell.set_exclusive_zone(win, -1)


class ReimuDesktopApp:
    """Main desktop controller combining the 3D Reimu mascot, chat bubble, Hermes SSE, and IPC."""

    def __init__(self, glb_override: Optional[str] = None, start_open: bool = False) -> None:
        self.state: OverlayState = load_overlay_state()
        if glb_override:
            self.state.glb_path = glb_override

        self.hermes_cfg = load_hermes_config()
        self.hermes = HermesClient(self.hermes_cfg)
        self.scene = load_glb(self.state.glb_path)
        self.animator = ReimuAnimator()
        self.renderer = ReimuGLRenderer(self.scene)

        # Active run & approval state
        self._active_run_id: Optional[str] = None
        self._stream_cancel: Optional[threading.Event] = None
        self._streaming_label: Optional[Gtk.Label] = None
        self._streaming_buf: str = ""
        self._pending_approval: Optional[Dict[str, Any]] = None
        self._hermes_online: bool = False
        self._last_tick: float = time.monotonic()
        self._toast_hide_id: int = 0

        # Pointer drag state
        self._pointer_down: bool = False
        self._dragging: bool = False
        self._spin_dragging: bool = False
        self._drag_start_root: tuple[float, float] = (0.0, 0.0)
        self._drag_start_margins: tuple[int, int] = (self.state.margin_right, self.state.margin_bottom)
        self._drag_start_yaw: float = 0.0

        # Load CSS
        css = Gtk.CssProvider()
        css.load_from_data(_CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        # Build mascot & chat layer windows
        self._build_mascot_window()
        self._build_chat_window()
        self._update_positions()

        # Start IPC server for Hyprland keybinds & desk-ctl
        self.ipc = IpcServer(self._handle_ipc)
        self.ipc.start()

        # Deep-sleep timer handles (stopped completely when hidden -> 0.00% CPU!)
        self._frame_accum: float = 0.0
        self._tick_id: int = 0
        self._health_id: int = 0

        if self.state.visible:
            self.mascot_win.show_all()
            self.toast_box.hide()
        if start_open:
            self.show_chat(focus=True)
        self._sync_sleep_state()

    def _sync_sleep_state(self) -> None:
        awake = self.mascot_win.get_visible() or self.chat_win.get_visible() or self._active_run_id is not None
        if awake:
            if not self._tick_id:
                self._last_tick = time.monotonic()
                self._tick_id = GLib.timeout_add(33, self._on_animation_tick)
            if not self._health_id:
                self._check_hermes_health_async()
                self._health_id = GLib.timeout_add_seconds(20, self._periodic_health)
        else:
            if self._tick_id:
                GLib.source_remove(self._tick_id)
                self._tick_id = 0
            if self._health_id:
                GLib.source_remove(self._health_id)
                self._health_id = 0

    # ------------------------------------------------------------------
    # Window 1: 3D Reimu Transparent Mascot Overlay
    # ------------------------------------------------------------------

    def _build_mascot_window(self) -> None:
        self.mascot_win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.mascot_win.set_title("Reimu Agent")
        self.mascot_win.set_decorated(False)
        self.mascot_win.set_resizable(False)
        _apply_transparent_visual(self.mascot_win)
        _init_layer_window(
            self.mascot_win,
            namespace="desk-agents-mascot",
            layer=GtkLayerShell.Layer.TOP,
            keyboard_mode=GtkLayerShell.KeyboardMode.NONE,
        )
        self.mascot_win.connect("destroy", self.quit)

        root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.mascot_win.add(root_box)

        # Compact floating speech toast above Reimu's head (clamped to mascot width so it never clips chat card)
        self.toast_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.toast_box.set_halign(Gtk.Align.CENTER)
        self.toast_label = Gtk.Label(label="")
        self.toast_label.set_line_wrap(True)
        self.toast_label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.toast_label.set_max_width_chars(22)
        self.toast_label.set_xalign(0.5)
        self.toast_label.get_style_context().add_class("reimu-toast")
        self.toast_box.pack_start(self.toast_label, False, False, 0)
        root_box.pack_start(self.toast_box, False, False, 0)

        # 3D Hardware OpenGL Area inside EventBox for mouse capture
        self.gl_event_box = Gtk.EventBox()
        self.gl_event_box.set_visible_window(False)
        self.gl_event_box.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.SCROLL_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        self.gl_event_box.connect("button-press-event", self._on_mascot_press)
        self.gl_event_box.connect("button-release-event", self._on_mascot_release)
        self.gl_event_box.connect("motion-notify-event", self._on_mascot_motion)
        self.gl_event_box.connect("scroll-event", self._on_mascot_scroll)
        self.gl_event_box.connect("leave-notify-event", self._on_mascot_leave)

        self.gl_area = Gtk.GLArea()
        self.gl_area.set_size_request(self.state.mascot_width, self.state.mascot_height)
        self.gl_area.set_has_alpha(True)
        self.gl_area.set_has_depth_buffer(True)
        self.gl_area.set_auto_render(True)
        self.gl_area.connect("realize", self._on_gl_realize)
        self.gl_area.connect("unrealize", self._on_gl_unrealize)
        self.gl_area.connect("render", self._on_gl_render)

        self.gl_event_box.add(self.gl_area)
        root_box.pack_start(self.gl_event_box, True, True, 0)

    def _on_gl_realize(self, area: Gtk.GLArea) -> None:
        area.make_current()
        err = area.get_error()
        if err is not None:
            logger.error("GLArea realize error: %s", err)
            return
        try:
            self.renderer.init_gl()
        except Exception as exc:
            logger.exception("Failed to initialize OpenGL renderer: %s", exc)

    def _on_gl_unrealize(self, area: Gtk.GLArea) -> None:
        area.make_current()
        if area.get_error() is None:
            self.renderer.cleanup()

    def _on_gl_render(self, area: Gtk.GLArea, _ctx: Gdk.GLContext) -> bool:
        if area.get_error() is not None:
            return False
        alloc = area.get_allocation()
        scale = area.get_scale_factor() or 1
        pose = self._latest_pose
        self.renderer.render(alloc.width * scale, alloc.height * scale, pose)
        return True

    def _on_animation_tick(self) -> bool:
        now = time.monotonic()
        dt = now - self._last_tick
        self._last_tick = now
        self._latest_pose = self.animator.step(dt)
        if not self.mascot_win.get_visible() or not self.gl_area.get_realized():
            return True
        # Render at ~25fps when interacting/running, and ~8fps when calmly idling to save CPU
        active = self._dragging or self._active_run_id is not None or self.animator.mood != AgentMood.IDLE
        self._frame_accum += dt
        if (active and self._frame_accum >= 0.040) or self._frame_accum >= 0.125:
            self._frame_accum = 0.0
            self.gl_area.queue_draw()
        return True

    # ------------------------------------------------------------------
    # Window 2: Speech Bubble / Chat / Tool Progress / Approval Drawer
    # ------------------------------------------------------------------

    def _build_chat_window(self) -> None:
        self.chat_win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.chat_win.set_title("Reimu Chat")
        self.chat_win.set_decorated(False)
        self.chat_win.set_resizable(False)
        self.chat_win.set_size_request(370, 400)
        _apply_transparent_visual(self.chat_win)
        _init_layer_window(
            self.chat_win,
            namespace="desk-agents-chat",
            layer=GtkLayerShell.Layer.OVERLAY,
            keyboard_mode=GtkLayerShell.KeyboardMode.ON_DEMAND,
        )
        self.chat_win.connect("key-press-event", self._on_chat_key)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.get_style_context().add_class("reimu-bubble-card")
        self.chat_win.add(card)

        # Header
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        title = Gtk.Label(label="⛩ 博麗霊夢 · Reimu")
        title.get_style_context().add_class("reimu-header-title")
        header.pack_start(title, False, False, 0)

        self.status_badge = Gtk.Label(label="● Đang kiểm tra...")
        self.status_badge.get_style_context().add_class("reimu-status-badge")
        header.pack_start(self.status_badge, False, False, 4)

        btn_close = Gtk.Button(label="✕")
        btn_close.set_tooltip_text("Ẩn khung chat (Esc)")
        btn_close.get_style_context().add_class("reimu-icon-btn")
        btn_close.connect("clicked", lambda *_: self.hide_chat())
        header.pack_end(btn_close, False, False, 0)

        btn_new = Gtk.Button(label="＋")
        btn_new.set_tooltip_text("Phiên trò chuyện mới")
        btn_new.get_style_context().add_class("reimu-icon-btn")
        btn_new.connect("clicked", lambda *_: self._start_new_session())
        header.pack_end(btn_new, False, False, 0)
        card.pack_start(header, False, False, 0)

        # Chat messages scroll area
        self.chat_scroll = Gtk.ScrolledWindow()
        self.chat_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.chat_scroll.set_min_content_height(245)
        self.chat_scroll.get_style_context().add_class("reimu-chat-scroll")
        self.msg_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.msg_list.set_margin_top(6)
        self.msg_list.set_margin_bottom(6)
        self.chat_scroll.add(self.msg_list)
        card.pack_start(self.chat_scroll, True, True, 0)

        # Active tool indicator bar (hidden when idle)
        self.tool_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.tool_bar.get_style_context().add_class("reimu-tool-bar")
        self.tool_label = Gtk.Label(label="")
        self.tool_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.tool_label.set_xalign(0.0)
        self.tool_bar.pack_start(self.tool_label, True, True, 0)
        card.pack_start(self.tool_bar, False, False, 0)

        # Inline Approval Card (hidden unless Hermes sends approval.request)
        self.approval_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.approval_card.get_style_context().add_class("reimu-approval-card")

        self.approval_title = Gtk.Label(label="⚠ Reimu cần cậu duyệt lệnh trước khi chạy:")
        self.approval_title.set_xalign(0.0)
        self.approval_card.pack_start(self.approval_title, False, False, 0)

        self.approval_cmd = Gtk.Label(label="")
        self.approval_cmd.set_line_wrap(True)
        self.approval_cmd.set_xalign(0.0)
        self.approval_cmd.set_selectable(True)
        self.approval_cmd.get_style_context().add_class("reimu-approval-cmd")
        self.approval_card.pack_start(self.approval_cmd, False, False, 0)

        self.approval_reason = Gtk.Label(label="")
        self.approval_reason.set_line_wrap(True)
        self.approval_reason.set_xalign(0.0)
        self.approval_card.pack_start(self.approval_reason, False, False, 0)

        ap_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        b_once = Gtk.Button(label="✓ Duyệt 1 lần")
        b_once.get_style_context().add_class("reimu-btn-approve")
        b_once.connect("clicked", lambda *_: self._submit_approval("once"))

        b_sess = Gtk.Button(label="✓ Cả phiên")
        b_sess.get_style_context().add_class("reimu-btn-session")
        b_sess.connect("clicked", lambda *_: self._submit_approval("session"))

        b_deny = Gtk.Button(label="✕ Từ chối")
        b_deny.get_style_context().add_class("reimu-btn-deny")
        b_deny.connect("clicked", lambda *_: self._submit_approval("deny"))

        ap_btns.pack_start(b_once, True, True, 0)
        ap_btns.pack_start(b_sess, True, True, 0)
        ap_btns.pack_start(b_deny, True, True, 0)
        self.approval_card.pack_start(ap_btns, False, False, 0)
        card.pack_start(self.approval_card, False, False, 0)

        # Input row
        input_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.entry = Gtk.Entry()
        self.entry.set_placeholder_text("Ra lệnh hoặc hỏi Reimu... (Enter gửi, Esc ẩn)")
        self.entry.get_style_context().add_class("reimu-input-entry")
        self.entry.connect("activate", lambda *_: self._on_send_clicked())
        input_row.pack_start(self.entry, True, True, 0)

        self.send_btn = Gtk.Button(label="Gửi")
        self.send_btn.get_style_context().add_class("reimu-send-btn")
        self.send_btn.connect("clicked", lambda *_: self._on_send_clicked())
        input_row.pack_start(self.send_btn, False, False, 0)

        self.stop_btn = Gtk.Button(label="■ Dừng")
        self.stop_btn.get_style_context().add_class("reimu-stop-btn")
        self.stop_btn.connect("clicked", lambda *_: self._on_stop_clicked())
        input_row.pack_start(self.stop_btn, False, False, 0)
        card.pack_start(input_row, False, False, 0)

        # Greeting message
        self._append_message(
            "agent",
            "Hửm, chào cậu. Có dị biến hay việc gì trên máy Arch này cần ta xử lý thì cứ nói thẳng nhé.",
        )

    # ------------------------------------------------------------------
    # Positioning, Dragging, Cursor Tracking & Mouse Interactions
    # ------------------------------------------------------------------

    def _update_positions(self) -> None:
        mr = max(0, int(self.state.margin_right))
        mb = max(0, int(self.state.margin_bottom))
        GtkLayerShell.set_margin(self.mascot_win, GtkLayerShell.Edge.RIGHT, mr)
        GtkLayerShell.set_margin(self.mascot_win, GtkLayerShell.Edge.BOTTOM, mb)

        # Place chat bubble cleanly to the left of Reimu (or above if near left edge)
        bubble_mr = mr + self.state.mascot_width + 20
        bubble_mb = mb + 14
        display = Gdk.Display.get_default()
        if display and display.get_n_monitors() > 0:
            geom = display.get_monitor(0).get_geometry()
            if bubble_mr + 380 > geom.width:
                bubble_mr = max(12, mr - 120)
                bubble_mb = min(geom.height - 420, mb + self.state.mascot_height + 8)
        GtkLayerShell.set_margin(self.chat_win, GtkLayerShell.Edge.RIGHT, max(10, bubble_mr))
        GtkLayerShell.set_margin(self.chat_win, GtkLayerShell.Edge.BOTTOM, max(10, bubble_mb))

    def _on_mascot_press(self, _widget, ev: Gdk.EventButton) -> bool:
        if ev.button == 3:
            self._show_context_menu(ev)
            return True
        if ev.button == 1:
            self._pointer_down = True
            self._dragging = False
            self._spin_dragging = bool(ev.state & Gdk.ModifierType.SHIFT_MASK)
            self._drag_start_root = (ev.x_root, ev.y_root)
            self._drag_start_margins = (self.state.margin_right, self.state.margin_bottom)
            self._drag_start_yaw = self.animator._target_yaw_deg
            return True
        if ev.button == 2:
            _, line = self.animator.trigger_poke()
            self.show_toast(line, duration_sec=3.0)
            return True
        return False

    def _on_mascot_motion(self, widget, ev: Gdk.EventMotion) -> bool:
        alloc = widget.get_allocation()
        if alloc.width > 0 and alloc.height > 0:
            nx = (ev.x / alloc.width) * 2.0 - 1.0
            ny = (ev.y / alloc.height) * 2.0 - 1.0
            self.animator.set_look_target(nx, ny)

        if not self._pointer_down:
            return False

        dx = ev.x_root - self._drag_start_root[0]
        dy = ev.y_root - self._drag_start_root[1]
        if not self._dragging and math.hypot(dx, dy) > 6.0:
            self._dragging = True
            if not self._spin_dragging and self._active_run_id is None:
                self.animator.set_mood(AgentMood.DRAGGING)

        if self._dragging:
            if self._spin_dragging:
                self.animator._target_yaw_deg = self._drag_start_yaw + dx * 0.85
            else:
                # Moving mouse left increases RIGHT margin; moving up increases BOTTOM margin
                self.state.margin_right = max(0, int(self._drag_start_margins[0] - dx))
                self.state.margin_bottom = max(0, int(self._drag_start_margins[1] - dy))
                self._update_positions()
        return True

    def _on_mascot_release(self, _widget, ev: Gdk.EventButton) -> bool:
        if ev.button != 1 or not self._pointer_down:
            return False
        self._pointer_down = False
        was_dragging = self._dragging
        was_spin = self._spin_dragging
        self._dragging = False
        self._spin_dragging = False

        if was_dragging:
            if not was_spin:
                save_overlay_state(self.state)
                if self._active_run_id is None:
                    self.animator.set_mood(AgentMood.IDLE)
                self.show_toast("Chỗ mới này cũng thoáng đấy.", duration_sec=2.0)
        else:
            # Short click: toggle chat drawer or poke reaction
            if self.chat_win.get_visible():
                _, line = self.animator.trigger_poke()
                self.show_toast(line, duration_sec=2.6)
            else:
                self.animator.set_mood(AgentMood.HAPPY, duration=1.4)
                self.show_chat(focus=True)
        return True

    def _on_mascot_scroll(self, _widget, ev: Gdk.EventScroll) -> bool:
        # Scroll rotates 3D Reimu smoothly so you can inspect her 360°!
        if ev.direction == Gdk.ScrollDirection.UP:
            self.animator._target_yaw_deg += 18.0
        elif ev.direction == Gdk.ScrollDirection.DOWN:
            self.animator._target_yaw_deg -= 18.0
        return True

    def _on_mascot_leave(self, _widget, _ev) -> bool:
        self.animator.set_look_target(0.0, 0.0)
        return False

    def _show_context_menu(self, ev: Gdk.EventButton) -> None:
        menu = Gtk.Menu()

        def add_item(label: str, cb) -> None:
            it = Gtk.MenuItem(label=label)
            it.connect("activate", lambda *_: cb())
            menu.append(it)

        add_item("💬 Mở / ẩn khung chat", self.toggle_chat)
        add_item("✨ Phiên Hermes mới", self._start_new_session)
        add_item("🔄 Đặt lại góc xoay 3D", lambda: setattr(self.animator, "_target_yaw_deg", 0.0))
        add_item("📍 Về góc phải dưới", self._reset_position)

        pose_sub = Gtk.Menu()
        for mood_label, mood in (
            ("Idle (thư giãn)", AgentMood.IDLE),
            ("Happy (vui vẻ)", AgentMood.HAPPY),
            ("Thinking (suy nghĩ)", AgentMood.THINKING),
            ("Working (tung bùa)", AgentMood.WORKING),
            ("Annoyed (quạu)", AgentMood.ANNOYED),
        ):
            mi = Gtk.MenuItem(label=mood_label)
            mi.connect("activate", lambda *_, m=mood: self.animator.set_mood(m, duration=4.0))
            pose_sub.append(mi)
        pose_item = Gtk.MenuItem(label="🎭 Thử biểu cảm")
        pose_item.set_submenu(pose_sub)
        menu.append(pose_item)

        menu.append(Gtk.SeparatorMenuItem())
        add_item("👁 Ẩn Reimu (SUPER+R bật lại)", self.hide_all)
        add_item("⏻ Thoát Reimu Agent", self.quit)

        menu.show_all()
        menu.popup_at_pointer(ev)

    def _reset_position(self) -> None:
        self.state.margin_right = 28
        self.state.margin_bottom = 28
        self.animator._target_yaw_deg = 0.0
        self._update_positions()
        save_overlay_state(self.state)

    # ------------------------------------------------------------------
    # Visibility, Toast & Chat UI Helpers
    # ------------------------------------------------------------------

    def show_toast(self, text: str, duration_sec: float = 3.5, approval: bool = False) -> None:
        if self._toast_hide_id:
            GLib.source_remove(self._toast_hide_id)
            self._toast_hide_id = 0
        self.toast_label.set_text(text)
        ctx = self.toast_label.get_style_context()
        if approval:
            ctx.add_class("reimu-toast-approval")
        else:
            ctx.remove_class("reimu-toast-approval")
        if self.mascot_win.get_visible():
            self.toast_box.show_all()
        if duration_sec > 0:
            self._toast_hide_id = GLib.timeout_add(int(duration_sec * 1000), self._hide_toast)

    def _hide_toast(self) -> bool:
        self._toast_hide_id = 0
        self.toast_box.hide()
        return False

    def show_all_overlay(self) -> None:
        self.state.visible = True
        save_overlay_state(self.state)
        self.mascot_win.show_all()
        if not self.toast_label.get_text():
            self.toast_box.hide()
        self.animator.set_mood(AgentMood.HAPPY, duration=1.5)
        self._sync_sleep_state()

    def hide_all(self) -> None:
        self.state.visible = False
        save_overlay_state(self.state)
        self.chat_win.hide()
        self.mascot_win.hide()
        self._sync_sleep_state()

    def toggle_visible(self) -> None:
        if self.mascot_win.get_visible():
            self.hide_all()
        else:
            self.show_all_overlay()

    def show_chat(self, focus: bool = True) -> None:
        if not self.mascot_win.get_visible():
            self.show_all_overlay()
        self._update_positions()
        self.chat_win.show_all()
        if not self.tool_label.get_text():
            self.tool_bar.hide()
        if self._pending_approval is None:
            self.approval_card.hide()
        if self._active_run_id is None:
            self.stop_btn.hide()
        else:
            self.send_btn.hide()
        if focus:
            self.entry.grab_focus()

    def hide_chat(self) -> None:
        self.chat_win.hide()

    def toggle_chat(self) -> None:
        if self.chat_win.get_visible():
            self.hide_chat()
        else:
            self.show_chat(focus=True)

    def _on_chat_key(self, _widget, ev: Gdk.EventKey) -> bool:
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
        lbl.get_style_context().add_class("reimu-msg-user" if role == "user" else "reimu-msg-agent")
        self.msg_list.pack_start(lbl, False, False, 0)
        lbl.show()
        GLib.idle_add(self._scroll_to_bottom)
        return lbl

    def _scroll_to_bottom(self) -> bool:
        adj = self.chat_scroll.get_vadjustment()
        adj.set_value(adj.get_upper() - adj.get_page_size())
        return False

    def _set_status_badge(self, text: str, level: str = "normal") -> None:
        self.status_badge.set_text(text)
        ctx = self.status_badge.get_style_context()
        ctx.remove_class("reimu-status-ok")
        ctx.remove_class("reimu-status-warn")
        if level == "ok":
            ctx.add_class("reimu-status-ok")
        elif level == "warn":
            ctx.add_class("reimu-status-warn")

    # ------------------------------------------------------------------
    # Hermes Gateway Integration (/v1/runs, SSE, Tool Progress, Approval)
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
        if self._active_run_id is None:
            if ok:
                self._set_status_badge("● Hermes Online", "ok")
            else:
                self._set_status_badge("● Hermes Offline", "warn")
        return False

    def _start_new_session(self) -> None:
        self.state.session_id = None
        save_overlay_state(self.state)
        for child in list(self.msg_list.get_children()):
            self.msg_list.remove(child)
        self._append_message("agent", "Đã mở phiên mới. Nào, bắt đầu việc gì đây?")
        self.animator.set_mood(AgentMood.HAPPY, duration=1.5)

    def _on_send_clicked(self) -> None:
        prompt = self.entry.get_text().strip()
        if not prompt or self._active_run_id is not None:
            return
        self.entry.set_text("")
        self._append_message("user", prompt)
        self._streaming_buf = ""
        self._streaming_label = self._append_message("agent", "...")
        self.send_btn.hide()
        self.stop_btn.show()
        self._set_status_badge("● Đang suy nghĩ...", "warn")
        self.animator.set_mood(AgentMood.THINKING)
        self.show_toast("Để ta xem nào...", duration_sec=0.0)

        def _dispatch() -> None:
            sid = self.state.session_id
            if not sid:
                sid = self.hermes.create_session("Reimu Desktop")
                if sid:
                    self.state.session_id = sid
                    save_overlay_state(self.state)
            run_id, resolved_sid, err = self.hermes.start_run(prompt, session_id=sid)
            GLib.idle_add(self._on_run_started, run_id, resolved_sid, err)

        threading.Thread(target=_dispatch, daemon=True).start()

    def _on_run_started(self, run_id: Optional[str], sid: Optional[str], err: Optional[str]) -> bool:
        if sid and sid != self.state.session_id:
            self.state.session_id = sid
            save_overlay_state(self.state)
        if err or not run_id:
            self._finish_run_ui(error=err or "Không kết nối được Hermes Gateway.")
            return False

        self._active_run_id = run_id
        self._stream_cancel = self.hermes.stream_run_async(
            run_id,
            on_event=lambda ev: GLib.idle_add(self._on_hermes_event, ev),
            on_done=lambda stream_err: GLib.idle_add(self._on_stream_closed, run_id, stream_err),
        )
        return False

    def _on_hermes_event(self, ev: HermesEvent) -> bool:
        kind = ev.kind
        if kind == "reasoning.available":
            self.animator.set_mood(AgentMood.THINKING)
            self._set_status_badge("● Đang suy nghĩ...", "warn")

        elif kind == "tool.started":
            tool_name = ev.tool or "tool"
            preview = f" — {ev.preview[:64]}" if ev.preview else ""
            self.animator.set_mood(AgentMood.WORKING)
            self._set_status_badge(f"⚙ {tool_name}", "warn")
            self.tool_label.set_text(f"⚙ Đang chạy: {tool_name}{preview}")
            if self.chat_win.get_visible():
                self.tool_bar.show_all()
            self.show_toast(f"⚙ {tool_name}", duration_sec=0.0)

        elif kind == "tool.completed":
            tool_name = ev.tool or "tool"
            dur = ev.raw.get("duration")
            suffix = f" ({dur}s)" if dur is not None else ""
            if ev.raw.get("error"):
                self.tool_label.set_text(f"✕ {tool_name} báo lỗi{suffix}")
                self.animator.set_mood(AgentMood.ANNOYED, duration=1.5, return_to=AgentMood.THINKING)
            else:
                self.tool_label.set_text(f"✓ Xong {tool_name}{suffix}")
                self.animator.set_mood(AgentMood.THINKING)

        elif kind == "approval.request":
            self._pending_approval = {
                "run_id": ev.run_id or self._active_run_id,
                "request_id": ev.request_id,
                "command": ev.command or "(lệnh hệ thống)",
                "reason": ev.reason,
                "choices": ev.choices,
            }
            self.animator.set_mood(AgentMood.APPROVAL)
            self._set_status_badge("⚠ Chờ duyệt lệnh!", "warn")
            self.approval_cmd.set_text(self._pending_approval["command"])
            self.approval_reason.set_text(self._pending_approval["reason"] or "Hermes yêu cầu xác nhận trước khi thực thi.")
            self.show_toast("⚠ Có lệnh cần cậu duyệt!", duration_sec=0.0, approval=True)
            self.show_chat(focus=False)
            self.approval_card.show_all()

        elif kind == "approval.responded":
            self._pending_approval = None
            self.approval_card.hide()
            self.animator.set_mood(AgentMood.WORKING)
            self._set_status_badge("● Đang thực thi...", "warn")

        elif kind == "message.interim":
            if ev.text and not ev.raw.get("already_streamed"):
                self.show_toast(ev.text[:80], duration_sec=3.5)

        elif kind == "message.delta":
            if ev.delta:
                self._streaming_buf += ev.delta
                if self._streaming_label is not None:
                    self._streaming_label.set_text(self._streaming_buf)
                    GLib.idle_add(self._scroll_to_bottom)
                self.animator.set_mood(AgentMood.TALKING)
                self._set_status_badge("● Reimu đang nói...", "ok")

        elif kind == "run.completed":
            final_text = ev.text or self._streaming_buf or "(Đã hoàn thành)"
            self._finish_run_ui(final_text=final_text)

        elif kind in ("run.failed", "run.interrupted"):
            self._finish_run_ui(error=ev.error or "Tác vụ bị lỗi hoặc gián đoạn.")

        elif kind == "run.cancelled":
            self._finish_run_ui(final_text=self._streaming_buf or "(Đã dừng tác vụ theo yêu cầu.)")

        return False

    def _on_stream_closed(self, run_id: str, stream_err: Optional[str]) -> bool:
        if self._active_run_id == run_id:
            if stream_err:
                self._finish_run_ui(error=f"Mất kết nối stream: {stream_err}")
            else:
                self._finish_run_ui(final_text=self._streaming_buf or "(Hoàn tất)")
        return False

    def _finish_run_ui(self, final_text: Optional[str] = None, error: Optional[str] = None) -> None:
        self._active_run_id = None
        self._stream_cancel = None
        self._pending_approval = None
        self.approval_card.hide()
        self.tool_bar.hide()
        self.tool_label.set_text("")
        self.stop_btn.hide()
        self.send_btn.show()

        if error:
            if self._streaming_label is not None:
                self._streaming_label.set_text(f"⚠ {error}")
            else:
                self._append_message("agent", f"⚠ {error}")
            self.animator.set_mood(AgentMood.ANNOYED, duration=3.0, return_to=AgentMood.IDLE)
            self._set_status_badge("● Có lỗi", "warn")
            self.show_toast("Hừm, gặp trục trặc rồi...", duration_sec=3.5)
        else:
            txt = (final_text or "").strip()
            if self._streaming_label is not None:
                self._streaming_label.set_text(txt)
            elif txt:
                self._append_message("agent", txt)
            self.animator.set_mood(AgentMood.HAPPY, duration=2.4, return_to=AgentMood.IDLE)
            self._set_status_badge("● Hermes Online", "ok")
            snippet = txt.splitlines()[0][:64] if txt else "Xong rồi đấy!"
            self.show_toast(snippet, duration_sec=4.0)

        self._streaming_label = None
        GLib.idle_add(self._scroll_to_bottom)

    def _submit_approval(self, choice: str) -> None:
        ap = self._pending_approval
        if not ap or not ap.get("run_id"):
            return
        run_id = ap["run_id"]
        req_id = ap.get("request_id") or None
        self.approval_card.hide()
        self._pending_approval = None
        self.show_toast("Đã gửi quyết định cho Hermes.", duration_sec=2.0)

        def _send() -> None:
            ok, msg = self.hermes.resolve_approval(run_id, choice, request_id=req_id)
            if not ok:
                GLib.idle_add(self.show_toast, f"Lỗi duyệt: {msg}", 4.0)

        threading.Thread(target=_send, daemon=True).start()

    def _on_stop_clicked(self) -> None:
        run_id = self._active_run_id
        if not run_id:
            return
        if self._stream_cancel:
            self._stream_cancel.set()

        def _stop() -> None:
            self.hermes.stop_run(run_id)

        threading.Thread(target=_stop, daemon=True).start()
        self._finish_run_ui(final_text=self._streaming_buf or "(Đã dừng tác vụ.)")

    # ------------------------------------------------------------------
    # IPC Command Handler (for Hyprland keybinds & desk-ctl)
    # ------------------------------------------------------------------

    def _handle_ipc(self, req: Dict[str, Any]) -> Dict[str, Any]:
        cmd = str(req.get("cmd") or "").strip().lower()
        if cmd == "toggle":
            _run_once(self.toggle_visible)
            return {"ok": True, "action": "toggle"}
        if cmd == "show":
            _run_once(self.show_all_overlay)
            return {"ok": True, "action": "show"}
        if cmd == "hide":
            _run_once(self.hide_all)
            return {"ok": True, "action": "hide"}
        if cmd == "chat":
            _run_once(self.toggle_chat)
            return {"ok": True, "action": "chat"}
        if cmd == "poke":
            def _do_poke():
                _, line = self.animator.trigger_poke()
                self.show_toast(line, duration_sec=3.0)
            _run_once(_do_poke)
            return {"ok": True, "action": "poke"}
        if cmd == "pose":
            mood_name = str(req.get("mood") or "happy").lower()
            try:
                mood = AgentMood(mood_name)
            except ValueError:
                return {"ok": False, "error": f"Unknown mood: {mood_name}"}
            _run_once(lambda: self.animator.set_mood(mood, duration=4.0))
            return {"ok": True, "mood": mood.value}
        if cmd == "say":
            msg = str(req.get("text") or "").strip()
            if msg:
                _run_once(lambda: self.show_toast(msg, duration_sec=4.5))
            return {"ok": True}
        if cmd == "model_set":
            style = str(req.get("style") or "3d").lower()
            if style in ("2d", "pixel"):
                self.state.mode = style
                save_overlay_state(self.state)
                return {"ok": True, "mode": style, "restart_needed": True}
            return {"ok": True, "mode": "3d"}
        if cmd == "model_list":
            return {
                "ok": True,
                "mode": "3d",
                "glb_path": self.state.glb_path,
                "available_modes": ["2d", "pixel", "3d"],
            }
        if cmd == "status":
            return {
                "ok": True,
                "visible": self.mascot_win.get_visible(),
                "chat_open": self.chat_win.get_visible(),
                "mood": self.animator.mood.value,
                "hermes_online": self._hermes_online,
                "active_run_id": self._active_run_id,
                "session_id": self.state.session_id,
            }
        if cmd == "quit":
            GLib.idle_add(self.quit)
            return {"ok": True}
        return {"ok": False, "error": f"Unknown command: {cmd}"}

    def quit(self, *_args) -> None:
        if self._stream_cancel:
            self._stream_cancel.set()
        self.ipc.stop()
        Gtk.main_quit()

    def run(self) -> None:
        self._latest_pose = self.animator.step(0.0)
        Gtk.main()
