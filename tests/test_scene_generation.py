import base64
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit import case_review, scene_generation
from game_edit.catalog import Catalog, RevisionConflict, digest


class GenerationHistoryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("game_edit.settings_store.read", return_value={}))

    def test_paired_reference_replays_the_recorded_text_and_rejects_brief_drift(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        catalog = Catalog(root, root / "runs")
        stream = BytesIO()
        Image.new("RGB", (48, 27), "navy").save(stream, format="PNG")
        png = stream.getvalue()
        self.enterContext(patch.object(scene_generation, "gemini_key", return_value="fixture"))
        control_draw = self.enterContext(patch.object(scene_generation.gemini, "generate_image_with_details",
                                                  return_value=(png, {"response_model_version": "fixture"})))
        reference_draw = self.enterContext(patch.object(scene_generation.gemini, "generate_from_reference_with_details",
                                                     return_value=(png, {"response_model_version": "fixture"})))
        payload = {"prompt": "A playable street scene", "use_game_memory": False, "aspect_ratio": "16:9"}
        baseline = scene_generation.generate(catalog, {**payload, "reference_policy": "none"})
        spec = {"frame":"upload", "source_image":"data:image/png;base64," + base64.b64encode(png).decode()}
        ref = {**payload, "reference": spec}
        case = scene_generation.generate(catalog, ref, paired_text_case=baseline["id"])
        self.assertEqual(reference_draw.call_args.args[2], control_draw.call_args.args[0])
        self.assertEqual(case["generation"]["paired_text_case"], baseline["id"])
        with self.assertRaises(ValueError):
            scene_generation.generate(catalog, {**ref, "prompt":"Another frame"}, paired_text_case=baseline["id"])
        self.assertEqual(reference_draw.call_count, 1)

    def test_policy_draws_share_prompt_and_replay_bound_source_without_catalog(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        catalog = Catalog(root, root / "runs")
        stream = BytesIO()
        Image.new("RGB", (48, 27), "navy").save(stream, format="PNG")
        png = stream.getvalue()
        brief = "PUBG PC, daylight training yard with HUD."
        self.enterContext(patch.object(scene_generation, "gemini_key", return_value="fixture"))
        text_draw = self.enterContext(patch.object(scene_generation.gemini, "generate_image_with_details",
                                                  return_value=(png, {"response_model_version": "fixture"})))
        ref_draw = self.enterContext(patch.object(scene_generation.gemini, "generate_from_reference_with_details",
                                                 return_value=(png, {"response_model_version": "fixture"})))

        def select(dataset, prompt, policy, selection_seed=""):
            self.assertEqual((dataset, prompt), (catalog.dataset, brief))
            return png, {"status": "selected", "policy": policy, "selected_id": "yard",
                         "sha256": digest(png), "source_url": "https://example.org/frames", "license": "research",
                         "attribution": "test set", "reason": "同类视角", "reason_en": "Matched camera."}

        lookup = self.enterContext(patch("game_edit.reference_library.select_reference", side_effect=select))
        preview = scene_generation.reference_preview(catalog, {"prompt": brief})
        self.assertTrue(preview["preview_url"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(preview["selection"]["selected_id"], "yard")
        text_draw.assert_not_called()
        ref_draw.assert_not_called()

        results = {}
        for policy in ("auto", "random", "none"):
            payload = {"prompt": brief, "reference_policy": policy, "request_id": policy, "aspect_ratio": "16:9"}
            if policy == "random":
                payload["reference_seed"] = "replicate"
            case = scene_generation.generate(catalog, payload)
            results[policy] = case
            selection = case["generation"]["reference_selection"]
            self.assertEqual(selection["policy"], policy)
            self.assertEqual(case["generation"]["provider_receipt"]["response_model_version"], "fixture")
            if policy != "none":
                self.assertEqual(catalog.get(case["id"]).asset("reference").read_bytes(), png)
                self.assertEqual(selection["sha256"], case["reference_sha256"])
                self.assertEqual(case["generation"]["reference"]["source_url"], select(catalog.dataset, brief, policy)[1]["source_url"])
            else:
                self.assertEqual(case["generation"]["mode"], "text")
                self.assertNotIn("reference_url", case)
                self.assertEqual(selection["status"], "disabled")
        prompts = {case["generation"]["model_prompt"] for case in results.values()}
        self.assertEqual(len(prompts), 1)
        sent_prompt = prompts.pop()
        self.assertEqual(text_draw.call_args.args, (sent_prompt,))
        self.assertEqual([c.args for c in ref_draw.call_args_list], [(png, "image/png", sent_prompt)] * 2)
        lookup.assert_any_call(catalog.dataset, brief, "random", "replicate")
        self.assertEqual(results["random"]["generation"]["reference_selection"]["selection_seed"], "replicate")
        lookup.side_effect = AssertionError("retried against changed library")
        self.assertEqual(scene_generation.generate(catalog, {"prompt": brief, "reference_policy": "auto",
                                                             "request_id": "auto", "aspect_ratio": "16:9"})["id"],
                         results["auto"]["id"])
        with self.assertRaises(RevisionConflict):
            scene_generation.generate(catalog, {"prompt": brief, "reference_policy": "none",
                                                "request_id": "auto", "aspect_ratio": "16:9"})
        text_draw.assert_called_once()
        self.assertEqual(ref_draw.call_count, 2)

    def test_missing_library_and_unsupported_game_fall_back_before_drawing(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        catalog = Catalog(root, root / "runs")
        stream = BytesIO()
        Image.new("RGB", (48, 27), "navy").save(stream, format="PNG")
        self.enterContext(patch.object(scene_generation, "gemini_key", return_value="fixture"))
        draw = self.enterContext(patch.object(scene_generation.gemini, "generate_image_with_details",
                                             return_value=(stream.getvalue(), {})))
        for brief in ("PUBG outdoor play", "A racing game"):
            case = scene_generation.generate(catalog, {"prompt": brief, "reference_policy": "auto"})
            selection = case["generation"]["reference_selection"]
            self.assertEqual((case["generation"]["mode"], selection["status"]), ("text", "no_match"))
            self.assertTrue(selection["reason"])
            self.assertNotIn("reference_url", case)
        for options in ({"reference_policy": "random", "reference_seed": ""},
                        {"reference_policy": "none", "reference_seed": "no"}, {"reference_policy": "all"}):
            with self.assertRaises(ValueError):
                scene_generation.generate(catalog, {"prompt": "PUBG", **options})
        self.assertEqual(draw.call_count, 2)

    def test_reference_frame_is_normalized_and_bound_to_generation_review_and_replay(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        stream = BytesIO()
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (18, 32), "green").save(stream, format="JPEG", exif=exif)
        raw = stream.getvalue()
        (root / "photo.jpg").write_bytes(raw)
        row = {"id": "gameplay", "title": "Field", "before": "photo.jpg", "after": "photo.jpg",
               "before_sha256": digest(raw), "after_sha256": digest(raw), "scene_group": "field-b",
               "group": "game", "split": "test", "license": "dataset license",
               "has_object_reference": True, "objects": [{"id": "racer", "category": "people", "bbox_xyxy": [0,0,5,10]}]}
        (root / "pairs.json").write_text(json.dumps({"version": 1, "cases": [row]}))
        catalog = Catalog(root, root / "runs")
        candidate = BytesIO()
        Image.new("RGB", (32, 18), "orange").save(candidate, format="PNG")
        key = self.enterContext(patch.object(scene_generation, "gemini_key", return_value="fixture"))
        draw = self.enterContext(patch.object(scene_generation.gemini, "generate_from_reference_with_details",
                                              return_value=(candidate.getvalue(), {"response_model_version": "v1"})))
        self.enterContext(patch.object(scene_generation, "image_model", return_value="model"))
        spec = {"case_id": row["id"], "frame": "after", "source_sha256": digest(raw)}
        payload = {"prompt": "Track at sunset", "reference": spec, "request_id": "regenerate", "aspect_ratio": "16:9"}
        case = scene_generation.generate(catalog, payload)
        pair = catalog.get(case["id"])
        png = pair.asset("reference").read_bytes()
        self.assertNotEqual(raw, png)
        self.assertEqual(case["generation"]["reference"], {**spec, "width": 32, "height": 18, "sha256": digest(png)})
        self.assertEqual(case["reference_sha256"], digest(png))
        self.assertEqual(case["generation"]["provider_receipt"]["response_model_version"], "v1")
        self.assertEqual((case["source_kind"], case["reference_url"]),
                         ("generated_scene", f"/media/{case['id']}/reference"))
        self.assertNotIn("parent_case_id", case)
        self.assertEqual((case["license"], case["scene_group"], case["split"]), ("dataset license", "field-b", "test"))
        self.assertEqual((case["objects"], case["has_object_reference"]), ([], False))
        self.assertEqual(pair.asset("before"), pair.asset("after"))
        draw.assert_called_once_with(png, "image/png", case["generation"]["model_prompt"], api_key="fixture",
                                     model="model", aspect_ratio="16:9")
        self.assertIn("supplied frame", case["generation"]["model_prompt"])
        self.assertTrue(case["generation"]["model_prompt"].endswith(payload["prompt"]))
        self.assertEqual(scene_generation.generate(catalog, payload)["id"], case["id"])
        key.assert_called_once()
        for override in ({"reference": {**spec, "source_sha256": "f"*64}}, {"reference": {**spec, "frame": "before"}}):
            with self.assertRaises(RevisionConflict):
                scene_generation.generate(catalog, {**payload, **override})
        with self.assertRaises(RevisionConflict):
            scene_generation.generate(catalog, {k:v for k,v in payload.items() if k != "reference"})
        checks = {"checks": {"intent_match":"pass","scene_preserved":"pass"}, "annotations": [], "reasons":["Plausible scene"]}
        interact = self.enterContext(patch("game_edit.review.interact", return_value=[{"type":"text","text":json.dumps(checks)}]))
        self.enterContext(patch.object(case_review, "gemini_key", return_value="fixture"))
        output = case_review.check_case(catalog, case, "review")
        review = output["semantic_review"]
        self.assertEqual((review["reference"], review["reference_sha256"]), ("reference_image_and_prompt", digest(png)))
        parts = interact.call_args.kwargs["parts"]
        self.assertIn("参考截图", parts[0]["text"])
        self.assertEqual([base64.b64decode(p["data"]) for p in parts if p["type"]=="image"], [png, candidate.getvalue()])
        self.assertEqual(case_review.check_case(catalog, case, "review")["semantic_review"], review)
        pair.asset("reference").write_bytes(candidate.getvalue())
        with self.assertRaises(RevisionConflict):
            case_review.check_case(catalog, case, "review")
        with self.assertRaises(RevisionConflict):
            scene_generation.generate(catalog, payload)
        interact.assert_called_once()
        draw.assert_called_once()

    def test_uploaded_reference_content_participates_in_request_identity(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        catalog = Catalog(root, root / "runs")
        def image(color):
            stream = BytesIO()
            Image.new("RGB", (32, 18), color).save(stream, format="PNG")
            return stream.getvalue()
        def upload(color):
            return {"frame":"upload", "source_image":"data:image/png;base64,"+base64.b64encode(image(color)).decode()}
        self.enterContext(patch.object(scene_generation, "gemini_key", return_value="fixture"))
        with patch.object(scene_generation.gemini, "generate_from_reference_with_details", return_value=(image("orange"), {})) as draw:
            payload = {"prompt": "A different scene", "reference": upload("blue"), "request_id": "upload"}
            for invalid in (None, {"frame":"upload"}, {**upload("blue"),"case_id":"parent"}, {"frame":"after"}):
                with self.assertRaises(ValueError):
                    scene_generation.generate(catalog, {**payload, "reference": invalid})
            draw.assert_not_called()
            case = scene_generation.generate(catalog, payload)
            self.assertEqual(case["generation"]["reference"]["frame"], "upload")
            self.assertEqual(scene_generation.generate(catalog, payload)["id"], case["id"])
            with self.assertRaises(RevisionConflict):
                scene_generation.generate(catalog, {**payload, "reference": upload("pink")})
            draw.assert_called_once()

    def test_widescreen_replay_preserves_ratio_and_rejects_ratio_change(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "pairs.json").write_text('{"version":1,"cases":[]}')
            catalog = Catalog(root, root / "runs")
            image = BytesIO()
            Image.new("RGB", (32, 18), "olive").save(image, format="PNG")
            payload = {"prompt": "Overhead camera over a car. HUD hidden.", "request_id": "pit", "aspect_ratio": "16:9"}
            with patch.object(scene_generation, "gemini_key", return_value="fixture"), \
                 patch.object(scene_generation, "image_model", return_value="gemini-fixture"), \
                 patch.object(scene_generation.gemini, "generate_image", return_value=image.getvalue()) as draw:
                case = scene_generation.generate(catalog, payload)
                self.assertEqual(case["generation"]["aspect_ratio"], "16:9")
                self.assertEqual(scene_generation.generate(catalog, payload)["id"], case["id"])
                with self.assertRaises(RevisionConflict):
                    scene_generation.generate(catalog, {**payload, "aspect_ratio": "3:2"})
                with self.assertRaises(ValueError):
                    scene_generation.generate(catalog, {**payload, "aspect_ratio": "4x9"})
                model_prompt = case["generation"]["model_prompt"]
                self.assertEqual(case["generation"]["prompt"], payload["prompt"])
                self.assertEqual(case["generation"]["mode"], "text")
                self.assertTrue(model_prompt.endswith(payload["prompt"]))
                self.assertIn("zoom of ordinary play", model_prompt)
                self.assertNotIn("supplied frame", model_prompt)
                draw.assert_called_once_with(model_prompt, api_key="fixture", model="gemini-fixture", aspect_ratio="16:9")

    def test_old_receipts_replay_without_credentials_or_new_model_calls(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "pairs.json").write_text('{"version":1,"cases":[]}')
            catalog = Catalog(root, root / "runs")
            image = BytesIO()
            Image.new("RGB", (12, 8), "blue").save(image, format="PNG")
            prompt = "A small harbour"
            with patch.object(scene_generation, "gemini_key", side_effect=AssertionError("looked up credentials")):
                for provider, seed in (("openai", None), ("local", 17)):
                    case = catalog.save(image.getvalue(), image.getvalue(), {
                        "title": prompt, "source_kind": "generated_scene", "objects": [],
                        "generation": {"provider": provider, "model": "historical", "seed": seed, "prompt": prompt},
                    })
                    request_id = provider + "-scene"
                    record = catalog.runs / "generations" / (digest(request_id.encode()) + ".json")
                    record.parent.mkdir(exist_ok=True, parents=True)
                    record.write_text(json.dumps({
                        "case_id": case["id"],
                        "fingerprint": digest(json.dumps([provider, prompt, prompt, None, seed]).encode()),
                    }))
                    payload = {"provider": provider, "prompt": prompt, "request_id": request_id}
                    if seed is not None:
                        payload["seed"] = seed
                    self.assertEqual(scene_generation.generate(catalog, payload)["id"], case["id"])
                    with self.assertRaises(RevisionConflict):
                        scene_generation.generate(catalog, {**payload, "prompt": "new harbour"})
                    with self.assertRaisesRegex(ValueError, "Gemini"):
                        scene_generation.generate(catalog, {**payload, "request_id": "new"})
