"""Provider limit detection and the cross-run cooldown for limited backends."""
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from orchestrator import fallback
from orchestrator.fallback import is_cooling, is_limit_error, limit_reset_seconds, mark_limited

# Messages recorded in real failed steps.
CLAUDE_5H = "You've hit your 5-hour limit · resets 1:20pm (Europe/Vilnius)"
CHATGPT = ("You’ve hit your usage limit. Upgrade to Pro (https://chatgpt.com/explore/pro), visit "
           "https://chatgpt.com/settings/usage to purchase more credits or try again at 2:39 PM.")
CAPACITY = "Selected model is at capacity. Please try a different model."


class LimitDetectionTests(unittest.TestCase):
    def test_recorded_limit_messages_trigger_fallback(self):
        for message in (CLAUDE_5H, CHATGPT, CAPACITY, "You've hit your limit", "429 Too Many Requests"):
            self.assertTrue(is_limit_error(message), message)

    def test_ordinary_failures_do_not(self):
        for message in ("Reconnecting... 2/5", "Turn timed out after 600s",
                        "Separator is found, but chunk is longer than limit", ""):
            self.assertFalse(is_limit_error(message), message)


class CooldownTests(unittest.TestCase):
    def setUp(self):
        fallback._cooldowns.clear()

    def test_reset_time_in_named_zone(self):
        # 10:00 UTC is 12:00 in Vilnius (EET, winter); reset at 13:20 is 80 min away.
        now = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
        self.assertEqual(limit_reset_seconds(CLAUDE_5H, now), 80 * 60 + 60)

    def test_reset_time_already_past_means_tomorrow(self):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)  # 14:00 in Vilnius
        self.assertEqual(limit_reset_seconds(CLAUDE_5H, now), (23 * 60 + 20) * 60 + 60)

    def test_message_without_time_uses_default(self):
        self.assertEqual(limit_reset_seconds(CAPACITY), fallback.DEFAULT_COOLDOWN_SECONDS)

    def test_cooldown_expires(self):
        with patch.object(fallback.time, "monotonic", return_value=1000.0):
            mark_limited("claude", CAPACITY)
            self.assertTrue(is_cooling("claude"))
            self.assertFalse(is_cooling("codex"))
        with patch.object(fallback.time, "monotonic", return_value=1000.0 + fallback.DEFAULT_COOLDOWN_SECONDS):
            self.assertFalse(is_cooling("claude"))


if __name__ == "__main__":
    unittest.main()
