import unittest
from unittest.mock import Mock, patch

from desk_agents import ui_2d as ui


class CompactMenuTests(unittest.TestCase):
    def setUp(self):
        app = self.app = ui.ReimuCirno2DApp.__new__(ui.ReimuCirno2DApp)
        app.state = ui.OverlayState()
        app.active_speaker = "clawd"
        app.sessions = ui.MultiSessionTracker()
        app.tools = ui.CompanionTools(app)
        app._snooze_id = 0
        app._active_menu = app._active_run_id = None
        app._pending_approval = None
        app._menu_open = app._starting_run = False
        app._sync_sleep_state = Mock()
        app.chat_win = Mock()
        app.chat_win.get_visible.return_value = False
        self.comp = Mock()
        self.comp.spec = ui.CHARACTERS["clawd"]
        app.companions = {"clawd": self.comp}

    @unittest.skipUnless(ui.Gdk.Screen.get_default(), "GTK display needed")
    def test_menu_lazy_children_and_actions(self):
        for n in range(12):
            self.app.sessions.record("codex", "working", cwd=f"/project/{n}")
        self.app.snooze = Mock()
        self.app.set_window_mode = Mock()
        self.app._jump_to_session = Mock()
        menu = ui.build_menu(self.app, "clawd")
        self.addCleanup(menu.destroy)
        menu.show_all()
        items = [it for it in menu.get_children() if it.get_label()]
        self.assertEqual(len(items), 7)
        for it in items:
            if it.get_submenu():
                child = it.get_submenu()
                self.assertFalse(child.get_children())
                child.emit("show")
                count = len(child.get_children())
                self.assertTrue(0 < count <= 9)
                child.emit("show")
                self.assertEqual(len(child.get_children()), count)
        tools = items[5].get_submenu().get_children()
        self.assertEqual([row.get_label() for row in tools[:4]],
                         ["Agent dashboard", "Pomodoro", "Personality", "Sleep"])
        for i in (1, 2, 3, 6):
            sub = tools[i].get_submenu()
            sub.emit("show")
            self.assertTrue(sub.get_children())
        items[-1].get_submenu().get_children()[1].activate()
        self.app.snooze.assert_called_once_with(15)
        items[3].get_submenu().get_children()[1].activate()
        self.app.set_window_mode.assert_called_once_with("sit")
        overflow = items[1].get_submenu().get_children()[-1].get_submenu()
        overflow.emit("show")
        self.assertEqual(len(overflow.get_children()), 7)
        overflow.get_children()[0].activate()
        self.app._jump_to_session.assert_called_once()

    @patch.object(ui, "save_overlay_state")
    @patch.object(ui.GLib, "timeout_add_seconds", return_value=41)
    @patch.object(ui.GLib, "source_remove")
    def test_cancel_and_replace(self, remove, timer, save):
        app = self.app
        app.snooze(15)
        self.assertFalse(app.state.visible)
        app.snooze(5)
        remove.assert_called_once_with(41)
        app.show_all_enabled()
        self.assertEqual(remove.call_count, 2)
        self.assertTrue(app.state.visible)
        self.assertEqual(app.state.snooze_until, 0)
        app.hide_all()
        app._wake_snooze()
        self.assertFalse(app.state.visible)

    @patch.object(ui, "save_overlay_state")
    @patch.object(ui.GLib, "timeout_add_seconds", return_value=41)
    @patch.object(ui.time, "time", return_value=10)
    def test_restore_after_restart(self, clock, timer, save):
        app = self.app
        app.state.visible = False
        app.state.snooze_until = 310
        app._arm_snooze()
        timer.assert_called_once_with(300, app._wake_snooze)
        clock.return_value = 311
        self.assertFalse(app._wake_snooze())
        self.assertTrue(app.state.visible)
        self.assertEqual(app._snooze_id, 0)
        self.assertEqual(app.state.snooze_until, 0)

    def test_invalid_snooze(self):
        for val in (-1, 1441, "5", True, None):
            self.assertFalse(self.app._handle_ipc({"cmd":"snooze", "minutes":val})["ok"])

    def test_tick_intervals(self):
        app = self.app
        c = self.comp
        c.engine.dragging = c.engine.falling = c.physics.active = False
        c.engine.is_spring_active.return_value = False
        c.engine.is_moving_to_waypoint.return_value = False
        c.engine.hovered = c._pointer_down = False
        c.engine.window_walk.moving = True
        self.assertEqual(app._desired_tick_ms(), 33)
        c.engine.window_walk.moving = False
        c.engine.window_walk.stage = "seat"
        self.assertEqual(app._desired_tick_ms(), 250)
        app._menu_open = True
        self.assertEqual(app._desired_tick_ms(), 66)
        app._menu_open = False
        c.is_visible.return_value = False
        self.assertEqual(app._desired_tick_ms(), 0)
