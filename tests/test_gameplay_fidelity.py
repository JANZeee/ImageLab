import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops

from game_edit import gameplay_fidelity as fid
from game_edit.catalog import Catalog, RevisionConflict, digest


def png(color, size=(96, 64)):
    out = BytesIO()
    Image.new("RGB", size, color).save(out, format="PNG")
    return out.getvalue()


ISSUE = {"aspect": "lighting", "evidence_ids": ["ref-1"], "observation": "The tile is over-lit.",
         "reference_observations": [{"id": "ref-1", "observation": "The road tile has a dark contact shadow."}],
         "inference": "The subject tile lacks the contact shadow visible on the reference road.",
         "applies_without_brief": True,
         "instruction": "Lower the local tile exposure."}
WITNESS = [{"id": "ref-1", "view_relation": "other_gameplay", "comparable_aspects": ["lighting"],
            "reason": "Player controlled view, comparable lighting."}]


def evaluation(verdict="needs_repair", *, usable=True, roi=None):
    return {"witnesses": [{**WITNESS[0], "view_relation": "other_gameplay" if usable else "non_gameplay_or_unverified"}],
            "status": verdict, "score": 48,
            "summary": "Baseline judgment.", "issues": [ISSUE], "brief_issues": [], "scope": "local",
            "roi": [250, 250, 500, 500] if roi is None else roi}


def preference(*, winner="A", score=65, intent_ok=True):
    return {"witnesses": WITNESS, "winner": winner, "score_a": score, "score_b": 48, "intent_a": intent_ok,
            "intent_b": True, "status_a": "pass", "status_b": "needs_repair", "summary": "Comparison.",
            "issues_a": [], "issues_b": [ISSUE], "brief_issues_a": [], "brief_issues_b": []}


class FidelityTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.cat = Catalog(self.root, self.root / "runs")
        pixels = png("blue")
        self.case = self.cat.save(pixels, pixels, {
            "title": "Road", "source_kind": "generated_scene", "generation": {"prompt": "An original road scene"},
            "group": "game", "split": "dev", "objects": [], "has_object_reference": False})
        self.payload = {"case_id": self.case["id"], "after_sha256": self.case["after_sha256"], "game": "asphalt"}
        reference = png("green")
        self.search = self.enterContext(patch.object(fid.gameplay_sources, "search_gameplay", return_value=[
            ({"sha256": digest(reference), "title": "Road", "source_url": "https://example.com/1"}, reference)]))
        self.ask = self.enterContext(patch.object(fid, "_ask"))
        self.draw = self.enterContext(patch.object(fid.gemini, "generate_from_reference_with_details",
                    return_value=(png("red", (96,96)), {"response_model_version": "test"})))
        self.enterContext(patch.object(fid, "gemini_key", return_value="unit-test"))
        self.enterContext(patch.object(fid, "image_model", side_effect=lambda role: "image-" + role))
        self.enterContext(patch.object(fid, "vision_model", side_effect=lambda role: "vision-" + role))
        self.enterContext(patch.object(fid.secrets, "choice", return_value="A"))

    def test_single_gallery_pass_is_independently_rechecked_without_redrawing(self):
        self.search.return_value[0][0]["discovery"]="pinned_public_frame"
        self.ask.side_effect=[evaluation("pass"),evaluation()]
        payload={**self.payload,"game":"endless-sky","repair":False}
        result=fid.run(self.cat,payload)["report"]
        self.assertEqual(result["status"],"disputed")
        self.assertEqual(result["confirmation_review"]["status"],"needs_repair")
        self.assertEqual(result["usage"],{"search":1,"review":1,"confirmation":1,"recheck":0,"draw":0})
        self.assertEqual(self.ask.call_args_list[1].args[0],"vision-recheck")
        self.draw.assert_not_called()
        self.ask.side_effect=[preference()]
        repaired=fid.run(self.cat,{**payload,"repair":True})["report"]
        self.assertEqual(repaired["usage"],{"search":1,"review":1,"confirmation":1,"recheck":1,"draw":1})
        self.assertEqual(repaired["status"],"improved")

    def test_review_only_then_local_repair_reuses_search_and_first_review(self):
        self.ask.side_effect = [evaluation(), preference()]
        checked = fid.run(self.cat, {**self.payload, "repair": False})["report"]
        self.assertEqual(checked["status"], "reviewed")
        self.assertEqual(checked["usage"], {"search":1,"review":1,"recheck":0,"draw":0})
        self.draw.assert_not_called()
        result = fid.run(self.cat, self.payload)
        record, case = result["report"], result["case"]
        self.assertEqual(record["status"], "improved")
        self.assertEqual(record["id"], checked["id"])
        self.assertEqual(case["parent_case_id"], self.case["id"])
        self.assertEqual(case["generation_origin"]["case_id"], self.case["id"])
        self.assertEqual(case["objects"], [])
        self.assertFalse(case["has_object_reference"])
        self.assertEqual(fid.latest(self.cat, case["id"]), record)
        self.assertEqual(fid.latest(self.cat, self.case["id"]), record)
        self.assertEqual(record["models"]["draw"], "image-edit")
        self.assertEqual(record["drawing"]["changed_bbox_xyxy"], [24,16,48,32])
        self.assertTrue(record["drawing"]["outside_roi_identical"])
        src = fid._pixels(fid.artifact(self.cat, record["id"], "source.png"))
        new = fid._pixels(fid.artifact(self.cat, record["id"], "candidate.png"))
        with Image.open(self.cat.get(case["id"]).asset("after")) as child:
            self.assertIsNone(ImageChops.difference(new, child).getbbox())
        self.assertEqual(ImageChops.difference(new, src).getbbox(), (24,16,48,32))
        self.assertEqual(fid.run(self.cat, self.payload)["report"], record)
        self.assertEqual((self.ask.call_count, self.draw.call_count, self.search.call_count), (2,1,1))
        check_calls = [c.args[0] for c in self.ask.call_args_list]
        self.assertEqual(check_calls, ["vision-review", "vision-recheck"])

    def test_tie_in_independent_comparison_does_not_publish_child(self):
        self.ask.side_effect=[evaluation(), preference(winner="tie", score=48)]
        result = fid.run(self.cat, self.payload)
        self.assertEqual(result["case"]["id"], self.case["id"])
        r = result["report"]
        self.assertEqual(r["status"], "original_retained")
        self.assertIsNone(r["candidate_case_id"])
        self.assertEqual(digest(fid.artifact(self.cat, r["id"], "candidate.png")), r["candidate_sha256"])
        self.assertEqual(len(self.cat.entries()),1)
        with self.assertRaises(KeyError):
            fid.artifact(self.cat, r["id"], "../report.json")

    def test_passing_original_bad_evidence_or_unbound_issue_never_draws(self):
        for game, verdict, expected in [
            ("asphalt", evaluation("pass"), "passed"), ("cs2", evaluation(usable=False), "insufficient_evidence"),
            ("apex", {**evaluation(), "issues":[{**ISSUE,"evidence_ids":["unknown"]}]}, "insufficient_evidence")]:
            self.ask.return_value=verdict
            with self.subTest(game=game):
                self.assertEqual(fid.run(self.cat, {**self.payload,"game":game})["report"]["status"], expected)
        self.draw.assert_not_called()

    def test_preserves_original_when_recheck_fails_or_no_sources(self):
        self.search.side_effect = fid.gameplay_sources.GameplaySourceError("offline")
        missing = fid.run(self.cat, self.payload)["report"]
        self.assertEqual(missing["usage"], {"search":1,"review":0,"recheck":0,"draw":0})
        self.assertEqual(missing["status"], "insufficient_evidence")
        self.search.side_effect = None
        self.ask.side_effect = [evaluation(), fid.gemini.GeminiError("verification failed")]
        request = {**self.payload, "game":"pubg"}
        r = fid.run(self.cat, request)["report"]
        self.assertEqual(r["status"], "error")
        self.assertEqual(fid.run(self.cat, request)["case"]["id"], self.case["id"])
        self.assertTrue(fid.artifact(self.cat, r["id"], "candidate.png"))
        self.draw.assert_called_once()

    def test_manual_reference_guides_whole_redraw_and_recheck(self):
        user_ref = png("yellow")
        raw = png("blue")
        case = self.cat.save(raw, raw, {
            "title":"Road","source_kind":"generated_scene", "group":"game","split":"dev", "objects":[],
            "generation":{"prompt":"Fog requested","reference":{"sha256":digest(user_ref)}}},
            attachments={"reference.png":user_ref})
        self.ask.side_effect = [{**evaluation(),"scope":"global","roi":[]},preference(intent_ok=False)]
        with patch.object(fid.gemini, "_generate_image", return_value=(png("red"),{})) as redraw:
            r = fid.run(self.cat, {**self.payload,"case_id":case["id"]})["report"]
        self.assertEqual(r["status"], "original_retained")
        self.assertEqual(r["models"]["draw"], "image-generation")
        self.assertEqual(r["user_reference_sha256"], digest(user_ref))
        self.assertEqual(redraw.call_args.kwargs["image_config"], {"aspectRatio": "3:2"})
        self.assertEqual(len([p for p in redraw.call_args.args[0] if "inlineData" in p]), 2)
        for call in self.ask.call_args_list:
            text = " ".join(x.get("text","") for x in call.args[2])
            self.assertIn("USER REFERENCE", text)
            self.assertIn("Fog requested",text)
        with self.assertRaises(RevisionConflict):
            fid.run(self.cat,{**self.payload,"after_sha256":"x"})

    def test_network_failure_retries_after_cooldown_without_repeating_paid_steps(self):
        self.search.side_effect = fid.gameplay_sources.GameplaySourceError("offline")
        failed = fid.run(self.cat, self.payload)["report"]
        self.assertIn("retry_search_at", failed)
        self.assertEqual(fid.run(self.cat, self.payload)["report"], failed)
        self.search.assert_called_once()
        self.ask.assert_not_called()
        path = self.cat.runs / "gameplay-fidelity" / failed["id"] / "report.json"
        fid.write_json(path, {**failed, "retry_search_at": "2000-01-01T00:00:00+00:00"})
        self.search.side_effect = None
        self.ask.return_value = evaluation("pass")
        passed = fid.run(self.cat, self.payload)["report"]
        self.assertEqual(passed["search_attempts"], 2)
        self.assertEqual(passed["usage"], {"search": 1, "review": 1, "draw": 0, "recheck": 0})
        self.assertEqual(passed["status"], "passed")
        self.assertNotIn("retry_search_at", passed)
        with patch.object(fid, "gemini_key", return_value=None):
            self.assertEqual(fid.run(self.cat, self.payload)["report"], passed)
        self.ask.assert_called_once()

    def test_safe_local_labels_and_owner_links_survive_restart_during_publication(self):
        pixels = png("blue")
        objects = [
            {"id": "lamp", "category": "light", "bbox_xyxy": [0, 0, 15, 9]},
            {"id": "car", "category": "vehicle", "bbox_xyxy": [25, 16, 35, 23]},
            {"id": "bar", "category": "health_bar", "bbox_xyxy": [55, 9, 75, 12], "owner_id": "car"},
        ]
        parent = self.cat.save(pixels, pixels, {"title": "Road", "objects": objects, "has_object_reference": True})
        request = {**self.payload, "case_id": parent["id"]}
        self.ask.side_effect = [evaluation(), preference()]
        save = self.cat.save
        def crash_after_save(*args, **kwargs):
            save(*args, **kwargs)
            raise OSError("interrupted before report publication")
        with patch.object(self.cat, "save", side_effect=crash_after_save), self.assertRaises(OSError):
            fid.run(self.cat, request)
        result = fid.run(self.cat, request)
        self.assertEqual(result["case"]["objects"], objects[:1])
        self.assertFalse(result["case"]["has_object_reference"])
        self.assertEqual(result["report"]["annotation_transfer"]["review_object_ids"], ["car", "bar"])
        self.assertEqual(result["report"]["annotation_transfer"]["parent_case_id"], parent["id"])
        self.assertEqual((self.ask.call_count, self.draw.call_count, self.search.call_count), (2, 1, 1))

    def test_wide_roi_uses_real_pixels_and_preserves_transparency_outside(self):
        rgba = Image.new("RGBA", (96, 64), (0, 0, 255, 180))
        source = fid._png(rgba)
        rect = [0, 0, 81, 10]
        record = {"intent": "blue tiles", "initial_review": {"roi": rect, "issues": [ISSUE]},
                  "models": {"draw": "test"}}
        def recolor(raw, *args, **kwargs):
            base = fid._pixels(raw)
            self.assertEqual(base.size, (96, 64))
            self.assertEqual(base.getcolors(), [(96 * 64, (0, 0, 255))])
            self.assertEqual(kwargs["aspect_ratio"], "3:2")
            return png("red", base.size), {}
        self.draw.side_effect = recolor
        output, receipt = fid._draw(record, source, None, "unit-test")
        self.assertEqual(receipt["changed_bbox_xyxy"], rect)
        with Image.open(BytesIO(output)) as after:
            self.assertEqual(after.getpixel((95, 63)), (0, 0, 255, 180))

    def test_global_redraw_marks_parent_labels_and_hud_for_new_review(self):
        pixels = png("blue")
        objects = [{"id": "sign", "category": "sign", "bbox_xyxy": [1, 1, 12, 7]}]
        parent = self.cat.save(pixels, pixels, {"title": "City", "objects": objects, "has_object_reference": True})
        self.ask.side_effect = [{**evaluation(), "scope": "global", "roi": []}, preference()]
        self.draw.return_value = (png("red"), {})
        parent_hud = {"hud_readings": {"fields": [{"key": "time", "value": 90}]}}
        with patch.object(fid.hud_annotations, "with_saved", return_value=parent_hud):
            result = fid.run(self.cat, {**self.payload, "case_id": parent["id"]})
        self.assertEqual(result["report"]["status"], "improved")
        self.assertEqual(result["case"]["objects"], [])
        self.assertFalse(result["case"]["has_object_reference"])
        transfer = result["case"]["annotation_transfer"]
        self.assertEqual(transfer["parent_objects_for_review"], objects)
        self.assertTrue(transfer["hud_review_required"])
        self.assertEqual(self.cat.get(parent["id"]).data["objects"], objects)

    def test_recheck_rejecting_all_evidence_cannot_select_candidate(self):
        recheck = {**preference(), "witnesses": [{**WITNESS[0], "view_relation": "non_gameplay_or_unverified"}]}
        self.ask.side_effect = [evaluation(), recheck]
        result = fid.run(self.cat, self.payload)
        self.assertEqual(result["report"]["status"], "original_retained")
        self.assertEqual(result["case"]["id"], self.case["id"])

    def test_brief_only_missing_props_cannot_trigger_drawing(self):
        source = png("blue")
        parent = self.cat.save(source, source, {"title": "Desert", "instruction": "A desert road with two cacti."})
        omission = {"requirement": "two cacti", "observation": "Only bare sand is visible on the roadside."}
        self.ask.return_value = {
            **evaluation(), "issues": [{**ISSUE, "applies_without_brief": False}],
            "brief_issues": [{**omission, "requirement_status": "missing"},
                             {"requirement": "a neon sign", "observation": "No sign visible.", "requirement_status": "missing"}],
        }
        r = fid.run(self.cat, {**self.payload, "case_id": parent["id"]})["report"]
        self.assertEqual(r["schema_version"], 3)
        self.assertEqual(r["initial_review"]["brief_issues"], [omission])
        self.assertEqual(r["initial_review"]["issues"], [])
        self.assertEqual(r["status"], "insufficient_evidence")
        self.draw.assert_not_called()

    def test_every_citation_must_have_a_matching_visible_observation(self):
        green, yellow = png("green"), png("yellow")
        self.search.return_value = [({"sha256": digest(x)}, x) for x in (green, yellow)]
        witnesses = [*WITNESS, {**WITNESS[0], "id": "ref-2"}]
        refs = ["ref-1", "ref-2"]
        for game, observations in [
            ("cs2", ISSUE["reference_observations"]),
            ("asphalt", [*ISSUE["reference_observations"], {"id": "ref-2", "observation": " "}]),
            ("apex", [*ISSUE["reference_observations"], {"id": "ref-1", "observation": "Second assertion."}]),
        ]:
            with self.subTest(game=game):
                self.ask.return_value = {**evaluation(), "witnesses": witnesses,
                    "issues": [{**ISSUE, "evidence_ids": refs, "reference_observations": observations}]}
                result = fid.run(self.cat, {**self.payload, "game": game})
                self.assertEqual(result["report"]["status"], "insufficient_evidence")
        self.draw.assert_not_called()

    def test_brief_only_gain_does_not_win_blind_comparison(self):
        omission = {"requirement": "original road scene", "observation": "The required scene is absent."}
        self.ask.side_effect = [
            {**evaluation(), "brief_issues": [{**omission, "requirement_status": "missing"}]},
            {**preference(), "status_b": "pass", "issues_b": [], "brief_issues_b": [{**omission, "requirement_status": "missing"}]},
        ]
        r = fid.run(self.cat, self.payload)["report"]
        self.assertEqual(r["status"], "original_retained")
        self.assertEqual(r["final_review"]["original_brief_issues"], [omission])
        instructions = r["drawing"]["prompt"].partition("Authorized visual adjustments:")[2]
        self.assertIn(ISSUE["instruction"], instructions)
        self.assertNotIn(omission["observation"], instructions)
        self.assertNotIn(omission["requirement"], instructions)

    def test_old_report_is_viewable_but_never_reused_for_current_repair(self):
        self.ask.return_value = evaluation()
        with patch.object(fid, "VERSION", 1):
            prev = fid.run(self.cat, {**self.payload, "repair": False})["report"]
        path = self.cat.runs / "gameplay-fidelity" / prev["id"] / "report.json"
        del prev["schema_version"]
        del prev["initial_review"]["brief_issues"]
        fid.write_json(path, prev)
        self.assertEqual(fid.latest(self.cat, self.case["id"]), prev)
        self.ask.return_value = evaluation("pass")
        now = fid.run(self.cat, self.payload)["report"]
        self.assertNotEqual(prev["id"], now["id"])
        self.assertEqual(fid.artifact(self.cat, prev["id"], "source.png"), fid.artifact(self.cat, now["id"], "source.png"))
        self.assertEqual(json.loads(path.read_bytes()), prev)
        self.assertEqual(self.ask.call_count, 2)

    def test_chase_geometry_can_diagnose_wrong_view_across_biomes(self):
        pixels = png("blue")
        parent = self.cat.save(pixels, pixels, {"title": "Desert", "instruction": "Desert chase-camera driving, no HUD."})
        self.ask.return_value = {
            **evaluation(), "scope": "global", "roi": [],
            "witnesses": [{"id": "ref-1", "view_relation": "matching_vehicle_chase", "comparable_aspects": [],
                           "reason": "Clearly visible rear chase geometry in an urban race."}],
            "issues": [{**ISSUE, "aspect": "camera", "observation": "The target sees only the roof.",
                        "reference_observations": [{"id": "ref-1", "observation": "Road horizon visible above the trunk."}],
                        "inference": "Camera height and pitch differ.", "instruction": "Lower the camera behind the car."}],
            "brief_issues": [{"requirement": "no HUD", "observation": "No HUD is visible.", "requirement_status": "satisfied"}],
        }
        report = fid.run(self.cat, {**self.payload, "case_id": parent["id"], "repair": False})["report"]
        review = report["initial_review"]
        self.assertEqual(report["status"], "reviewed")
        self.assertEqual(review["witnesses"][0]["comparable_aspects"], ["camera", "scale", "composition"])
        self.assertEqual(review["issues"][0]["aspect"], "camera")
        self.assertEqual(review["brief_issues"], [])

    def test_gameplay_evidence_cannot_support_a_different_dimension(self):
        self.ask.return_value = {**evaluation(), "witnesses": [
            {**WITNESS[0], "view_relation": "matching_vehicle_chase", "comparable_aspects": ["camera"]}]}
        report = fid.run(self.cat, self.payload)["report"]
        self.assertEqual(report["status"], "insufficient_evidence")
        self.assertEqual(report["initial_review"]["valid_reference_ids"], ["ref-1"])
        self.assertEqual(report["initial_review"]["issues"], [])
        self.draw.assert_not_called()
