"""Desk Agents GTK regression tests without opening a desktop window."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from desk_agents import config
from desk_agents import ui_2d as ui


class DrawerTests(unittest.TestCase):
    def setUp(self):
        app = self.app = ui.ReimuCirno2DApp.__new__(ui.ReimuCirno2DApp)
        app.state = config.OverlayState()
        app.tools = ui.CompanionTools(app)
        app.active_speaker = app._active_run_speaker = "clawd"
        app._active_run_id = None
        app._starting_run = False
        app._menu_open = False
        app._bg_screen_dirty = Mock()
        app._controls = {}
        comp = self.comp = ui.CompanionWindow.__new__(ui.CompanionWindow)
        comp.app = app
        comp.engine = Mock(dragging=False)
        comp.physics = ui.CompanionPhysics()
        comp.margin_right, comp.margin_bottom = 125, 50
        comp.is_visible = Mock(return_value=False)
        app.companions = {"clawd": comp}

    @patch.object(ui, "save_overlay_state")
    def test_pin_stops_flight_and_blocks_toss(self, save):
        self.comp.canvas = Mock()
        self.comp.physics.launch(400, -450)
        self.app.set_pinned(True)
        self.assertFalse(self.comp.physics.active)
        self.assertFalse(self.comp.engine.falling)
        self.comp.toss()
        self.assertFalse(self.comp.physics.active)
        self.assertFalse(self.app._handle_ipc({"cmd": "toss"})["ok"])
        self.assertEqual(self.app.state.positions["clawd"]["margin_right"], 125)
        save.assert_called_once()

    def test_menu_freezes_flight(self):
        self.comp.is_visible.return_value = True
        self.comp.canvas = Mock()
        self.comp.physics.launch(400, -450)
        self.app._menu_open = True
        self.comp.step(0.25)
        self.comp.engine.step.assert_called_once_with(0.25)
        self.assertEqual((self.comp.margin_right, self.comp.margin_bottom), (125, 50))
        self.assertTrue(self.comp.physics.active)

    def test_old_event_cannot_finish_current_run(self):
        self.app._active_run_id = "new"
        self.app._finish_run_ui = Mock()
        event = ui.HermesEvent("run.completed", run_id="old")
        self.app._on_hermes_event("old", event)
        self.app._on_hermes_event("new", event)
        self.app._finish_run_ui.assert_not_called()

    @patch.object(ui.threading, "Thread")
    def test_double_submit_and_new_session_while_starting(self, thread):
        app = self.app
        app.entry = Mock()
        app.entry.get_text.return_value = "hello"
        app.state.session_id = "current"
        app._append_message = app._set_status_badge = Mock()
        app.new_btn, app.send_btn, app.stop_btn = Mock(), Mock(), Mock()
        self.comp.show_toast = Mock()
        app._on_send_clicked()
        app._on_send_clicked()
        app._start_new_session()
        thread.assert_called_once()
        app.new_btn.set_sensitive.assert_called_once_with(False)
        self.assertEqual(app.state.session_id, "current")

    @patch.object(ui, "_run_once", lambda fn, *args: fn(*args))
    @patch.object(ui.threading, "Thread")
    def test_failed_approval_restored_only_for_same_run(self, thread):
        app = self.app
        app._active_run_id = "a"
        app.hermes = Mock()
        app.hermes.resolve_approval.return_value = False, "timeout"
        app.approval_card = Mock()
        app._set_status_badge = app.show_chat = Mock()
        self.comp.show_toast = Mock()
        request = app._pending_approval = {"run_id": "a", "request_id": "r"}
        app._submit_approval("deny")
        thread.call_args.kwargs["target"]()
        self.assertIs(app._pending_approval, request)
        app._submit_approval("deny")
        app._active_run_id = "b"
        thread.call_args.kwargs["target"]()
        self.assertIsNone(app._pending_approval)

    def test_state_survives_failed_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "state.json"
            with patch.multiple(config, STATE_DIR=root, STATE_FILE=path):
                config.save_overlay_state(self.app.state)
                self.app.state.pinned = True
                with patch.object(config.os, "replace", side_effect=OSError), self.assertRaises(OSError):
                    config.save_overlay_state(self.app.state)
                self.assertFalse(config.load_overlay_state().pinned)
                self.assertEqual(list(root.iterdir()), [path])

    def test_matcha_theme_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.multiple(config, STATE_DIR=root, STATE_FILE=root / "state.json"):
                self.app.state.ui_theme = "matcha-paper"
                config.save_overlay_state(self.app.state)
                theme = ui.load_desktop_theme(config.load_overlay_state().ui_theme)
                self.assertEqual(theme.name, "matcha-paper")
                self.assertIn(b".matcha .composer", theme.css_bytes())
                ui.Gtk.CssProvider().load_from_data(theme.css_bytes())

    def test_matcha_bubble_layout_and_drawing(self):
        self.app._theme = ui.load_desktop_theme("matcha-paper")
        bubble = ui.ToastBubbleWindow.__new__(ui.ToastBubbleWindow)
        bubble.app = self.app
        bubble.spec = ui.CHARACTERS["clawd"]
        bubble.approval = False
        bubble.accent_rgb = bubble.spec.accent_rgb
        for text in ("Ready", "Đang kiểm tra bản cập nhật…", "x" * 500):
            bubble.text = text
            w, h = bubble._measure(text)
            self.assertLessEqual(w, 260)
            self.assertLessEqual(h, 150)
            for flipped in (True, False):
                for style in ("thought", "speech"):
                    bubble.flipped = flipped
                    bubble.style = style
                    bubble.tail_x = w / 2
                    surf = ui.cairo.ImageSurface(ui.cairo.FORMAT_ARGB32, w, h)
                    cr = ui.cairo.Context(surf)
                    cr.set_line_width(3.5)
                    bubble.draw(cr, w, h)
                    self.assertEqual(cr.get_line_width(), 3.5)
                    self.assertTrue(any(surf.get_data()))
