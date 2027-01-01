"""Small, event-driven desktop utilities for Clawd."""
import math
import time
from dataclasses import asdict

from gi.repository import GLib

from desk_agents.animations import AgentMood
from desk_agents.config import save_overlay_state
from desk_agents.timer import Pomodoro
from desk_agents.centers import Notifications
from desk_agents import release


def personality_line(profile, event, hour):
    if profile == "quiet":
        return None
    if event == "done":
        return "Quest complete!" if profile == "playful" else "All done."
    if event == "pat":
        return "One more headpat?" if profile == "playful" else "Thanks for the pat."
    if hour < 6 or hour >= 22:
        return "Night shift! Remember to stretch." if profile == "playful" else "Late night. Take it easy."
    if hour < 12:
        return "Morning! Let's catch some bugs." if profile == "playful" else "Good morning. One step at a time."
    return "Ready for a side quest?" if profile == "playful" else "Ready when you are."


def dodge_target(box, obstacle, screen, grounded):
    """Find the shortest clear slide, keeping the same baseline under gravity."""
    x, y, w, h = box
    ox, oy, ow, oh = obstacle
    sw, sh = screen
    if x+w < ox or x > ox+ow or y+h < oy or y > oy+oh:
        return None
    choices = [(ox-w-38, y), (ox+ow+38, y)]
    if not grounded:
        choices.extend(((x, oy-h-38), (x, oy+oh+38)))
    valid = [(a-x, b-y) for a,b in choices if 4 <= a <= sw-w-4 and 4 <= b <= sh-h-4]
    return min(valid, key=lambda d: math.hypot(*d), default=None)


