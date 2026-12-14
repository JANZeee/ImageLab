import base64
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw

from game_edit import gemini
from game_edit.catalog import Catalog, RevisionConflict, digest
from game_edit.removal import _fit_scene, _restore_relocated_labels, remove_object
from game_edit.removal_restore import restore_target_id


def png(image):
    stream = BytesIO()
    image.save(stream, "PNG")
    return stream.getvalue()


def mask_url(image):
    return "data:image/png;base64," + base64.b64encode(png(image)).decode()


class RemovalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.enterContext(patch.dict("os.environ", {"RAZERIMAGELAB_SETTINGS_DIR": str(root / "settings")}))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.catalog = Catalog(root, root / "runs")
        self.enterContext(patch("game_edit.removal.gemini_key", return_value="fixture"))
        self.original = Image.new("RGBA", (48, 32), (24, 58, 96, 255))
        self.original.putpixel((0, 0), (34, 52, 81, 0))
        self.objects = [
            {"id": "actor", "category": "people", "bbox_xyxy": [7, 12, 14, 26]},
            {
                "id": "hp",
                "category": "health_bar",
                "bbox_xyxy": [5, 3, 16, 6],
                "owner_id": "actor",
            },
            {"id": "other", "category": "vehicle", "bbox_xyxy": [28, 12, 44, 28]},
        ]
        self.case = self.catalog.save(
            png(self.original),
            png(self.original),
            {
                "title": "Fixture",
                "group": "game",
                "split": "test",
                "scene_group": "room",
                "has_object_reference": True,
                "objects": self.objects,
                "target_ids": ["actor"],
            },
        )
        self.source = {"case_id": self.case["id"], "frame": "after"}

    def test_saved_target_and_linked_hud_use_disjoint_masks_without_an_overlay(self):
        def predict(image, mask, box, **settings):
            self.assertEqual(image.tobytes(), self.original.convert("RGB").tobytes())
            self.assertEqual(mask.mode, "L")
            self.assertEqual(mask.getpixel((8, 12)), 255)
            self.assertEqual(mask.getpixel((15, 3)), 255)
            self.assertEqual(mask.getpixel((10, 9)), 0)
            # A model that paints the entire canvas must still be contained.
            mask.paste(255, (0, 0, *mask.size))
            return Image.new("RGB", image.size, "white"), {"model": "gemini-fixture"}

        with patch("game_edit.removal._cloud_prediction", side_effect=predict):
            result = remove_object(
                self.catalog, {**self.source, "target_id": "actor", "padding_px": 1}
            )
        self.assertEqual(result["objects"], self.objects[2:])
        self.assertEqual(result["target_ids"], [])
        self.assertTrue(result["has_object_reference"])
        self.assertEqual(result["removal"]["removed_object_ids"], ["actor", "hp"])
        self.assertEqual(result["parent_case_id"], self.case["id"])
        self.assertEqual(result["before_sha256"], self.case["after_sha256"])
        self.assertEqual(result["scene_group"], "room")
        self.assertEqual(result["pixel_checks"]["changed_pixels"], 9 * 16 + 13 * 5)
        with Image.open(self.catalog.get(result["id"]).asset("after")) as image:
            self.assertEqual(image.getpixel((0, 0)), (34, 52, 81, 0))
            self.assertEqual(image.getpixel((10, 9)), self.original.getpixel((10, 9)))
            self.assertEqual(image.getpixel((31, 22)), self.original.getpixel((31, 22)))

    def test_partial_edits_keep_visible_boxes_and_remove_stale_ownership(self):
        with patch(
            "game_edit.removal._cloud_prediction",
            return_value=(Image.new("RGB", self.original.size, "white"), {"model": "gemini-fixture"}),
        ):
            result = remove_object(
                self.catalog, {**self.source, "bbox_xyxy": [8, 13, 13, 25]}
            )
        self.assertEqual(result["removal"]["review_object_ids"], ["actor"])
        self.assertEqual(result["removal"]["removed_object_ids"], [])
        self.assertFalse(result["has_object_reference"])
        self.assertEqual([o["id"] for o in result["objects"]], ["hp", "other"])
        self.assertNotIn("owner_id", result["objects"][0])
        self.assertIn("owner_id", self.catalog.get(self.case["id"]).data["objects"][1])

    def test_source_restore_recovers_even_occluded_objects_and_never_draws(self):
        sprite = Image.new("RGBA", (8, 16), "blue")
        sprite.putpixel((7, 15), (0, 0, 0, 0))
        from game_edit.composite import compose_asset

        placed = compose_asset(self.catalog, {**self.source, "asset_image": mask_url(sprite),
                               "category": "people", "x": 7, "y": 11, "width": 8})
        inserted = placed["target_ids"][0]
        self.assertEqual(restore_target_id(placed), inserted)
        self.assertNotIn("actor", [o["id"] for o in placed["objects"]])
        request = {"provider": "restore_source", "frame": "after", "case_id": placed["id"],
                   "after_sha256": placed["after_sha256"], "target_id": inserted}
        with patch("game_edit.removal.gemini_key", side_effect=AssertionError("should not request a key")):
            result = remove_object(self.catalog, request, api_key="")
            self.assertEqual(result["objects"], self.objects)
            self.assertTrue(result["has_object_reference"])
            self.assertEqual(result["parent_case_id"], placed["id"])
            self.assertEqual(result["after_sha256"], placed["before_sha256"])
            self.assertEqual(result["before_sha256"], placed["after_sha256"])
            self.assertEqual(result["removal"]["inference_calls"], 0)
            self.assertEqual(remove_object(self.catalog, request)["id"], result["id"])
            self.assertTrue(result["pixel_checks"]["source_restored_exactly"])
            self.assertEqual(result["pixel_checks"]["outside_changed_pixels"], 0)
            self.assertEqual(result["removal"]["background_annotations"]["case_id"], self.case["id"])
            for bad in ({"target_id": "other"}, {"after_sha256": "wrong"}, {"frame": "before"}, {"padding_px": 4}):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    remove_object(self.catalog, {**request, **bad})
            self.catalog.get(placed["id"]).asset("mask").write_bytes(png(Image.new("L", self.original.size)))
            with self.assertRaises(RevisionConflict):
                remove_object(self.catalog, request)

    def test_restore_keeps_unknown_generated_scene_distinct_from_confirmed_empty(self):
        background = self.catalog.save(png(self.original), png(self.original), {
            "title": "Generated circuit", "source_kind": "generated_scene", "has_object_reference": False,
            "objects": [], "target_ids": [], "generation": {"prompt": "circuit"},
        })
        source = {"frame": "after", "case_id": background["id"]}
        for confirmed in (False, True):
            if confirmed:
                self.catalog.annotate({**source, "objects": [], "annotation_revision": None})
            added = self.catalog.hud_edit({**source, "x": 8, "y": 6, "width": 25, "hp": 60})
            restored = remove_object(self.catalog, {"case_id": added["id"], "provider": "restore_source",
                                    "target_id": added["target_ids"][0], "after_sha256": added["after_sha256"]})
            self.assertEqual(restored["has_object_reference"], confirmed)
            self.assertEqual(restored["objects"], [])
            self.assertEqual(restored["after_sha256"], added["before_sha256"])

    def test_single_layout_actor_and_its_shadow_restore_together(self):
        from game_edit.layout import execute, freeze

        source = self.catalog.save(png(self.original), png(self.original), {"source_kind": "generated_scene",
                                   "generation": {"prompt": "A yard"}, "objects": [], "has_object_reference": False})
        actor = {"id": "visitor", "category": "people", "bbox_xyxy": [9, 4, 17, 25], "description": "a visitor"}
        plan = freeze(self.catalog, {"case_id": source["id"], "frame": "after",
                      "instruction": "Place one visitor on the path.", "objects": [actor]})
        sprite = Image.new("RGBA", (9, 12))
        sprite.paste("orange", (2, 0, 7, 11))
        sprite.paste("brown", (1, 10, 4, 12))
        sprite.paste("brown", (5, 10, 8, 12))
        for extra, support in (({}, "verified_layout_bbox"), ({"ground_contact": {}}, "alpha+shadow")):
            case = execute(self.catalog, plan["plan_id"], {"provider": "assets", "assets": {"visitor": mask_url(sprite)},
                           "plan_sha256": plan["plan_sha256"], **extra}, api_key="", model="")
            self.assertEqual(restore_target_id(case), "visitor")
            restored = remove_object(self.catalog, {"provider": "restore_source", "case_id": case["id"],
                                    "frame": "after", "target_id": "visitor", "after_sha256": case["after_sha256"]})
            self.assertEqual(restored["removal"]["support_role"], support)
            self.assertEqual(restored["after_sha256"], source["after_sha256"])
            if extra:
                edited = self.catalog.get(case["id"])
                with Image.open(edited.asset("shadow")) as shadow, Image.open(edited.asset("alpha")) as alpha:
                    shadow_only = ImageChops.subtract(shadow, alpha).point([0] + [255] * 255)
                self.assertIsNotNone(shadow_only.getbbox())
                with Image.open(self.catalog.get(restored["id"]).asset("mask")) as removed:
                    self.assertIsNone(ImageChops.subtract(shadow_only, removed).getbbox())

    def test_gemini_keeps_final_selection_and_separate_padded_region(self):
        with patch("game_edit.removal._cloud_prediction",
                   return_value=(Image.new("RGB", self.original.size, "white"), {"model": "fixture"})):
            result = remove_object(self.catalog, {**self.source, "bbox_xyxy": [21, 6, 24, 9], "padding_px": 2})
        pair = self.catalog.get(result["id"])
        self.assertEqual(result["selection_sha256"], result["removal"]["geometry"]["selection_sha256"])
        self.assertNotEqual(result["selection_sha256"], result["mask_sha256"])
        self.assertEqual(result["removal"]["input_annotations"]["image_sha256"], result["before_sha256"])
        for role, box in (("selection", (21, 6, 24, 9)), ("mask", (19, 4, 26, 11))):
            with Image.open(pair.asset(role)) as saved:
                self.assertEqual(saved.getbbox(), box)

    def test_manual_mask_uses_visible_grayscale_and_clips_dilation_at_the_boundary(
        self,
    ):
        mask = Image.new("RGBA", self.original.size, (255, 255, 255, 0))
        mask.putpixel((0, 0), (255, 255, 255, 128))
        mask.putpixel((22, 25), (255, 255, 255, 127))

        def predict(image, allowed, box, **settings):
            self.assertEqual(allowed.getbbox(), (0, 0, 6, 6))
            self.assertEqual(allowed.histogram()[255], 36)
            return Image.new("RGB", image.size, "white"), {"model": "gemini-fixture"}

        with patch("game_edit.removal._cloud_prediction", side_effect=predict):
            result = remove_object(
                self.catalog,
                {
                    **self.source,
                    "frame": "before",
                    "mask_image": mask_url(mask),
                    "padding_px": 5,
                    "feather_px": 2,
                },
            )
        self.assertFalse(result["has_object_reference"])
        self.assertEqual(result["objects"], [])
        self.assertEqual(result["pixel_checks"]["changed_pixels"], 36)
        self.assertEqual(result["pixel_checks"]["outside_changed_pixels"], 0)
        with Image.open(self.catalog.get(result["id"]).asset("after")) as edited:
            self.assertLess(edited.getpixel((5, 5))[0], 255)
            self.assertEqual(edited.getpixel((6, 0)), self.original.getpixel((6, 0)))

    def test_invalid_regions_stale_selection_and_model_failures_publish_nothing(self):
        bad = [
            {},
            {"target_id": "missing"},
            {"target_id": "actor", "frame": "before"},
            {"bbox_xyxy": [0, 0, 0, 1]},
            {"bbox_xyxy": [0, 1, 49, 4]},
            {"bbox_xyxy": [False, 0, 1, 1]},
            {"bbox_xyxy": [0, 0, 48, 32]},
            {"target_id": "actor", "bbox_xyxy": [0, 0, 1, 1]},
            {"mask_image": mask_url(Image.new("L", (48, 32)))},
            {"mask_image": mask_url(Image.new("L", (1, 4), 255))},
            {"target_id": "actor", "padding_px": 16},  # overlaps the other vehicle
            {"target_id": "actor", "padding_px": "1"},
            {"target_id": "actor", "feather_px": -1},
        ]
        with patch("game_edit.removal._cloud_prediction") as predictor:
            for change in bad:
                with self.subTest(change=change), self.assertRaises(ValueError):
                    remove_object(self.catalog, {**self.source, **change})
            for stale in (
                {"after_sha256": "changed"},
                {"annotation_revision": "changed"},
            ):
                with self.subTest(stale=stale), self.assertRaises(RevisionConflict):
                    remove_object(
                        self.catalog, {**self.source, "target_id": "actor", **stale}
                    )
            predictor.assert_not_called()
        with patch(
            "game_edit.removal._cloud_prediction",
            return_value=(self.original.convert("RGB"), {"model": "gemini-fixture"}),
        ):
            with self.assertRaisesRegex(ValueError, "没有像素变化"):
                remove_object(self.catalog, {**self.source, "target_id": "actor"})
        self.assertEqual(len(self.catalog.entries()), 1)

    def test_relabel_during_inference_yields_conflict(self):
        def predict(image, mask, box, **settings):
            self.catalog.annotate(
                {**self.source, "annotation_revision": None, "objects": []}
            )
            return Image.new("RGB", image.size, "white"), {"model": "gemini-fixture"}

        with (
            patch("game_edit.removal._cloud_prediction", side_effect=predict),
            self.assertRaises(RevisionConflict),
        ):
            remove_object(self.catalog, {**self.source, "target_id": "actor"})
        self.assertEqual(len(self.catalog.entries()), 1)

    def test_gemini_uses_registered_source_and_mask_and_preserves_unselected_pixels(self):
        raw = png(Image.new("RGB", (1024, 1024), "white"))
        payload = {**self.source, "target_id": "actor", "padding_px": 1, "feather_px": 2}
        with patch.object(gemini, "edit_with_mask_reference", return_value=(raw, {"response_model_version": "v2"})) as edit:
            case = remove_object(self.catalog, payload, model="gemini-fixture")
        edit.assert_called_once()
        source_png, mask_png, prompt = edit.call_args.args
        self.assertEqual(edit.call_args.kwargs, {"api_key": "fixture", "model": "gemini-fixture"})
        with Image.open(BytesIO(mask_png)) as sent, Image.open(BytesIO(source_png)) as source:
            self.assertEqual((sent.mode, sent.size, source.size), ("L", (1024, 1024), (1024, 1024)))
            self.assertEqual(sent.getpixel((200, 320)), 255)  # Actor.
            self.assertEqual(sent.getpixel((200, 90)), 255)   # Linked HUD.
            self.assertEqual(sent.getpixel((200, 200)), 0)    # Gap between selections.
            self.assertEqual(sent.getpixel((700, 420)), 0)
        record = case["removal"]
        self.assertEqual(record["mask_transport"], "black_white_reference_image")
        self.assertEqual(record["request_mask_sha256"], digest(mask_png))
        self.assertEqual(record["request_image_sha256"], digest(source_png))
        self.assertEqual(record["response_model_version"], "v2")
        self.assertEqual(record["model"], "gemini-fixture")
        self.assertEqual(record["prompt"], prompt)
        self.assertEqual(record["inference_calls"], 1)
        self.assertEqual(record["raw_response_size"], [1024, 1024])
        self.assertEqual(record["request_content_size"], [1024, 683])
        self.assertEqual(record["raw_response_sha256"], digest(raw))
        self.assertEqual(record["context_box_xyxy"], [0, 0, 48, 32])
        self.assertGreater(record["raw_canvas_outside_changed_pixels"], 0)
        self.assertEqual(record["removed_object_ids"], ["actor", "hp"])
        self.assertEqual(case["editor_provider"], "gemini")
        self.assertEqual(case["objects"], self.objects[2:])
        self.assertEqual(case["source_kind"], "gemini_inpaint")
        self.assertEqual(case["pixel_checks"]["outside_changed_pixels"], 0)

    def test_rejects_disabled_providers_and_failures_without_fallback_or_publication(self):
        payload = {**self.source, "target_id": "actor"}
        with patch.object(gemini, "edit_with_mask_reference", return_value=(png(self.original), {})) as edit:
            for provider in ("openai", "local", "unknown"):
                with self.subTest(provider=provider), self.assertRaisesRegex(ValueError, "请选择已配置的图像去除服务"):
                    remove_object(self.catalog, {**payload, "provider": provider})
            with self.assertRaisesRegex(ValueError, "Gemini"):
                remove_object(self.catalog, payload, model="gpt-image")
            with self.assertRaisesRegex(gemini.GeminiError, "请先配置图像去除模型和密钥"):
                remove_object(self.catalog, payload, api_key="")
            edit.assert_not_called()
            with self.assertRaisesRegex(gemini.GeminiError, "尺寸"):
                remove_object(self.catalog, payload)
            edit.assert_called_once()
            edit.reset_mock()
            edit.side_effect = gemini.GeminiError("HTTP 429")
            with self.assertRaisesRegex(gemini.GeminiError, "429"):
                remove_object(self.catalog, payload)
            edit.assert_called_once()
        self.assertEqual(len(self.catalog.entries()), 1)

    def test_cloud_crop_maps_the_prediction_back_to_its_original_frame_coordinates(self):
        image = Image.new("RGBA", (640, 240), (20, 30, 40, 255))
        case = self.catalog.save(png(image), png(image), {"title": "wide", "objects": []})
        prediction = Image.new("RGB", (1024, 1024), "red")
        prediction.paste("blue", (512, 0, 1024, 1024))
        with patch.object(gemini, "edit_with_mask_reference", return_value=(png(prediction), {})) as api:
            cloud = remove_object(self.catalog, {"case_id": case["id"], "frame": "after",
                                  "bbox_xyxy": [480, 90, 488, 100], "provider": "gemini"}, api_key="fixture")
        record = cloud["removal"]
        self.assertEqual(record["context_box_xyxy"], [356, 0, 612, 240])
        self.assertEqual(record["request_content_size"], [1024, 960])
        with Image.open(BytesIO(api.call_args.args[1])) as mask:
            self.assertEqual(mask.getpixel((512, 380)), 255)
            self.assertEqual(mask.getpixel((480, 90)), 0)
        with Image.open(self.catalog.get(cloud["id"]).asset("after")) as actual:
            self.assertEqual(actual.getpixel((481, 95)), (255, 0, 0, 255))
            self.assertEqual(actual.getpixel((486, 95)), (0, 0, 255, 255))
            self.assertEqual(actual.getpixel((479, 95)), image.getpixel((479, 95)))

    def test_full_scene_uses_original_frame_and_raw_instruction_and_locks_selection(self):
        text = "Remove the driver and restore the garage wall. Preserve the roadside sign."
        raw = self.original.convert("RGB")
        raw.paste("white", (8, 12, 14, 26))
        raw.putpixel((0, 0), (40, 52, 81))
        with patch.object(gemini, "generate_from_reference_with_details",
                          return_value=(png(raw), {"response_model_version": "fixture-v2"})) as edit:
            case = remove_object(self.catalog, {**self.source, "bbox_xyxy": [8, 12, 14, 26], "instruction": text})
        self.assertEqual(edit.call_args.args, (png(self.original), "image/png", text))
        self.assertEqual(case["instruction"], text)
        self.assertEqual(case["removal"]["context_mode"], "full")
        self.assertEqual(case["removal"]["context_box_xyxy"], [0, 0, 48, 32])
        self.assertEqual(case["removal"]["raw_response_sha256"], digest(png(raw)))
        self.assertEqual(case["pixel_checks"]["outside_changed_pixels"], 0)
        with Image.open(self.catalog.get(case["id"]).asset("after")) as saved:
            self.assertEqual(saved.getpixel((0, 0)), self.original.getpixel((0, 0)))
            self.assertGreaterEqual(min(saved.getpixel((11, 15))), 253)
        edit.assert_called_once()

    def test_instruction_with_local_context_and_unusable_full_frame(self):
        text = "Remove the helmet."
        payload = {**self.source, "bbox_xyxy": [7, 12, 14, 26], "instruction": text}
        with patch.object(gemini, "edit_with_mask_reference",
                          return_value=(png(Image.new("RGB", (1024, 1024), "red")), {})) as edit:
            case = remove_object(self.catalog, {**payload, "context_mode": "local"})
            self.assertTrue(edit.call_args.args[2].endswith(text))
            self.assertEqual(case["removal"]["context_mode"], "local")
        for change in ({"context_mode": "unrecognized"}, {"context_mode": "full", "instruction": " "},
                       {"instruction": 23}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                remove_object(self.catalog, {**payload, **change})
        for size in ((64, 32), (48, 32)):
            with self.subTest(size=size), patch.object(gemini, "generate_from_reference_with_details",
                                                       return_value=(png(Image.new("RGB", size, "red")), {})):
                with self.assertRaises(gemini.GeminiError):
                    remove_object(self.catalog, {**payload, "context_mode": "full"})
        self.assertEqual(len(self.catalog.entries()), 2)

    def test_scene_fit_recovers_translation_from_protected_pixels(self):
        source = Image.new("RGB", (210, 120), (38, 50, 60))
        draw = ImageDraw.Draw(source)
        for x in range(3, 210, 14):
            draw.rectangle((x, 0, x + 4, 120), fill=(118, 123, 130))
        allowed = Image.new("L", source.size)
        allowed.paste(255, (76, 34, 134, 86))
        moved = ImageChops.offset(source, 6, 0)
        fitted, info = _fit_scene(source, moved, allowed)
        self.assertEqual(info["translation_xy"], [-6, 0])
        self.assertEqual(fitted.crop((6, 0, 200, 120)).tobytes(), source.crop((6, 0, 200, 120)).tobytes())

    def test_relocated_label_must_match_the_removed_original_and_have_a_flat_surface(self):
        background = Image.new("RGB", (240, 160), (96, 100, 85))
        source = background.copy()
        draw = ImageDraw.Draw(source)
        draw.ellipse((68, 19, 76, 27), fill=(30, 233, 20))
        draw.text((80, 15), "RACE", fill=(255, 255, 255), stroke_width=1, stroke_fill=(16, 12, 22))
        label = source.crop((64, 9, 118, 36))
        allowed = Image.new("L", source.size)
        allowed.paste(255, (47, 48, 137, 119))
        for textured in (False, True):
            candidate = background.copy()
            candidate.paste(label, (64, 77))
            if textured:
                ImageDraw.Draw(candidate).line((58, 94, 127, 94), fill=(10, 10, 10), width=4)
            records = _restore_relocated_labels(source, candidate, allowed)
            if textured:
                self.assertEqual(records, [])
            else:
                self.assertEqual(len(records), 1)
                self.assertEqual(candidate.tobytes(), background.tobytes())

    def test_refine_mask_reuses_only_the_bound_original_draw_offline(self):
        text = "Remove the driver and restore the grass."
        patch_image = self.original.convert("RGB")
        patch_image.paste("white", (7, 12, 15, 26))
        native_draw = png(patch_image)
        with patch.object(gemini, "generate_from_reference_with_details", return_value=(native_draw, {})) as draw:
            first = remove_object(self.catalog, {**self.source, "instruction": text, "bbox_xyxy": [8, 12, 12, 26]})
            first_pair = self.catalog.get(first["id"])
            self.assertEqual(first_pair.asset("removal_draw").read_bytes(), native_draw)
            refine = {"case_id": first["id"], "frame": "before", "reuse_draw": True,
                      "bbox_xyxy": [7, 12, 15, 26], "before_sha256": first["before_sha256"]}
            second = remove_object(self.catalog, refine, api_key="")
            self.assertNotEqual(second["id"], first["id"])
            self.assertEqual(second["parent_case_id"], first["id"])
            self.assertEqual(second["removal"]["reused_draw_from_case_id"], first["id"])
            self.assertEqual(second["removal"]["inference_calls"], 0)
            self.assertEqual(second["instruction"], text)
            self.assertEqual(second["before_sha256"], first["before_sha256"])
            self.assertEqual(second["pixel_checks"]["outside_changed_pixels"], 0)
            self.assertGreater(second["pixel_checks"]["changed_pixels"], first["pixel_checks"]["changed_pixels"])
            self.assertEqual(digest(first_pair.asset("after").read_bytes()), first["after_sha256"])
            for change in ({"before_sha256": "wrong"}, {"instruction": "Different subject"},
                           {"frame": "after"}, {"case_id": self.case["id"]}, {"context_mode": "local"}):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    remove_object(self.catalog, {**refine, **change}, api_key="")
            first_pair.asset("removal_draw").write_bytes(png(self.original))
            with self.assertRaises(RevisionConflict):
                remove_object(self.catalog, refine, api_key="")
            draw.assert_called_once()
        self.assertEqual(len(self.catalog.entries()), 3)

    def test_refinement_relabels_against_original_verified_objects_even_after_parent_relabel(self):
        raw = self.original.convert("RGB")
        raw.paste("white", tuple(self.objects[0]["bbox_xyxy"]))
        raw.paste("white", tuple(self.objects[1]["bbox_xyxy"]))
        with patch.object(gemini, "generate_from_reference_with_details", return_value=(png(raw), {})):
            first = remove_object(self.catalog, {**self.source, "instruction": "Remove the racer and HUD.",
                                                "bbox_xyxy": self.objects[0]["bbox_xyxy"]})
        self.assertEqual(first["removal"]["removed_object_ids"], ["actor"])
        self.assertNotIn("owner_id", first["objects"][0])
        self.catalog.annotate({**self.source, "annotation_revision": None, "objects": []})
        refine = {"case_id": first["id"], "frame": "before", "reuse_draw": True,
                  "bbox_xyxy": self.objects[1]["bbox_xyxy"]}
        corrected = remove_object(self.catalog, refine, api_key="")
        self.assertEqual(corrected["objects"], [self.objects[0], self.objects[2]])
        self.assertEqual(corrected["removal"]["removed_object_ids"], ["hp"])
        self.assertEqual(corrected["removal"]["input_annotations"], first["removal"]["input_annotations"])
        self.assertEqual(corrected["removal"]["input_annotations"]["case_id"], self.case["id"])
        self.assertEqual(corrected["removal"]["input_annotations"]["objects"], self.objects)
        pair = self.catalog.get(first["id"])
        metadata = json.loads((pair.root / "case.json").read_bytes())
        metadata["removal"]["input_annotations"]["objects"] = []
        (pair.root / "case.json").write_text(json.dumps(metadata), encoding="utf-8")
        with self.assertRaises(RevisionConflict):
            remove_object(self.catalog, refine, api_key="")

    def test_model_color_on_reuse_preserves_model_pixels_and_is_inherited(self):
        source = Image.new("RGB", (160, 100), (90, 110, 130))
        bounds = [55, 25, 95, 70]
        source.paste("red", tuple(bounds))
        base = self.catalog.save(png(source), png(source), {})
        candidate = Image.new("RGB", source.size, (105, 125, 145))
        request = {"case_id": base["id"], "frame": "after", "bbox_xyxy": bounds, "instruction": "Remove the marker."}
        with patch.object(gemini, "generate_from_reference_with_details", return_value=(png(candidate), {})) as draw:
            with self.assertRaises(ValueError):
                remove_object(self.catalog, {**request, "boundary_color_mode": "unknown"})
            initial = remove_object(self.catalog, request)
            self.assertEqual(initial["removal"]["boundary_color_mode"], "source_match")
            replay = {**request, "frame": "before", "reuse_draw": True, "case_id": initial["id"]}
            with self.assertRaises(ValueError):
                remove_object(self.catalog, {**replay, "boundary_color_mode": None}, api_key="")
            model = remove_object(self.catalog, {**replay, "boundary_color_mode": "model"}, api_key="")
            inherited = remove_object(self.catalog, {**replay, "case_id": model["id"]}, api_key="")
            draw.assert_called_once()
            fresh = remove_object(self.catalog, {**request, "boundary_color_mode": "model"})
            self.assertEqual(fresh["after_sha256"], model["after_sha256"])
            self.assertEqual(fresh["removal"]["inference_calls"], 1)
        self.assertEqual(model["removal"]["inference_calls"], 0)
        self.assertEqual(model["removal"]["input_annotations_sha256"], initial["removal"]["input_annotations_sha256"])
        self.assertEqual(model["removal"]["raw_response_sha256"], initial["removal"]["raw_response_sha256"])
        self.assertEqual(inherited["removal"]["boundary_color_mode"], "model")
        self.assertEqual(model["after_sha256"], inherited["after_sha256"])
        self.assertNotEqual(model["after_sha256"], initial["after_sha256"])
        with Image.open(self.catalog.get(model["id"]).asset("after")) as out:
            self.assertEqual(out.getpixel((70, 55)), (105, 125, 145, 255))
            self.assertEqual(out.getpixel((5, 55)), (90, 110, 130, 255))
