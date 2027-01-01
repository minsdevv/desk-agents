import unittest
from unittest.mock import Mock, patch

from desk_agents import ui_2d as ui, roam_brain


class IntegrationTests(unittest.TestCase):
    def test_scaled_secondary_output(self):
        data = {"monitors": [{"x": 0}, {"x": -1200, "scale": 1.5, "width": 1800, "height": 1200,
                                         "activeWorkspace": {"id": 4}}],
                "clients": [{"mapped": True, "workspace": {"id": 4}, "at": [-1000, 130], "size": [650,330]}]}
        with patch.object(roam_brain, "hypr_json", side_effect=data.get), \
             patch.object(roam_brain, "get_cursor_pos", return_value=(-1100, 200)):
            snap = roam_brain.capture_screen_snapshot(False, True, (-1200, 0))
        self.assertEqual((snap.width, snap.height, snap.workspace), (1200,800,4))
        self.assertEqual(snap.windows[0][:2], (200,130))
        self.assertEqual(snap.cursor, (100,200))

    def test_workspace_round_trip(self):
        app = ui.ReimuCirno2DApp.__new__(ui.ReimuCirno2DApp)
        app.state = ui.OverlayState(remember_workspaces=True)
        app._workspace_key = None
        app._menu_open = False
        app.tools, app.chat_win = Mock(), Mock()
        app.chat_win.get_visible.return_value = False
        app.tools.board_visible.return_value = False
        c = Mock(margin_right=60, margin_bottom=40, _pointer_down=False)
        app.companions = {"clawd": c}
        first = ui.ScreenSnapshot(1920,1080,workspace=1)
        second = ui.ScreenSnapshot(1920,1080,workspace=2)
        app.sync_workspace(first)
        app.sync_workspace(second)
        c.margin_right = 400
        app.state.sprite_scale = 2
        app.sync_workspace(first)
        self.assertEqual(c.margin_right, 60)
        self.assertEqual(app.state.sprite_scale, 1)
        app.sync_workspace(second)
        self.assertEqual(c.margin_right, 400)
        self.assertEqual(app.state.sprite_scale, 2)

    @unittest.skipUnless(ui.Gdk.Screen.get_default(), "GTK display needed")
    def test_board(self):
        app = Mock(state=ui.OverlayState(), sessions=ui.MultiSessionTracker())
        app.monitor_size.return_value = (1920,1080)
        app.tools = ui.CompanionTools(app)
        with patch.object(ui, "_init_layer"), patch.object(ui.GtkLayerShell, "set_margin"):
            board = app.tools.get_board()
            board.apply_quota({"checked_at": 10, "remaining": {"Codex": {"5h": (7,None)}}})
            app._notify_alert_async.assert_called_once()
            win = ui.Gtk.OffscreenWindow()
            board.win.remove(board.card)
            board.win.destroy()
            board.win = win
            win.add(board.card)
            self.addCleanup(win.destroy)
            app.tools.notifications.add("Saved", "Task")
            board.open("alerts")
            self.assertIn("Saved", board.history.get_text())
            board.stack.set_visible_child_name("quota")
            self.assertIn("Codex", board.detail.get_text())
            board.stack.set_visible_child_name("settings")
            board.inputs["sprite_scale"].set_value(180)
            board.close()
            app.set_sprite_scale.assert_called_once_with(1.8)