class CompanionTools:
    def __init__(self, app):
        self.app = app
        self.timer = Pomodoro.restore(app.state.pomodoro)
        self.alarm = 0
        self.dashboard = None
        self.notifications = Notifications()
        self.alert_timer = 0
        self.listener = None
        self.focus_available = None
        self.last_greeting = -3600
        self._schedule()

    def _schedule(self):
        if self.alarm:
            GLib.source_remove(self.alarm)
            self.alarm = 0
        if self.timer.end:
            seconds = max(1, min(3600, self.timer.end - int(time.time())))
            self.alarm = GLib.timeout_add_seconds(seconds, self._alarm)

    def _alarm(self):
        self.alarm = 0
        line = self.timer.advance(int(time.time()))
        if line:
            self._save_timer()
            self.say(line)
            self.app._notify_alert_async("Pomodoro", line)
        self._schedule()
        return False

    def _save_timer(self):
        self.app.sync_quick_timer()
        self.app.state.pomodoro = asdict(self.timer)
        if self.app.state.compact_focus:
            self.app.update_display_scale()
        else:
            save_overlay_state(self.app.state)

    def focus(self, action):
        if self.timer.change(action, int(time.time())):
            self._save_timer()
            self._schedule()
            self.say(self.timer.label() if action != "stop" else "Timer stopped.")
            if self.dashboard:
                self.dashboard.refresh()

    def say(self, text):
        if text and self.app._is_char_visible("clawd") and not self.app._pending_approval:
            self.app.companions["clawd"].show_toast(text, 3.4, style="thought")

    def personality(self, profile):
        self.app.state.personality = profile
        save_overlay_state(self.app.state)
        self.greet(force=True)

    def greet(self, force=False):
        now = time.monotonic()
        if force or now - self.last_greeting > 3600:
            self.last_greeting = now
            line = personality_line(self.app.state.personality, "hello", time.localtime().tm_hour)
            self.say(line or ("Quiet mode" if force else None))

    def check_daily(self):
        state = self.app.state
        if state.update_checks and time.time() - state.checked_release >= release.DAY:
            self.get_board().check_release()
        return True

    def monitor_quota(self):
        if self.app.state.alerts_enabled and self.app.state.visible and not self.board_visible():
            board = self.get_board()
            if time.monotonic() >= board.next_check:
                board.load_quota()
        return True

    def notify(self, title, body, urgent=False):
        self.notifications.add(title, body, urgent)
        if urgent and self.alert_timer:
            GLib.source_remove(self.alert_timer)
            self.alert_timer = 0
        if not self.alert_timer:
            self.next_notice()

    def next_notice(self):
        self.alert_timer = 0
        app = self.app
        target = app.companions.get(app.active_speaker)
        if not target or not target.is_visible():
            target = next((c for c in app.companions.values() if c.is_visible()), None)
        if not target or not app.state.alerts_enabled:
            self.notifications.pending.clear()
        if self.notifications.pending:
            item = self.notifications.pending.popleft()
            target.toast_win.alert(target, item.title, item.detail, item.urgent)
            self.alert_timer = GLib.timeout_add(9100 if item.urgent else 6600, self.next_notice)
        return False

    def show_board(self, page="home"):
        self.get_board().open(page)

    def get_board(self):
        if not self.dashboard:
            from desk_agents.dashboard import Dashboard
            self.dashboard = Dashboard(self)
        return self.dashboard

    def board_visible(self):
        return self.dashboard is not None and self.dashboard.win.get_visible()

    def close_board(self):
        if self.dashboard:
            self.dashboard.close()

    def auto_sleep(self, minutes):
        self.app.state.auto_sleep = minutes
        save_overlay_state(self.app.state)
        c = self.app.companions.get("clawd")
        if c:
            c.engine.idle_seconds = 0
            if not minutes and c.engine.mood == AgentMood.SLEEPY:
                self.sleep(False)

    def sleep(self, enable):
        app = self.app
        c = app.companions.get("clawd")
        if not c or not c.is_visible() or c._pointer_down:
            return
        e = c.engine
        if not enable:
            if not e.wake_up():
                return
            e.cancel_waypoint()
            app._bg_screen_dirty.set()
            self.greet()
        else:
            if app._pending_approval:
                return
            if not app.state.pinned:
                c._detach_window()
            c.physics.stop()
            e.falling = e.ghost_fade = False
            e.cancel_waypoint()
            e.set_mood(AgentMood.SLEEPY)
            c.toast_win.hide()
            if not app.state.pinned:
                left, right, bottom, _ = c.margin_limits(top_pad=10, edge_pad=12)
                dest = left if c.margin_right < (left+right)/2 else right
                e.set_waypoint(c.margin_right, c.margin_bottom, dest, bottom, duration=1.4)
        app._set_tick_rate(app._desired_tick_ms())
        c.canvas.queue_draw()

    def smart(self, enabled):
        self.app.state.smart_dodge = enabled
        save_overlay_state(self.app.state)
        self.sync_listener()
        self.app._bg_screen_dirty.set()

    def sync_listener(self):
        a = self.app
        wanted = (a.state.smart_dodge and not a.state.pinned and a._is_char_visible("clawd")
                  and self.focus_available is not False)
        if wanted == bool(self.listener):
            return
        event = "object:state-changed:focused"
        if not wanted:
            try:
                self.listener.deregister(event)
            except GLib.Error:
                pass
            self.listener = None
            return
        try:
            import gi
            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi
            Atspi.init()
            Atspi.set_timeout(100, 200)
            listener = Atspi.EventListener.new(self._focus_changed)
            if listener.register(event):
                self.listener = listener
            self.focus_available = bool(self.listener)
        except (ImportError, ValueError, GLib.Error, AttributeError):
            self.focus_available = False

    def _focus_changed(self, event, *_):
        if not event.detail1 or not self.listener:
            return
        from gi.repository import Atspi
        try:
            source = event.source
            if not source.get_state_set().contains(Atspi.StateType.EDITABLE):
                return
            # Geometry only. Do not retrieve field names, values or keystrokes.
            r = source.get_extents(Atspi.CoordType.SCREEN)
            sw, sh = self.app.monitor_size()
            if 0 <= r.x < sw and 0 <= r.y < sh and 0 < r.width <= sw and 0 < r.height <= sh:
                self.dodge((r.x-8, r.y-8, r.width+16, r.height+16))
        except (AttributeError, GLib.Error):
            return

    def dodge(self, obstacle, pointer=False):
        a = self.app
        c = a.companions.get("clawd")
        if (not c or not a.state.smart_dodge or a.state.pinned or not c.is_visible()
                or a._menu_open or a.chat_win.get_visible() or a._pending_approval or c._pointer_down
                or c.physics.active or c.engine.is_moving_to_waypoint() or c.engine.hovered
                or c.engine.mood in (AgentMood.SLEEPY, AgentMood.APPROVAL)
                or time.monotonic() - c._last_dodge_at < 4):
            return
        sw, sh = a.monitor_size()
        l,t,r,b = c.engine.visual_bounds()
        x, y = sw-c.w-c.margin_right+l, sh-c.h-c.margin_bottom+t
        if pointer:
            px, py = obstacle
            # Keep the mascot clickable when approached directly.
            if x-12 <= px <= x+r-l+12 and y-12 <= py <= y+b-t+12:
                return
            obstacle = px-48, py-48, 96, 96
        delta = dodge_target((x,y,r-l,b-t), obstacle, (sw,sh), a.state.gravity_enabled)
        if not delta:
            return
        if c.engine.window_walk:
            c._detach_window()
            c._window_resume = time.monotonic() + 8
            l,t,r,b = c.engine.visual_bounds()
            x, y = sw-c.w-c.margin_right+l, sh-c.h-c.margin_bottom+t
            delta = dodge_target((x,y,r-l,b-t), obstacle, (sw,sh), a.state.gravity_enabled)
            if not delta:
                return
        dx,dy = delta
        mr,mb = c.margin_right,c.margin_bottom
        c.engine.set_waypoint(mr, mb, mr-dx, mb-dy, ctrl=(mr-dx/2, mb-dy/2), duration=0.45)
        c._last_dodge_at = time.monotonic()
        a._set_tick_rate(33)
