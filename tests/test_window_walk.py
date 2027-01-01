import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from desk_agents import ui_2d as ui
from desk_agents.window_walk import Ledge, WindowWalk


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.snap = ui.ScreenSnapshot(1920, 1080, windows=[
            (10, 55, 947, 1015, False), (963, 55, 947, 1015, True)
        ], reserved_top=49)
        self.ledge = Ledge.select(self.snap, 200)

    def test_patrol_both_sides_with_rest(self):
        self.assertEqual(self.ledge.left, 963)
        self.assertTrue(self.ledge.inset)
        walk = WindowWalk()
        x, y = 1500, 500
        stages, angles = set(), set()
        for i in range(1800):
            x, y = walk.advance(self.ledge, "walk", x, y, 1/30)
            stages.add(walk.stage)
            angles.add(walk.angle)
            self.assertGreaterEqual(y - (8 if walk.angle else 4.5)*walk.pixel, 49)
            self.assertTrue(963 <= x <= 1910)
        self.assertTrue({"climb", "descend", "seat", "leave"} <= stages)
        self.assertEqual(angles, {90, 0, -90})

    def test_float_sitting_and_retarget(self):
        walk = WindowWalk()
        x, y = 400, 900
        for top in (300, 500):
            self.snap.windows = [(200, top, 600, 240, True)]
            ledge = Ledge.select(self.snap, 200)
            self.assertFalse(ledge.inset)
            for _ in range(350):
                x, y = walk.advance(ledge, "sit", x, y, 0.05)
            self.assertFalse(walk.moving)
            self.assertEqual(y + 2.5*walk.pixel, top)

    def test_no_target(self):
        self.snap.fullscreen = True
        self.assertIsNone(Ledge.select(self.snap, 200))
        self.snap.fullscreen = False
        self.snap.windows = []
        self.assertIsNone(Ledge.select(self.snap, 200))

    def test_climbing_pixels(self):
        engine = ui.SpriteCompanionEngine(ui.CHARACTERS["clawd"], canvas_w=200, canvas_h=190, style="pixel")
        engine.window_walk = walk = WindowWalk()
        for walk.angle in (90, 0, -90):
            surf = ui.cairo.ImageSurface(ui.cairo.FORMAT_ARGB32, 200, 190)
            engine.draw(ui.cairo.Context(surf), 200, 190)
            l, t, r, b = engine.visual_bounds()
            pixels = bytes(surf.get_data())[3::4]
            self.assertGreater(sum(bool(a) for a in pixels), 500)
            self.assertTrue(all(l <= n%200 < r and t <= n//200 < b for n,a in enumerate(pixels) if a))


class PointerTests(unittest.TestCase):
    def setUp(self):
        c = self.c = ui.CompanionWindow.__new__(ui.CompanionWindow)
        c.spec = ui.CHARACTERS["clawd"]
        c.app = Mock(state=ui.OverlayState(window_mode='walk'), _last_snap=ui.ScreenSnapshot(1920, 1080), _menu_open=False)
        c.app._monitor_origin = (0, 0)
        c.app.monitor_size.return_value = (1920, 1080)
        c.app.chat_win.get_visible.return_value = False
        c.engine = ui.SpriteCompanionEngine(c.spec, canvas_w=200, canvas_h=190, style="pixel")
        c.physics = ui.CompanionPhysics()
        c._drag_vel = ui.DragVelocityTracker()
        c.margin_right, c.margin_bottom = 300, 400
        c._pointer_down = False
        c._ai_spot = None
        c.w, c.h = 200, 190
        c.is_visible = Mock(return_value=True)
        c.apply_margins = c.update_input_region = c.show_toast = Mock()
        c.toast_win = c.canvas = Mock()
        self.event = SimpleNamespace(button=1, x=90, y=120)

    @patch.object(ui, "get_cursor_pos", return_value=(1500, 600))
    def test_shift_click_opens_dashboard(self, pos):
        self.event.state = ui.Gdk.ModifierType.SHIFT_MASK
        self.c._on_press(None, self.event)
        self.c._on_release(None, self.event)
        self.c.app.tools.show_board.assert_called_once()
        self.c.app.show_chat.assert_not_called()

    @patch.object(ui, "get_cursor_pos", return_value=(1500, 600))
    def test_hold_over_empty_desktop(self, pos):
        c = self.c
        c.physics.launch(680, -530)
        c.engine.set_waypoint(300, 400, 200, 100)
        c._on_press(None, self.event)
        c._pressed_at -= 2
        for _ in range(60):
            c.step(1/30)
        self.assertEqual((c.margin_right, c.margin_bottom), (300, 400))
        self.assertFalse(c.physics.active)
        self.assertFalse(c.engine.is_moving_to_waypoint())
        c._on_release(None, self.event)
        c.app.show_chat.assert_not_called()
        self.assertFalse(c.physics.active)

    @patch.object(ui, "get_cursor_pos", side_effect=[(1500,600), (1520,620), None, (1530,630)])
    def test_drag_cursor_outage_then_pause(self, pos):
        c = self.c
        c.app.state.gravity_enabled = False
        with patch.object(ui.time, 'monotonic', return_value=10.0) as clock:
            c._on_press(None, self.event)
            for n, expected in enumerate((280,280,270), 1):
                clock.return_value = 10 + n*0.02
                c._on_motion(None, self.event)
                self.assertEqual(c.margin_right, expected)
            clock.return_value = 11.0
            c._on_release(None, self.event)
        self.assertFalse(c.physics.active)
        self.assertEqual(c.margin_bottom, 370)

    def drag_and_release(self, ctrl=False):
        c = self.c
        self.event.state = ui.Gdk.ModifierType.CONTROL_MASK if ctrl else 0
        with patch.object(ui, "get_cursor_pos", side_effect=[(1500,600), (1540,600), (1580,600)]), \
             patch.object(ui.time, "monotonic", return_value=10) as clock:
            c._on_press(None, self.event)
            for tick in (10.02, 10.04):
                clock.return_value = tick
                c._on_motion(None, self.event)
            c._on_release(None, self.event)

    @patch.object(ui, "get_cursor_pos", side_effect=[(1500,600), (1520,600), (1570,620)])
    def test_release_flushes_rate_limited_motion(self, pos):
        c = self.c
        c.app.state.gravity_enabled = False
        with patch.object(ui.time, "monotonic", return_value=10) as clock:
            c._on_press(None, self.event)
            clock.return_value = 10.02
            c._on_motion(None, self.event)
            clock.return_value = 10.025
            c._on_motion(None, self.event)
            self.assertEqual(c.margin_right, 280)
            c._on_release(None, self.event)
        self.assertEqual((c.margin_right, c.margin_bottom), (230, 380))
        self.assertFalse(c.physics.active)

    @patch.object(ui, "get_cursor_pos", return_value=(1500, 600))
    def test_chat_poke_does_not_throw(self, pos):
        c = self.c
        c.app.chat_win.get_visible.return_value = True
        c.app.active_speaker = c.spec.id
        c._on_press(None, self.event)
        c._on_release(None, self.event)
        self.assertFalse(c.physics.active)
        c.show_toast.assert_called_once()

    def test_fast_drag_places_without_launch(self):
        c = self.c
        c.app.state.gravity_enabled = False
        self.drag_and_release()
        self.assertFalse(c.physics.active)
        self.assertEqual((c.margin_right, c.margin_bottom), (220,400))
        c.app.persist_positions.assert_called_once()

    def test_drag_under_gravity_drops_vertically(self):
        self.drag_and_release()
        self.assertTrue(self.c.physics.active)
        self.assertEqual((self.c.physics.vx, self.c.physics.vy), (0,0))

    def test_ctrl_drag_can_throw(self):
        self.c.app.state.gravity_enabled = False
        self.drag_and_release(ctrl=True)
        self.assertTrue(self.c.physics.active)
        self.assertGreater(self.c.physics.vx, 0)

    def test_menu_eyes_and_blink_without_movement(self):
        c = self.c
        c.app._menu_open = True
        c.app.companions = {"clawd": c}
        c.engine._next_blink = c.engine.time
        c.engine.set_waypoint(300,400,500,500)
        c.step(0.066)
        self.assertGreater(c.engine._blink_end, c.engine.time)
        self.assertEqual((c.margin_right,c.margin_bottom), (300,400))
        ui.ReimuCirno2DApp._apply_clawd_eye_target(c.app, 1900, 1000)
        self.assertNotEqual(c.engine.eye_dx, 0)
        c.app.tools.dodge.assert_not_called()
        c.canvas.queue_draw.assert_called()

    def test_menu_working_pose_follows_cursor_on_canvas(self):
        c = self.c
        c.app._menu_open = True
        c.app.companions = {"clawd": c}
        c.engine.set_mood(ui.AgentMood.WORKING)
        c.step(0.066)
        frames = []
        for x in (250, 1900):
            ui.ReimuCirno2DApp._apply_clawd_eye_target(c.app, x, 600)
            frame = ui.cairo.ImageSurface(ui.cairo.FORMAT_ARGB32, c.w, c.h)
            c.engine.draw(ui.cairo.Context(frame), c.w, c.h)
            frames.append(bytes(frame.get_data()))
        self.assertNotEqual(frames[0], frames[1])
        self.assertEqual((c.margin_right, c.margin_bottom), (300, 400))

    @patch.object(ui.GLib, "source_remove")
    @patch.object(ui.GLib, "timeout_add", return_value=18)
    def test_short_right_click_and_hold(self, schedule, remove):
        c = self.c
        self.event.button = 3
        c._right_hold = 0
        c._on_press(None, self.event)
        schedule.assert_called_once_with(400, c._open_quick_actions)
        c.app.show_context_menu.assert_not_called()
        c._on_release(None, self.event)
        remove.assert_called_once_with(18)
        c.app.show_context_menu.assert_called_once()
        c._on_press(None, self.event)
        with patch("desk_agents.quick_gtk.open_wheel") as wheel:
            c._open_quick_actions()
            c._on_release(None, self.event)
            wheel.assert_called_once_with(c)
        c.app.show_context_menu.assert_called_once()

    def test_detach_when_window_disappears(self):
        c = self.c
        c._window_resume = 0
        c.sync_window(ui.ScreenSnapshot(1920, 1080, windows=[(120, 200, 600, 400, True)]))
        self.assertIsNotNone(c.engine.window_walk)
        c.sync_window(c.app._last_snap)
        self.assertIsNone(c.engine.window_walk)
        self.assertEqual((c.margin_right, c.margin_bottom), (300, 400))

    def test_small_jitter_does_not_throw(self):
        v = ui.DragVelocityTracker()
        v.push(1, 600, 310)
        v.push(1.01, 605, 311)
        self.assertEqual(v.velocity(1.02), (0, 0))

    def test_patrol_with_wayland_margin_limits(self):
        c = self.c
        c._window_resume = 0
        c._last_applied_mr = c._last_applied_mb = -1
        c.win = Mock()
        c.toast_win.is_visible.return_value = False
        c.apply_margins = ui.CompanionWindow.apply_margins.__get__(c)
        c.sync_window(ui.ScreenSnapshot(1920, 1080, windows=[(0,55,1920,1015,True)], reserved_top=49))
        stages = set()
        with patch.object(ui.GtkLayerShell, 'set_margin'):
            for _ in range(1350):
                c._step_window(0.05)
                stages.add(c.engine.window_walk.stage)
        self.assertTrue({'grip','cross','seat','turn','lower','descend','climb'} <= stages, stages)
