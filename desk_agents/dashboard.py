"""On-demand dashboard using the existing session tracker, no extra process."""

import time
import threading

from desk_agents.providers import PROVIDERS
from desk_agents import release, __version__
from desk_agents.centers import QuotaCenter
from desk_agents.config import save_overlay_state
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
        self.stack = Gtk.Stack()
        self.stack.set_homogeneous(False)
        switcher = Gtk.StackSwitcher(stack=self.stack, homogeneous=True)
        self.card.add(switcher)
        self.card.add(self.stack)
        home = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        self.stack.add_titled(home, "home", "Overview")
        self.stats = self.label("", "board-meta")
        home.add(self.stats)
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        self.scroll.add(self.rows)
        home.add(self.scroll)
        home.add(Gtk.Separator())
        quota_header = Gtk.Box(spacing=5)
        quota_header.pack_start(self.label("Quota left", "board-title"), True, True, 0)
        self.checked = self.label("", "board-meta")
        quota_header.add(self.checked)
        self.reload = self.button("↻ Refresh", self.load_quota)
        quota_header.add(self.reload)
        home.add(quota_header)
        grid = Gtk.Grid(column_spacing=6, row_spacing=6)
        self.cells = {}
        self.center = QuotaCenter()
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
        home.add(grid)
        home.add(Gtk.Separator())
        self.quota = None
        self.next_check = 0
        self.clock = self.label("", "board-title")
        home.add(self.clock)
        self.progress = Gtk.ProgressBar()
        self.progress.set_no_show_all(True)
        home.add(self.progress)
        self.buttons = Gtk.Box(spacing=6, homogeneous=True)
        home.add(self.buttons)
        self.controls = None
        self.detail = self.text_page("quota", "Quota", "Remaining · time to reset", "Refresh", self.load_quota)
        self.history = self.text_page("alerts", "Alerts", "Recent alerts · this session", "Clear", self.clear_history)
        self.build_settings()
        self.stack.connect("notify::visible-child", lambda *_: self.render_pages())

    def text_page(self, key, title, caption, action, fn):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        header = Gtk.Box(spacing=4)
        header.pack_start(self.label(caption, "board-meta"), True, True, 0)
        button = self.button(action, fn)
        if key == "quota":
            self.detail_reload = button
        header.add(button)
        page.add(header)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_min_content_height(min(310, max(120, self.app.monitor_size()[1]-260)))
        text = Gtk.Label(xalign=0, yalign=0, selectable=True)
        text.set_line_wrap(True)
        text.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        text.set_max_width_chars(44)
        text.get_style_context().add_class("center-text")
        scroll.add(text)
        page.add(scroll)
        self.stack.add_titled(page, key, title)
        return text

    def clear_history(self):
        self.tools.notifications.clear()
        self.render_pages()

    def render_pages(self):
        page = self.stack.get_visible_child_name()
        notices = self.tools.notifications
        if page == "alerts" and self.win.get_visible():
            notices.unread = 0
            text = notices.text()
            if self.history.get_text() != text:
                self.history.set_text(text)
        title = f"Alerts · {notices.unread}" if notices.unread else "Alerts"
        tab = self.stack.get_child_by_name("alerts")
        if self.stack.child_get_property(tab, "title") != title:
            self.stack.child_set_property(tab, "title", title)
        if page == "quota":
            text = self.center.text((self.quota or {}).get("remaining", {}), time.time())
            if self.detail.get_text() != text:
                self.detail.set_text(text)

    def build_settings(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.stack.add_titled(page, "settings", "Settings")
        self.inputs = {}
        self.syncing = False
        self.delays = {}
        for key, label, low, high in (("sprite_scale", "Size", 45, 300),
                                      ("sprite_opacity", "Opacity", 35, 100),
                                      ("quota_warning", "Low quota · 0 disables", 0, 50)):
            page.add(self.label(label, "board-meta"))
            scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, low, high, 1)
            scale.set_value_pos(Gtk.PositionType.RIGHT)
            scale.set_digits(0)
            scale.connect("format-value", lambda _, value: f"{value:.0f}%")
            scale.connect("value-changed", self.adjust, key)
            self.inputs[key] = scale
            page.add(scale)
        for key, label in (("alerts_enabled", "Agent and quota alerts"),
                           ("compact_focus", "Shrink during focus sessions"),
                           ("power_saver", "Power saver · fewer animation frames"),
                           ("remember_workspaces", "Remember size and position per workspace"),
                           ("hide_on_fullscreen", "Hide in fullscreen")):
            toggle = Gtk.CheckButton(label=label)
            toggle.connect("toggled", self.adjust, key)
            self.inputs[key] = toggle
            page.add(toggle)
        row = Gtk.Box(spacing=5)
        auto = Gtk.CheckButton(label="Daily GitHub check")
        auto.connect("toggled", self.adjust, "update_checks")
        self.inputs["update_checks"] = auto
        row.pack_start(auto, True, True, 0)
        self.new_release = ""
        self.update_btn = self.button(f"Check · v{__version__}", self.release_action)
        row.add(self.update_btn)
        page.add(row)
        page.add(self.label("Changes save automatically.", "board-meta"))

    def release_action(self):
        if self.new_release:
            Gtk.show_uri_on_window(self.win, release.RELEASES, Gdk.CURRENT_TIME)
        else:
            self.check_release()

    def check_release(self):
        if not self.update_btn.get_sensitive():
            return
        self.update_btn.set_sensitive(False)
        self.update_btn.set_label("Checking…")
        release.check_async(lambda tag: GLib.idle_add(self.release_result, tag))

    def release_result(self, tag):
        self.update_btn.set_sensitive(True)
        self.update_btn.set_label(release.status(tag))
        if tag is not None:
            self.app.state.checked_release = int(time.time())
            save_overlay_state(self.app.state)
        if tag and tag != self.new_release:
            self.app._notify_alert_async("Update available", f"Desk Agents {tag} · open Settings")
        self.new_release = tag

    def sync_settings(self):
        self.syncing = True
        for key, widget in self.inputs.items():
            value = getattr(self.app.state, key)
            if isinstance(widget, Gtk.Scale):
                widget.set_value(round(value*100) if key.startswith("sprite_") else value)
            else:
                widget.set_active(value)
        self.syncing = False

    def adjust(self, widget, key):
        if self.syncing:
            return
        if key in self.delays:
            GLib.source_remove(self.delays.pop(key))
        if isinstance(widget, Gtk.Scale):
            self.delays[key] = GLib.timeout_add(130, self.apply_setting, key)
        else:
            self.apply_setting(key)

    def apply_setting(self, key):
        self.delays.pop(key, None)
        widget = self.inputs[key]
        value = round(widget.get_value()) if isinstance(widget, Gtk.Scale) else widget.get_active()
        if key == "sprite_scale":
            self.app.set_sprite_scale(value/100)
        elif key == "sprite_opacity":
            self.app.set_sprite_opacity(value/100)
        elif key == "alerts_enabled":
            self.app.set_alerts_enabled(value)
        elif key == "hide_on_fullscreen":
            self.app.set_hide_on_fullscreen(value)
        else:
            setattr(self.app.state, key, value)
            if key == "compact_focus":
                self.app.update_display_scale()
                return False
            if key == "update_checks" and value:
                self.tools.check_daily()
            if key == "remember_workspaces":
                self.app._bg_screen_dirty.set()
            save_overlay_state(self.app.state)
        return False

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
        self.detail_reload.set_sensitive(False)
        self.detail_reload.set_label("Checking…")
        self.checked.set_text("Checking…")

        def worker():
            result = None
            try:
                result = read_quota(on_partial=lambda rows: GLib.idle_add(self.partial_rows, rows))
            finally:
                GLib.idle_add(self.apply_quota, result)

        threading.Thread(target=worker, daemon=True).start()

    def partial_rows(self, rows):
        self.quota = {"remaining": {**(self.quota or {}).get("remaining", {}), **rows}}
        self.render_quota()

    def apply_quota(self, result):
        stamp = result and result.get("codex_reported_at")
        self.codex_label.set_tooltip_text(
            time.strftime("Local report · %d/%m %H:%M", time.localtime(stamp))
            if stamp else "No recent Codex report")
        self.quota = result
        rows = result["remaining"] if result else {}
        for name, widgets in self.optional.items():
            for widget in widgets:
                widget.set_visible(bool(rows.get(name)))
        self.budget.set_visible("OpenRouter" in rows)
        self.budget.set_text("OpenRouter budget   " + display(rows.get("OpenRouter", {}).get("budget"), time.time()))
        for title, body in self.center.observe(rows, self.app.state.quota_warning, time.time()):
            self.app._notify_alert_async(title, body)
        self.next_check = time.monotonic() + 120
        self.reload.set_sensitive(True)
        self.detail_reload.set_sensitive(True)
        self.detail_reload.set_label("Refresh")
        self.checked.set_text(time.strftime("Checked %H:%M", time.localtime(result["checked_at"]))
                              if result and any(result["remaining"].values()) else "Unavailable")
        self.render_quota()

    def render_quota(self):
        self.render_pages()
        now = time.time()
        for (name, key), cell in self.cells.items():
            value = self.quota and self.quota["remaining"].get(name, {}).get(key)
            text = display(value, now)
            low = bool(text != "—" and self.app.state.quota_warning and value[0] <= self.app.state.quota_warning)
            ctx = cell.get_style_context()
            if text != cell.get_text() or low != ctx.has_class("quota-low"):
                cell.set_text(text)
                cell.set_tooltip_text("No current quota report" if text == "—" else
                                      "Remaining · local reset time" if value[1] else "Reset time unavailable")
                if low:
                    ctx.add_class("quota-low")
                else:
                    ctx.remove_class("quota-low")

    def open(self, page="home"):
        self.app.hide_chat()
        w, h = self.app.monitor_size()
        self.win.set_size_request(min(w-32, 410), -1)
        GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.RIGHT, 16)
        GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.BOTTOM, 20)
        self.sync_settings()
        self.stack.show_all()
        self.stack.set_visible_child_name(page)
        self.win.show_all()
        self.refresh()
        if not self.source:
            self.source = GLib.timeout_add_seconds(1, self.refresh)

    def close(self):
        for key in list(self.delays):
            GLib.source_remove(self.delays[key])
            self.apply_setting(key)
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
                                                    max(70, self.app.monitor_size()[1]-575)))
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
