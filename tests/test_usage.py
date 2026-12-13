"""Token use and cost: Claude result parsing, per-step entries and run totals."""
import unittest
from types import SimpleNamespace

from orchestrator.agents.claude import claude_usage
from orchestrator.audit import summarize_usage
from orchestrator.workflows.graph import usage_entry

RESULT = {"usage": {"input_tokens": 10, "cache_creation_input_tokens": 100,
                    "cache_read_input_tokens": 1000, "output_tokens": 50},
          "cost_usd": 0.42, "duration_ms": 6000}


def agent(backend, model):
    return SimpleNamespace(role=SimpleNamespace(backend=backend, model=model))


class UsageTests(unittest.TestCase):
    def test_claude_usage_counts_cache_as_input(self):
        self.assertEqual(claude_usage(RESULT), {
            "input_tokens": 1110, "output_tokens": 50, "cached_tokens": 1000,
            "total_tokens": 1160, "duration_ms": 6000, "cost_usd": 0.42})

    def test_claude_reports_cost_and_codex_is_estimated(self):
        turn = claude_usage(RESULT)
        claude = usage_entry("build-components", "Write components", agent("claude", "claude-sonnet-5-5"), [turn, turn])
        self.assertEqual((claude["turns"], claude["cost_usd"], claude["input_tokens"]), (2, 0.84, 2220))
        self.assertNotIn("cost_estimated", claude)
        codex = usage_entry("review", "Review", agent("codex", "gpt-6-luna"),
                            [{"input_tokens": 5000, "output_tokens": 300, "cached_tokens": 4000}])
        self.assertTrue(codex["cost_estimated"])
        self.assertIsNone(usage_entry("x", "X", agent("claude", None), []))

    def test_summary_groups_runs_by_step(self):
        turn = claude_usage(RESULT)
        sonnet = agent("claude", "claude-sonnet-5-5")
        entries = [usage_entry("build-components", "Write", sonnet, [turn]),
                   usage_entry("build-components", "Write", sonnet, [turn])]
        summary = summarize_usage(entries)
        self.assertEqual(summary["steps"]["build-components"]["runs"], 2)
        self.assertEqual(summary["total"]["cost_usd"], 0.84)
        self.assertFalse(summary["total"]["estimated"])


if __name__ == "__main__":
    unittest.main()
