from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from desk_agents import config, ui_2d as ui
from desk_agents.sizing import SIZE_PRESETS, parse_size
from desk_agents.window_walk import Ledge


class SizeTests(unittest.TestCase):
    def test_presets_and_percentages(self):
        for label, value in SIZE_PRESETS.items():
            self.assertEqual(parse_size(label.upper()), value)
            self.assertEqual(parse_size(f"{value:.0%}"), value)
        self.assertEqual(parse_size("175%"), 1.75)
        self.assertEqual(parse_size("50"), 3)
        self.assertEqual(parse_size("0.01"), .45)
        with self.assertRaises(ValueError):
            parse_size("nan")

    def test_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(config, "STATE_DIR", root), patch.object(config, "STATE_FILE", root/"state.json"):
                config.save_overlay_state(config.OverlayState(sprite_scale=3))
                self.assertEqual(config.load_overlay_state().sprite_scale, 3)

    def test_resize_anchors_feet_and_reuses_surfaces(self):
        c = ui.CompanionWindow.__new__(ui.CompanionWindow)
        c.w, c.h = 160, 152
        c.margin_right, c.margin_bottom = 500, 300
        c.engine = ui.SpriteCompanionEngine(ui.CHARACTERS["clawd"], canvas_w=c.w, canvas_h=c.h, style="pixel")
        c.win, c.canvas, c.apply_margins = Mock(), Mock(), Mock()
        c.win.get_realized.return_value = False
        original = c.engine.surfaces

        def anchor():
            l, _, r, bottom = c.engine.visual_bounds()
            return c.margin_right+c.w-(l+r)/2, c.margin_bottom+c.h-bottom

        start = anchor()
        for value in (1.6, 2, 2.5, 3, 1):
            c.apply_style_and_scale("pixel", value)
            self.assertEqual(anchor(), start)
            self.assertIs(c.engine.surfaces, original)
            self.assertEqual((c.w,c.h), (round(160*value),round(152*value)))
            l,t,r,b = c.engine.visual_bounds()
            self.assertTrue(0 <= l < r <= c.w and 0 <= t < b <= c.h)

    def test_fit_window(self):
        snap = ui.ScreenSnapshot(1920,1080,windows=[(100,300,1100,700,True)])
        self.assertEqual(Ledge.select(snap,480).pixel, 15)
        snap.windows = [(100,300,240,180,True)]
        self.assertEqual(Ledge.select(snap,480).pixel, 10)
