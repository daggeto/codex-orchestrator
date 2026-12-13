"""Design system tool: token generation, contrast and folder checks."""
import json
import tempfile
import unittest
from pathlib import Path

from orchestrator.design_system_tools import check, contrast, generate, main, write_tokens

TOKENS = {
    "name": "Acme", "version": "1",
    "color": {
        "themes": [{"id": "paper", "name": "Paper"}, {"id": "night", "name": "Night"}],
        "tokens": [
            {"name": "surface", "value": {"paper": "#ffffff", "night": "#111111"}, "usage": "Containers."},
            {"name": "fg", "value": {"paper": "#1a1a1a", "night": "#f0f0f0"}, "usage": "Body text.", "on": ["surface"]},
        ],
    },
    "type": {"families": {"sans": "system-ui"},
             "groups": [{"name": "UI", "family": "sans",
                         "styles": [{"name": "body", "fontSize": "14px", "lineHeight": "20px", "fontWeight": 400, "usage": "Text."}]}]},
    "spacing": {"tokens": [{"name": "space-sm", "value": "8px", "usage": "Tight gaps."}]},
    "shadow": {"tokens": [{"name": "shadow-pop", "value": {"paper": "0 1px 2px #0002", "night": "none"}, "usage": "Menus."}]},
}
MANIFEST = {"v": 3, "title": "Acme Design System", "namespace": "Acme", "lastChange": {"at": "2026-12-13T00:00:00Z"}}
PREVIEW = '<link rel="stylesheet" href="../../../css/tokens.css"><link rel="stylesheet" href="../bundle.css"><button class="btn">Go</button>'


def build(root: Path, tokens=TOKENS) -> Path:
    folder = root / "design-system"
    for name in ("README.md", "project/README.md", "project/patterns.md", "project/changes.md"):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text("# Doc\n")
    (folder / "project/design-system.json").write_text(json.dumps(MANIFEST))
    (folder / "project/tokens.json").write_text(json.dumps(tokens))
    (folder / "project/components/Button").mkdir(parents=True)
    (folder / "project/components/bundle.css").write_text(".btn { color: var(--fg); padding: var(--space-sm); }\n")
    (folder / "project/components/Button/README.md").write_text("# Button\n")
    (folder / "project/components/Button/preview.html").write_text(PREVIEW)
    write_tokens(folder)
    return folder


class GenerateTests(unittest.TestCase):
    def test_themes_plain_values_and_type_styles(self):
        css = generate(TOKENS, "Acme")
        self.assertIn(':root, [data-theme="paper"] {\n  color-scheme: light;\n  --surface: #ffffff;', css)
        self.assertIn('[data-theme="night"] {\n  color-scheme: dark;', css)
        self.assertIn("  --shadow-pop: none;", css)
        self.assertIn(":root {\n  --space-sm: 8px;\n  --font-sans: system-ui;\n}", css)
        self.assertIn(".body { font: 400 14px/20px var(--font-sans); }", css)

    def test_contrast(self):
        self.assertAlmostEqual(contrast("#000000", "#ffffff"), 21.0, places=1)
        self.assertAlmostEqual(contrast("#ffffff80", "#ffffff"), 1.0, places=2)
        self.assertIsNone(contrast("oklch(.5 .1 200)", "#fff"))


class CheckTests(unittest.TestCase):
    def errors(self, folder):
        return [(where, message) for kind, where, message in check(folder)[0] if kind == "error"]

    def test_clean_folder_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = build(Path(tmp))
            self.assertEqual(self.errors(folder), [])
            self.assertEqual(main(["check", str(folder)]), 0)

    def test_reports_stale_css_unknown_vars_missing_files_and_low_contrast(self):
        with tempfile.TemporaryDirectory() as tmp:
            tokens = json.loads(json.dumps(TOKENS))
            tokens["color"]["tokens"][1]["value"]["paper"] = "#cccccc"
            tokens["spacing"]["tokens"][0]["usage"] = ""
            folder = build(Path(tmp), tokens)
            (folder / "css/tokens.css").write_text("/* edited */\n" + (folder / "css/tokens.css").read_text())
            (folder / "project/components/bundle.css").write_text(".x { color: var(--nope); }\n")
            (folder / "project/components/Card").mkdir()
            messages = " | ".join(message for _, message in self.errors(folder))
            self.assertIn("stale", messages)
            self.assertIn("var(--nope) is not a token", messages)
            self.assertIn("--space-sm has no usage line", messages)
            self.assertIn("--fg on --surface (paper)", messages)
            self.assertIn("missing", messages)
            self.assertEqual(main(["check", str(folder)]), 1)


if __name__ == "__main__":
    unittest.main()
