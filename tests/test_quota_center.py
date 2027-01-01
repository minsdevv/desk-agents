import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from desk_agents import quota
from desk_agents.centers import QuotaCenter, Notifications, countdown
from desk_agents.sizing import focus_scale


class CenterTests(unittest.TestCase):
    def test_limit_crossings_and_expiration(self):
        center = QuotaCenter()
        def sample(left, end=1000, threshold=10):
            return center.observe({"Claude Code": {"5h": (left, end)}}, threshold, 100)
        self.assertFalse(sample(11))
        self.assertIn("Low quota", sample(10)[0])
        self.assertFalse(sample(5))
        self.assertFalse(sample(100, end=90))
        self.assertFalse(center.observe({}, 10, 100))
        self.assertIn("Quota full", sample(100)[0][0])
        self.assertFalse(sample(100))
        self.assertFalse(sample(0, threshold=0))
        sample(50)
        self.assertTrue(sample(3))
        for _ in range(30):
            sample(3)
        self.assertEqual(len(center.samples["Claude Code", "5h"]), 16)

    def test_render(self):
        c = QuotaCenter()
        rows = {"Codex": {"week": (50, 3700)}}
        c.observe(rows, 10, 100)
        c.observe(rows, 10, 110)
        text = c.text(rows, 100)
        self.assertIn("1h 00m", text)
        self.assertIn("recent", text)
        self.assertNotIn("50.0%", c.text(rows, 3700))
        self.assertEqual(countdown(None, 100), "No reset time")
        self.assertEqual(countdown(101, 100), "1m")

    def test_notification_log_and_priority(self):
        notices = Notifications()
        for n in range(60):
            notices.add(str(n), "foo\nbar")
        notices.add("Approval", "Pending", True)
        self.assertEqual(notices.pending.popleft().title, "Approval")
        self.assertEqual(notices.unread, 50)
        self.assertEqual(len(notices.history), 50)
        self.assertIn("foo bar", notices.text())
        notices.clear()
        self.assertFalse(notices.pending or notices.history or notices.unread)

    def test_focus_scale(self):
        self.assertEqual(focus_scale(2, True, "focus", 0), 1)
        self.assertEqual(focus_scale(2, True, "focus", 30), 2)
        self.assertEqual(focus_scale(2, True, "break", 0), 2)
        self.assertEqual(focus_scale(.45, True, "focus", 0), .45)
        self.assertEqual(focus_scale(2, False, "focus", 0), 2)

    def test_cache_invalidated_by_append(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "sessions"
            folder.mkdir()
            f = folder / "sample.jsonl"
            f.write_text("{}\n")
            quota.codex_limits(root, 1)
            before = quota._latest_sample.cache_info()
            quota.codex_limits(root, 1)
            self.assertGreater(quota._latest_sample.cache_info().hits, before.hits)
            with f.open("a") as stream:
                stream.write("{}\n")
            quota.codex_limits(root, 1)
            self.assertGreater(quota._latest_sample.cache_info().misses, before.misses)

    def test_slow_agent_does_not_block_other_providers(self):
        seen = Event()
        def slow():
            self.assertTrue(seen.wait(3))
            return {"AGY Gemini": {}}
        def partial(rows):
            if "Codex" in rows:
                seen.set()
        with patch.object(quota, "_agy_rows", slow), patch.object(quota, "local_reports", return_value={}), \
             patch.object(quota, "codex_limits", return_value=(1, {})), patch.dict("os.environ", DESK_AGENTS_OPENROUTER_KEY=""):
            result = quota.read_quota(on_partial=partial)
        self.assertIn("AGY Gemini", result["remaining"])
