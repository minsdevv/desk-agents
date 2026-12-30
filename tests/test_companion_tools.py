import unittest
from dataclasses import asdict
from unittest.mock import Mock, patch

from desk_agents import ui_2d as ui
from desk_agents.companion_tools import CompanionTools, Pomodoro, dodge_target, personality_line


class TimerTests(unittest.TestCase):
    def test_pause_resume_rest_and_restart(self):
        timer = Pomodoro()
        self.assertTrue(timer.change("25", 100))
        self.assertTrue(timer.change("pause", 160))
        self.assertEqual(timer.paused, 1440)
        timer = Pomodoro.restore(asdict(timer))
        self.assertIsNone(timer.advance(5000))
        self.assertTrue(timer.change("resume", 5000))
        self.assertEqual(timer.end, 6440)
        self.assertIsNone(timer.advance(6439))
        self.assertIn("break", timer.advance(6440))
        self.assertEqual(timer.completed, 1)
        self.assertEqual(timer.remaining(6440), 300)
        self.assertIn("Break over", timer.advance(6740))
        self.assertEqual(timer.phase, "idle")
        self.assertIsNone(timer.advance(6741))

    def test_long_focus_and_stop(self):
        t = Pomodoro()
        t.change("50", 100)
        self.assertEqual(t.end, 3100)
        self.assertEqual(t.rest, 600)
        t.change("stop", 110)
        self.assertIsNone(t.advance(4000))
        self.assertEqual(t.completed, 0)
        self.assertFalse(t.change("resume", 5000))

    def test_overdue_after_suspend(self):
        timer = Pomodoro()
        timer.change("15", 0)
        self.assertIn("Break over", timer.advance(1500))
        self.assertEqual(timer.completed, 1)
        self.assertEqual(timer.phase, "idle")
        self.assertEqual(Pomodoro.restore({"end":"bad"}), Pomodoro())


class BehaviorTests(unittest.TestCase):
    def setUp(self):
        self.app = a = Mock(state=ui.OverlayState(), _pending_approval=None, _menu_open=False)
        a.monitor_size.return_value = (1920, 1080)
        a.chat_win.get_visible.return_value = False
        self.c = c = Mock(w=160, h=152, margin_right=400, margin_bottom=300, _pointer_down=False, _last_dodge_at=0)
        c.physics.active = False
        c.is_visible.return_value = True
        c.engine = ui.SpriteCompanionEngine(ui.CHARACTERS["clawd"], 160, 152, "pixel")
        a.companions = {"clawd": c}
        self.tools = CompanionTools(a)

    def test_enabled_dodge_avoids_field(self):
        c = self.c
        self.tools.dodge((1340, 690, 240, 100))
        self.assertTrue(c.engine.is_moving_to_waypoint())
        self.assertEqual(c.engine._wp_target[1], 300)

    def test_no_dodge_when_pinned_or_grabbed(self):
        self.app.state.pinned = True
        self.tools.dodge((1340, 690, 240, 100))
        self.assertFalse(self.c.engine.is_moving_to_waypoint())
        self.app.state.pinned = False
        self.c._pointer_down = True
        self.tools.dodge((1340, 690, 240, 100))
        self.assertFalse(self.c.engine.is_moving_to_waypoint())

    def test_pointer_can_click_and_retains_cooldown(self):
        self.tools.dodge((1440,720), pointer=True)
        self.assertFalse(self.c.engine.is_moving_to_waypoint())
        self.tools.dodge((1370,720), pointer=True)
        self.assertTrue(self.c.engine.is_moving_to_waypoint())
        self.c.engine.cancel_waypoint()
        self.tools.dodge((1370,720), pointer=True)
        self.assertFalse(self.c.engine.is_moving_to_waypoint())

    def test_full_width_field(self):
        args = ((100, 320, 80, 60), (0, 300, 1920, 110), (1920, 1080))
        self.assertIsNone(dodge_target(*args, True))
        dx, dy = dodge_target(*args, False)
        self.assertEqual(dx, 0)
        self.assertLess(380 + dy, 300)

    def test_sleep_and_wake(self):
        c = self.c
        c.margin_limits.return_value = (10, 1780, 20, 900)
        self.tools.sleep(True)
        self.assertEqual(c.engine.mood, ui.AgentMood.SLEEPY)
        self.assertEqual(c.engine._wp_target, (10, 20))
        self.tools.sleep(False)
        self.assertEqual(c.engine.mood, ui.AgentMood.IDLE)
        self.assertFalse(c.engine.is_moving_to_waypoint())
        self.app.state.pinned = True
        self.tools.sleep(True)
        self.assertFalse(c.engine.is_moving_to_waypoint())

    def test_profiles_and_night(self):
        self.assertNotEqual(personality_line("calm","hello",9), personality_line("calm","hello",23))
        self.assertNotEqual(personality_line("calm","pat",10), personality_line("playful","pat",10))
        self.assertIsNone(personality_line("quiet","done",10))

    @patch("desk_agents.companion_tools.save_overlay_state")
    @patch.object(ui.GLib,"timeout_add_seconds",return_value=68)
    @patch.object(ui.GLib,"source_remove")
    def test_single_alarm(self, remove, timer, save):
        self.tools.focus("25")
        self.tools.focus("pause")
        remove.assert_called_once_with(68)
        self.tools.focus("resume")
        self.assertEqual(timer.call_count, 2)
        self.tools.focus("stop")
        self.assertEqual(self.tools.alarm, 0)
        self.assertEqual(self.app.state.pomodoro["phase"],"idle")
