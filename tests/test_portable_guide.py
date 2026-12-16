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
            views = ("rally", "home", "compare", "export", "settings", "generate", "edit", "detail", "video")
            for lang, suffix in (("en", "en"), ("zh-CN", "zh")):
                with self.subTest(lang=lang):
                    article = page.split(f'<article lang="{lang}">', 1)[1].split("</article>", 1)[0]
                    paths = re.findall(r'<img src="([^"]+)"', article)
                    self.assertCountEqual(paths, [f"images/quickstart/{view}-{suffix}.png" for view in views])
            paths = re.findall(r'<img src="([^"]+)"', page)
            for rel in paths:
                target = (app / rel).resolve()
                self.assertTrue(target.is_relative_to(app.resolve()))
                self.assertTrue(target.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), rel)
