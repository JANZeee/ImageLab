import re
import tempfile
import unittest
from pathlib import Path

from scripts.render_quickstart import render


class PortableGuideTests(unittest.TestCase):
    def test_both_languages_and_screenshots_are_available_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            render(Path(__file__).resolve().parents[1] / "docs", app)
            page = (app / "START-HERE.html").read_text(encoding="utf8")
            self.assertIn('href="#zh"', page)
            self.assertIn('href="#en"', page)
            self.assertIn("game-apex-04.txt", page)
            self.assertNotIn("<script", page.lower())
            paths = re.findall(r'<img src="([^"]+)"', page)
            self.assertEqual(len(set(paths)), 10)
            for rel in paths:
                target = (app / rel).resolve()
                self.assertTrue(target.is_relative_to(app.resolve()))
                self.assertTrue(target.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), rel)
