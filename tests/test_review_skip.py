"""The small, low-risk change rule (workflows/review_skip.py)."""
import unittest

from orchestrator.workflows.review_skip import judge


def diff(*files, lines=4, status="M", patch="+const label = 'Save';"):
    return ("\n".join(f"{lines}\t0\t{name}" for name in files), "\n".join(f"{status}\t{name}" for name in files), patch)


class ReviewSkipTests(unittest.TestCase):
    def test_small_plain_change_skips(self):
        self.assertIn("2 files, 8 changed lines", judge(*diff("web/src/List.tsx", "web/src/list.css")))

    def test_anything_larger_or_sensitive_is_reviewed(self):
        for case in (diff("a.py", "b.py", "c.py", "d.py"), diff("a.py", lines=51), diff("a.py", status="D"),
                     diff("src/auth/views.py"), diff("package.json"), diff("db/migrations/002.py"),
                     diff("a.py", patch="+os.system(command)"), diff("a.py", patch="-DROP TABLE tasks;"),
                     ("-\t-\tlogo.png", "M\tlogo.png", ""), ("", "", "")):
            with self.subTest(case=case):
                self.assertIsNone(judge(*case))


if __name__ == "__main__":
    unittest.main()
