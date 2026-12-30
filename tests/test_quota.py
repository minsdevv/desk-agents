import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from desk_agents.quota import codex_limits, display, parse_agy, read_quota


class QuotaTests(unittest.TestCase):
    def test_codex_uses_latest_account_sample_and_skips_expired_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "sessions").mkdir()
            path = home / "sessions/test.jsonl"
            def event(second, used, account="codex"):
                limits = {"limit_id": account,
                          "primary": {"used_percent": used, "window_minutes": 300, "resets_at": 200},
                          "secondary": {"used_percent": 50, "window_minutes": 10080, "resets_at": 90}}
                return json.dumps({"timestamp": f"1970-01-01T00:00:0{second}Z", "type": "event_msg",
                                   "payload": {"type": "token_count", "rate_limits": limits}})
            path.write_text("\n".join([event(4, 81), event(2, 10), event(5, 0, "premium"), "{"]))
            self.assertEqual(codex_limits(home, 100), (4, {"5h": (19, 200)}))

    def test_agy_remaining_and_missing_reset(self):
        data = ("Gemini Models\tWeekly Limit Remaining\t31%\t1970-01-01T00:03:20Z\n"
                "Claude and GPT models\tFive Hour Limit Remaining\t100%\t\n"
                "Gemini Models\tFive Hour Limit Remaining\t120%\t\n")
        rows = parse_agy(data, 100)
        self.assertEqual(rows, {"AGY Gemini": {"week": (31, 200)}, "AGY Claude/GPT": {"5h": (100, None)}})
        self.assertEqual(display(rows["AGY Gemini"]["week"], 200), "—")
        self.assertEqual(display((0, None), 100), "0%")

    @patch("desk_agents.quota.subprocess.run", side_effect=FileNotFoundError)
    @patch("desk_agents.quota.codex_limits", return_value=(42, {"week": (10, 123)}))
    def test_missing_agy_preserves_codex(self, codex, run):
        early = []
        rows = read_quota(lambda stamp, row: early.append(row))["remaining"]
        self.assertEqual(early, [rows["Codex"]])
        self.assertFalse(rows["AGY Gemini"])
