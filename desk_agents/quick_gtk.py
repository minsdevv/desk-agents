"""Small, transient layer anchored to the companion on Wayland."""
import time
from gi.repository import Gtk, Gdk, GLib, GtkLayerShell
from desk_agents.quick import actions, SIDE, DIAMETER


def open_wheel(comp, window_factory=Gtk.Window):
    from desk_agents.ui_2d import _apply_transparent, _init_layer
    app = comp.app
    if app._active_menu is not None:
        return False
    win = window_factory()
    win.set_decorated(False)
    win.set_resizable(False)
    _apply_transparent(win)
    _init_layer(win, namespace="desk-agents-quick", layer=GtkLayerShell.Layer.OVERLAY,
                kbd=GtkLayerShell.KeyboardMode.ON_DEMAND)
    display = Gdk.Display.get_default()
    monitor = display.get_monitor_at_window(comp.win.get_window())
    if monitor:
        GtkLayerShell.set_monitor(win, monitor)
    width, height = app.monitor_size()
    for edge, margin, limit in (
        (GtkLayerShell.Edge.RIGHT, comp.margin_right + comp.w/2, width),
        (GtkLayerShell.Edge.BOTTOM, comp.margin_bottom + comp.h/2, height),
    ):
        GtkLayerShell.set_margin(win, edge, max(8, min(limit-SIDE-8, round(margin-SIDE/2))))
    frame = Gtk.Fixed()
    frame.set_size_request(SIDE, SIDE)
    frame.get_style_context().add_class("quick-wheel")
    win.add(frame)

    def close(*args):
        nonlocal timeout
        if timeout:
            GLib.source_remove(timeout)
            timeout = 0
        if app._active_menu is win:
            app._active_menu = None
            app._menu_open = False
            comp._last_dodge_at = max(comp._last_dodge_at, time.monotonic()+2.5)
            app._bg_screen_dirty.set()
            app._set_tick_rate(app._desired_tick_ms())
        win.destroy()
        return False

    def select(_, action):
        close()
        if action in ("25", "pause", "resume"):
            app.tools.focus(action)
        elif action != "close":
            app.tools.show_board(action)

    for label, action, x, y in actions(app.tools.timer):
        button = Gtk.Button(label=label)
        button.set_size_request(DIAMETER, DIAMETER)
        if action == "close":
            button.get_style_context().add_class("wheel-close")
        button.connect("clicked", select, action)
        frame.put(button, x, y)
    app._active_menu = win
    app._menu_open = True
    app._set_tick_rate(app._desired_tick_ms())
    app._bg_screen_dirty.set()
    timeout = GLib.timeout_add_seconds(9, close)
    win.connect("key-press-event", lambda _, ev: ev.keyval == Gdk.KEY_Escape and not close())
    win.connect("delete-event", close)
    win.show_all()
    return False
