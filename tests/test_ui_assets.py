"""Catch edits to the workspace or its translations that miss the offline bundle."""

import unittest
from pathlib import Path

from scripts.build_ui import build


class FrontendAssetTests(unittest.TestCase):
    def test_shipped_entry_points_match_the_frontend_sources(self):
        self.assertTrue(build(check=True))

    def test_compatibility_lookup_uses_the_desktop_launcher_port(self):
        from game_edit.desktop import DEFAULT_WORKBENCH_PORT

        host = Path(__file__).resolve().parents[1] / "frontend" / "workbench-host.js"
        self.assertIn(f'"http://127.0.0.1:{DEFAULT_WORKBENCH_PORT}"', host.read_text(encoding="utf-8"))
