import unittest
from unittest.mock import Mock, patch

from desk_agents import roam_brain, ui_2d


def snapshot(mode, client, workspace=1):
    data = {
        "monitors": [{"activeWorkspace": {"id": workspace}}],
        "clients": [{"mapped": True, "workspace": {"id": 1}, "at": [10, 55],
                     "size": [1900, 1015], "fullscreen": mode, "fullscreenClient": client}],
    }
    with patch.object(roam_brain, "hypr_json", side_effect=data.get):
        return roam_brain.capture_screen_snapshot(False, False)


class FullscreenTests(unittest.TestCase):
    def setUp(self):
        a = self.app = ui_2d.ReimuCirno2DApp.__new__(ui_2d.ReimuCirno2DApp)
        a.state = ui_2d.OverlayState(pinned=True)
        a.reload_theme = a._sync_sleep_state = Mock()
        a.monitor_size = Mock(return_value=(1920, 1080))
        a.chat_win = Mock()
        a.chat_win.get_visible.return_value = False
        a.tools = Mock()
        a.tools.board_visible.return_value = False
        a._menu_open = a._hidden_by_fullscreen = False
        self.c = Mock()
        self.c.is_visible.return_value = True
        a.companions = {"clawd": self.c}

    def test_super_d_and_client_spoof_do_not_hide(self):
        for mode, client in ((1, 1), (1, 2), (0, 3), (0, 0)):
            snap = snapshot(mode, client)
            self.assertFalse(snap.fullscreen)
            self.assertEqual(len(snap.windows), 1)
            self.app._apply_screen_guard(snap)
        self.c.hide.assert_not_called()

    def test_super_f_then_return_to_maximized(self):
        self.app._apply_screen_guard(snapshot(2, 0))
        self.assertTrue(self.app._hidden_by_fullscreen)
        self.c.hide.assert_called_once()
        self.app._apply_screen_guard(snapshot(1, 1))
        self.c.show.assert_called_once()
        self.assertFalse(self.app._hidden_by_fullscreen)

    def test_other_workspace(self):
        self.assertFalse(snapshot(2, 2, workspace=2).fullscreen)

    def test_open_dashboard_survives_guard_until_closed(self):
        self.app.tools.board_visible.return_value = True
        self.app._apply_screen_guard(snapshot(2, 2))
        self.c.hide.assert_not_called()
        self.app.tools.board_visible.return_value = False
        self.app._apply_screen_guard(snapshot(2, 2))
        self.c.hide.assert_called_once()

    def test_switch_off_auto_hide_while_hidden(self):
        self.app._hidden_by_fullscreen = True
        self.app.state.hide_on_fullscreen = False
        self.app._apply_screen_guard(snapshot(2, 2))
        self.c.show.assert_called_once()
