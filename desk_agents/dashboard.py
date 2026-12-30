"""On-demand dashboard using the existing session tracker, no extra process."""

import time
import threading

from desk_agents.providers import PROVIDERS, Refills
from desk_agents.quota import display, read_quota

from gi.repository import Gdk, GLib, Gtk, GtkLayerShell, Pango


class Dashboard:
    def __init__(self, tools):
        from desk_agents.ui_2d import _apply_transparent, _init_layer
        self.tools = tools
        self.app = tools.app
        self.source = 0
        self.signature = None
        win = self.win = Gtk.Window()
        win.set_title("Desk Agents Dashboard")
        win.set_decorated(False)
        win.set_resizable(False)
        _apply_transparent(win)
        _init_layer(win, namespace="desk-agents-chat", layer=GtkLayerShell.Layer.OVERLAY,
                    kbd=GtkLayerShell.KeyboardMode.ON_DEMAND)
        win.connect("delete-event", lambda *_: self.close())
        win.connect("key-press-event", lambda _, ev: ev.keyval == Gdk.KEY_Escape and self.close())
        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.card.get_style_context().add_class("chat-card-clawd")
        self.card.get_style_context().add_class("dashboard")
        win.add(self.card)
        header = Gtk.Box(spacing=6)
        header.pack_start(self.label("✳  Agent dashboard", "board-title"), True, True, 0)
        header.add(self.button("×", self.close))
        self.card.add(header)
        self.stats = self.label("", "board-meta")
        self.card.add(self.stats)
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        self.scroll.add(self.rows)
        self.card.add(self.scroll)
        self.card.add(Gtk.Separator())
        quota_header = Gtk.Box(spacing=5)
        quota_header.pack_start(self.label("Quota left", "board-title"), True, True, 0)
        self.checked = self.label("", "board-meta")
        quota_header.add(self.checked)
        self.reload = self.button("↻ Refresh", self.load_quota)
        quota_header.add(self.reload)
        self.card.add(quota_header)
        grid = Gtk.Grid(column_spacing=6, row_spacing=6)
        self.cells = {}
        self.refills = Refills()
        self.optional = {}
        for col, title in enumerate(("Provider", "5 hours", "Week")):
            label = self.label(title, "board-meta")
            label.set_hexpand(True)
            grid.attach(label, col, 0, 1, 1)
        for row, name in enumerate(PROVIDERS, 1):
            provider = self.label(name, "board-meta")
            if row == 1:
                self.codex_label = provider
            elif name == "Claude Code":
                provider.set_tooltip_text("Claude Code · statusLine rate limits")
            elif name.startswith("AGY"):
                provider.set_tooltip_text("Antigravity model group · agy usage")
            grid.attach(provider, 0, row, 1, 1)
            for col, key in enumerate(("5h", "week"), 1):
                cell = self.label("", "board-meta")
                grid.attach(cell, col, row, 1, 1)
                self.cells[name, key] = cell
            if row > 4:
                self.optional[name] = [provider, self.cells[name, "5h"], self.cells[name, "week"]]
                for widget in self.optional[name]:
                    widget.set_no_show_all(True)
        self.budget = self.label("", "board-meta")
        self.budget.set_no_show_all(True)
        grid.attach(self.budget, 0, len(PROVIDERS)+1, 3, 1)
        self.card.add(grid)
        self.card.add(Gtk.Separator())
        self.quota = None
        self.next_check = 0
        self.clock = self.label("", "board-title")
        self.card.add(self.clock)
        self.progress = Gtk.ProgressBar()
        self.progress.set_no_show_all(True)
        self.card.add(self.progress)
        self.buttons = Gtk.Box(spacing=6, homogeneous=True)
        self.card.add(self.buttons)
        self.controls = None

    @staticmethod
    def label(text, style=""):
        label = Gtk.Label(label=text, xalign=0)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_max_width_chars(44)
        if style:
            label.get_style_context().add_class(style)
        return label

    @staticmethod
    def button(text, fn):
        button = Gtk.Button(label=text)
        button.get_style_context().add_class("desk-control")
        button.connect("clicked", lambda *_: fn())
        return button

    def load_quota(self):
        if not self.reload.get_sensitive():
            return
        self.reload.set_sensitive(False)
        self.checked.set_text("Checking…")

        def worker():
            result = None
            try:
                result = read_quota(lambda stamp, row: GLib.idle_add(self.apply_codex, stamp, row))
            finally:
                GLib.idle_add(self.apply_quota, result)

        threading.Thread(target=worker, daemon=True).start()

    def apply_codex(self, stamp, row):
        if not self.quota:
            self.quota = {"remaining": {}}
        self.quota["remaining"]["Codex"] = row
        self.codex_label.set_tooltip_text(
            time.strftime("Local report · %d/%m %H:%M", time.localtime(stamp))
            if stamp else "No recent Codex report")
        self.render_quota()

    def apply_quota(self, result):
        self.quota = result
        rows = result["remaining"] if result else {}
        for name, widgets in self.optional.items():
            for widget in widgets:
                widget.set_visible(bool(rows.get(name)))
        self.budget.set_visible("OpenRouter" in rows)
        self.budget.set_text("OpenRouter budget   " + display(rows.get("OpenRouter", {}).get("budget"), time.time()))
        events = self.refills.update(rows)
        if events:
            self.app._notify_alert_async("Quota full · 100%", ", ".join(events))
        self.next_check = time.monotonic() + 120
        self.reload.set_sensitive(True)
        self.checked.set_text(time.strftime("Checked %H:%M", time.localtime(result["checked_at"]))
                              if result and any(result["remaining"].values()) else "Unavailable")
        self.render_quota()

    def render_quota(self):
        now = time.time()
        for (name, key), cell in self.cells.items():
            value = self.quota and self.quota["remaining"].get(name, {}).get(key)
            text = display(value, now)
            if text != cell.get_text():
                cell.set_text(text)
                cell.set_tooltip_text("No current quota report" if text == "—" else
                                      "Remaining · local reset time" if value[1] else "Reset time unavailable")
                ctx = cell.get_style_context()
                if text != "—" and value[0] <= 15:
                    ctx.add_class("quota-low")
                else:
                    ctx.remove_class("quota-low")

    def open(self):
        self.app.hide_chat()
        w, h = self.app.monitor_size()
        self.win.set_size_request(min(w-32, 410), -1)
        GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.RIGHT, 16)
        GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.BOTTOM, 20)
        self.win.show_all()
        self.refresh()
        if not self.source:
            self.source = GLib.timeout_add_seconds(1, self.refresh)

    def close(self):
        if self.source:
            GLib.source_remove(self.source)
            self.source = 0
        if self.win.get_visible():
            self.win.hide()
            self.app._bg_screen_dirty.set()
        return True

    def jump(self, session):
        self.close()
        self.app._jump_to_session(session)

    def refresh(self):
        if not self.win.get_visible():
            return False
        if time.monotonic() >= self.next_check:
            self.load_quota()
        self.render_quota()
        ctx = self.card.get_style_context()
        if self.app.state.ui_theme == "matcha-paper":
            ctx.add_class("matcha")
        else:
            ctx.remove_class("matcha")
        live = self.app.sessions.active_sessions()
        busy = sum(s.state in ("working", "thinking") for s in live)
        pending = sum(s.state == "approval" for s in live)
        done = sum(s.state == "done" for s in live)
        self.stats.set_text(f"{busy} busy   ·   {pending} waiting   ·   {done} done")
        signature = [(id(s), s.key, s.state, s.detail) for s in live]
        if signature != self.signature:
            self.signature = signature
            for widget in self.rows.get_children():
                widget.destroy()
            self.timestamps = []
            if not live:
                self.rows.add(self.label("Waiting for the first agent event…"))
            for s in live:
                btn = Gtk.Button()
                btn.get_style_context().add_class("board-row")
                btn.connect("clicked", lambda _, session=s: self.jump(session))
                btn.set_tooltip_text("Focus terminal · " + (s.project or s.display_name))
                lines = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
                title = Gtk.Box(spacing=4)
                title.pack_start(self.label(f"{s.icon}  {s.display_name}   {s.project}"), True, True, 0)
                stamp = self.label("", "board-meta")
                title.pack_end(stamp, False, False, 0)
                self.timestamps.append((s, stamp))
                lines.add(title)
                detail = " ".join(s.detail.split())[:80] or "—"
                lines.add(self.label(f"{s.state.upper()}   {detail}", "board-meta"))
                if s.state in ("approval", "error"):
                    btn.get_style_context().add_class("attention")
                btn.add(lines)
                self.rows.add(btn)
            self.scroll.set_min_content_height(min(max(45, len(live)*56), 320,
                                                    max(70, self.app.monitor_size()[1]-530)))
            self.rows.show_all()
        for session, stamp in self.timestamps:
            stamp.set_text(session.elapsed_str() + " ago")
        timer = self.tools.timer
        label = timer.label() if timer.phase != "idle" else "Pomodoro"
        self.clock.set_text(f"{label}   ·   {timer.completed} completed")
        self.progress.set_visible(timer.phase != "idle")
        if timer.phase != "idle":
            duration = timer.rest if timer.phase == "break" else timer.duration
            self.progress.set_fraction(max(0, 1 - timer.remaining(int(time.time())) / duration))
        mode = "idle" if timer.phase == "idle" else ("resume" if timer.paused else "pause")
        if mode != self.controls:
            self.controls = mode
            for widget in self.buttons.get_children():
                widget.destroy()
            options = (("15 / 5", "15"), ("25 / 5", "25"), ("50 / 10", "50")) if mode == "idle" else (
                (mode.title(), mode), ("Stop", "stop"))
            for title, action in options:
                button = self.button(title, lambda key=action: self.tools.focus(key))
                if mode == "idle":
                    button.set_tooltip_text("Focus / break in minutes")
                self.buttons.add(button)
            self.buttons.show_all()
        return True
