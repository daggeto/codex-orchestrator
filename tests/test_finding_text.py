import unittest

from orchestrator.protocol.envelope import Finding
from orchestrator.workflows.graph import _finding_text


class FindingTextTests(unittest.TestCase):
    def test_dataclass_finding_uses_text(self):
        # A blocked step with Finding dataclasses used to crash on f.get('text').
        self.assertEqual(_finding_text(Finding(id="R1", severity="blocker", text="needs token")), "needs token")

    def test_dict_and_string_findings(self):
        self.assertEqual(_finding_text({"summary": "from dict"}), "from dict")
        self.assertEqual(_finding_text("plain"), "plain")


if __name__ == "__main__":
    unittest.main()
