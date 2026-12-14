"""Regression prompts for ambiguous road surfaces in the generation preview."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from game_edit import game_memory, page_plan, scene_generation


class GameTitleTests(unittest.TestCase):
    def test_wet_asphalt_does_not_select_a_racing_hud(self):
        catalog = SimpleNamespace(dataset=Path(self.enterContext(TemporaryDirectory())))
        for prompt, expected in (
            ("Cyberpunk 2077 gameplay screenshot in Night City. Wet asphalt reflects neon signs.", "Cyberpunk 2077"),
            ("Forza Horizon 5 driving along a wide asphalt road through Mexico", "fh5"),
            ("《赛博朋克 2077》夜之城街景，wet asphalt", "Cyberpunk 2077"),
            ("地平线5，wet asphalt gameplay screenshot", "fh5"),
        ):
            with self.subTest(prompt=prompt):
                plan = scene_generation.plan_preview(catalog, {"prompt": prompt})["page_plan"]
                self.assertEqual((plan["game"], plan["page_type"]), (expected, "gameplay"))
                self.assertIsNone(game_memory.detect_game(prompt))

    def test_surface_is_not_a_title_even_with_a_registered_asphalt_library(self):
        games = {"asphalt": ["Asphalt", "Asphalt Legends"]}
        for prompt in ("asphalt road", "Wet asphalt reflects neon", "A wide asphalt road with four pedestrians"):
            with self.subTest(prompt=prompt):
                self.assertIsNone(page_plan.classify(prompt, registered_games=games)["game"])
        plan = page_plan.classify("Forza Horizon 5 on wet asphalt", registered_games=games)
        self.assertEqual(plan["game"], "fh5")

    def test_explicit_titles_and_manual_selection_still_work(self):
        for prompt in ("Asphalt Legends on a wet road", "Asphalt 9: Legends", "狂野飙车9", "Asphalt gameplay"):
            with self.subTest(prompt=prompt):
                self.assertEqual(game_memory.detect_game(prompt), "asphalt")
                self.assertEqual(page_plan.classify(prompt)["game"], "asphalt")
        plan = page_plan.classify("wet asphalt road", override={"game": "asphalt"})
        self.assertEqual(plan["game"], "asphalt")
