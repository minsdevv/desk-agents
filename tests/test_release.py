import json
import math
import unittest
from unittest.mock import patch

from desk_agents import release, quick
from desk_agents.timer import Pomodoro


class ReleaseTests(unittest.TestCase):
    def test_version_order(self):
        self.assertGreater(release.version("v0.10.0"), release.version("0.9.1"))
        for tag in ("0.2", "v1.0.0-rc", "https://example.com", None):
            with self.assertRaises(ValueError):
                release.version(tag)

    @patch("desk_agents.release.http.client.HTTPSConnection")
    def test_latest(self, connect):
        response = connect.return_value.getresponse.return_value
        response.status = 200
        for tag, expected in (("v0.1.0", ""), ("v0.2.0", ""), ("v12.0.0", "v12.0.0")):
            response.read.return_value = json.dumps({"tag_name": tag}).encode()
            self.assertEqual(release.latest(), expected)
        response.status = 500
        with self.assertRaises(OSError):
            release.latest()

    def test_quick_actions(self):
        timer = Pomodoro()
        for action, expected in (("", "25"), ("25", "pause"), ("pause", "resume")):
            if action:
                timer.change(action, 100)
            items = list(quick.actions(timer))
            self.assertEqual({i[1] for i in items}, {"home", "quota", "alerts", "settings", expected, "close"})
            for n, (_, _, x, y) in enumerate(items):
                self.assertTrue(0 <= x <= quick.SIDE-quick.DIAMETER)
                self.assertTrue(0 <= y <= quick.SIDE-quick.DIAMETER)
                for _, _, u, v in items[:n]:
                    self.assertGreater(math.hypot(u-x, v-y), quick.DIAMETER)
