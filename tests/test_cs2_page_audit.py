import json
import tempfile
import unittest
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image, ImageDraw

from game_edit import cs2_page_audit as audit
from game_edit import human_review, perception, reference_library, training_export
from game_edit.catalog import Catalog, RevisionConflict, digest


SUBTYPE = "07-buy-menu"
SIZE = (180, 70)


def png(color, cards=False):
    image = Image.new("RGB", SIZE, color)
    if cards:
        draw = ImageDraw.Draw(image)
        draw.text((4, 1), "BUY MENU", fill="white")
        for x, name in ((5, "SMOKE"), (95, "FRAG")):
            draw.text((x, 22), name, fill="white")
            draw.text((x, 42), "$300", fill="white")
    buf = BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue()


def price(owner, box):
    return {"key": "item_price", "label": "Item price", "owner": owner,
            "field_type": "number", "region": "middle_center", "region_id": "shop",
            "status": "observed", "evidence_type": "text", "raw_text": "$300",
            "value": 300, "unit": None, "bbox_xyxy": box}


class CS2PageAuditTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.catalog = Catalog(self.root, self.root / "runs")
        frame = png("#101818", cards=True)
        (self.root / "frame.png").write_bytes(frame)
        self.sha = digest(frame)
        self.readings = {"case_id": "buy", "image_sha256": self.sha, "image_size": list(SIZE),
                         "source": "dataset_import", "screen_type": "shop",
                         "fields": [price("smoke", [5, 42, 34, 56]), price("armor", [95, 42, 124, 56])]}
        self.plan = {"game": "cs2", "page_type": "shop", "page_subtype": SUBTYPE}
        self.row = {"id": "buy", "source_kind": "generated_scene", "objects": [],
                    "width": SIZE[0], "height": SIZE[1], "before": "frame.png", "after": "frame.png",
                    "after_sha256": self.sha, "generation": {"prompt": "CS2 buy menu", "page_plan": self.plan,
                    "reference_selection": {"policy": "auto", "status": "selected", "selected_id": "conditioning"}},
                    "hud_readings": self.readings}
        self.save_case()
        self.registry = reference_library.cs2_manifest_path(self.root)
        self.gen_ref = self.make_ref("conditioning", "generation", "capture-a", "#112233")
        self.held_out = self.make_ref("holdout", "audit", "capture-b", "#334455")
        self.write_registry([self.gen_ref, self.held_out])
        self.enterContext(patch.object(audit, "gemini_key", return_value="offline"))
        self.enterContext(patch.object(audit, "vision_model", return_value="offline-judge"))
        self.ask = self.enterContext(patch.object(audit.hud_reader, "_ask", side_effect=self.judge))
        self.query = {"case_ids": ["buy"], "purpose": "hud_ocr"}

    def save_case(self):
        (self.root / "pairs.json").write_text(json.dumps({"version": 1, "cases": [self.row]}), encoding="utf-8")

    def make_ref(self, name, role, origin, color):
        raw = png(color)
        rel = f"{'frames' if role == 'generation' else 'audit'}/{name}.png"
        path = self.registry.parent / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        return {"id": name, "game": "cs2", "role": role, "subtype": SUBTYPE, "page_type": "shop",
                "file": rel, "size": list(SIZE), "sha256": digest(raw), "origin_group": origin,
                "title": name, "attribution": origin, "author": origin, "license": "test",
                "source_url": f"https://example.test/{name}", "image_url": f"https://example.test/{name}.png",
                "limitations": "test fixture"}

    def write_registry(self, refs):
        self.registry.write_text(json.dumps({"game": "cs2", "library_version": "test", "frames": refs}), encoding="utf-8")

    def judge(self, api_key, model, parts, schema):
        if schema == audit.LAYOUT:
            return {"page": "match", "layout": "comparable", "observed_page": "buy menu", "evidence": "Two price cards"}
        self.assertEqual(schema, audit.OWNERS)
        # The literal must be read from pixels; the textual proposals should carry
        # only the position in the batch and the proposed control/owner.
        texts = [p["text"] for p in parts if p.get("type") == "text"]
        self.assertNotIn("$300", " ".join(texts))
        responses = []
        for cue in texts[1:]:
            proposal = json.loads(cue)
            index = proposal["index"]
            owner = ("smoke", "frag")[index]
            status = "supported" if proposal["candidate_owner"] == owner else "wrong_owner"
            responses.append({"index": index, "literal": "$300", "visible_owner": owner,
                              "decision": status, "cue": f"The card above this amount is {owner}."})
        return {"checks": list(reversed(responses))}

    def audit(self):
        return audit.run(self.catalog, "buy", self.sha)

    def approve_native_candidate_boxes(self):
        # A pre-existing native judge read both identical amounts and erroneously
        # accepted the owner of the FRAG card. The page-level veto must take priority.
        receipt = {"case_id": "buy", "image_sha256": self.sha,
                   "hud_sha256": perception._hud_signature(self.readings), "model": "offline-native",
                   "checks": [{"field_index": i, "legible": True, "location_correct": True, "owner_correct": True,
                               "raw_text": f["raw_text"], "primary": True} for i, f in enumerate(self.readings["fields"])]}
        training_export.persist_evidence(self.catalog, "buy", judge=receipt)

    def exported_fields(self):
        preflight = training_export.preflight(self.catalog, self.query)
        self.assertEqual(preflight["accepted"], 1, preflight["rows"])
        raw, _ = training_export.build(self.catalog, {**self.query, "preflight_id": preflight["preflight_id"]})
        stats = training_export.verify_archive(raw)
        with ZipFile(BytesIO(raw)) as archive:
            fields = json.loads(archive.read("samples/buy/annotations.json"))["fields"]
        self.assertEqual(stats["fields"], len(fields))
        return fields

    def test_same_amount_on_neighboring_cards_is_not_owner_evidence(self):
        receipt = self.audit()
        self.assertEqual(receipt["status"], "needs_review")
        self.assertEqual(receipt["reference"]["id"], "holdout")
        self.assertEqual([(c["index"], c["literal_match"], c["status"], c["visible_owner"])
                          for c in receipt["numeric_checks"]],
                         [(0, True, "supported", "smoke"), (1, True, "wrong_owner", "frag")])
        field = deepcopy(self.readings["fields"][0])
        field.update(raw_text="$500", value=500)
        check, = audit.verify_claims(Image.new("RGB", SIZE), [field], SUBTYPE, "offline", "test")
        self.assertEqual((check["literal_match"], check["status"]), (False, "unconfirmed_reading"))

    def test_signed_cache_expires_when_pixels_or_candidate_inputs_change(self):
        initial = self.audit()
        self.assertEqual(self.audit(), initial)
        self.assertEqual(self.ask.call_count, 2)
        original = deepcopy(self.readings["fields"])
        for change in ({"owner": "frag"}, {"label": "Bundle price"}, {"bbox_xyxy": [93, 42, 124, 56]},
                       {"status": "unreadable"}, {"evidence_type": "icon"}):
            with self.subTest(change=change):
                self.readings["fields"] = deepcopy(original)
                self.readings["fields"][1].update(change)
                self.save_case()
                self.assertIsNone(audit.saved(self.catalog, self.catalog.get("buy").data))
                revised = self.audit()
                self.assertNotEqual(revised["signature"], initial["signature"])
                self.assertEqual(audit.saved(self.catalog, self.catalog.get("buy").data), revised)
                self.readings["fields"] = deepcopy(original)
                self.save_case()
                self.assertEqual(self.audit(), initial)
        (self.root / "frame.png").write_bytes(png("#ff0099", cards=True))
        with self.assertRaises(RevisionConflict):
            self.audit()

    def test_holdout_excludes_conditioning_origin_copies_and_wrong_page(self):
        same_origin = self.make_ref("same-author", "audit", "capture-a", "#556677")
        copy_frame = self.make_ref("same-bytes", "audit", "other", "#112233")
        other_page = self.make_ref("results", "audit", "capture-c", "#abcdef")
        other_page["subtype"] = "10-match-results"
        conditioning = self.row["generation"]
        self.write_registry([self.gen_ref, same_origin, copy_frame, other_page, self.held_out])
        chosen, blob = audit.select_holdout(self.root, SUBTYPE, conditioning)
        self.assertEqual(chosen["id"], self.held_out["id"])
        self.assertEqual(digest(blob), self.held_out["sha256"])
        self.write_registry([self.gen_ref, same_origin, copy_frame, other_page])
        self.assertEqual(audit.select_holdout(self.root, SUBTYPE, conditioning), (None, None))

        # Conversely, a registered audit image must never be drawn from, even
        # when a separate generation entry points to an exact duplicate.
        disallowed = self.make_ref("disguised", "generation", "another", "#334455")
        self.write_registry([self.held_out, disallowed, self.gen_ref])
        for policy in ("random", "auto"):
            raw, selected = reference_library.select_reference(self.root, "CS2 buy menu", policy, plan=self.plan)
            self.assertEqual(selected["selected_id"], self.gen_ref["id"])
            self.assertEqual(digest(raw), self.gen_ref["sha256"])

    def test_holdout_matches_requested_settings_tab_or_round_stage(self):
        for subtype, field, available, requested in (
                ("06-settings", "page_variant", "audio", "video"),
                ("08-live-round", "live_stage", "active_round", "round_end")):
            with self.subTest(subtype=subtype):
                ref = {**self.held_out, "subtype": subtype, field: available}
                self.write_registry([ref])
                generation = {"page_plan": {field: requested}}
                self.assertEqual(audit.select_holdout(self.root, subtype, generation), (None, None))
                generation["page_plan"][field] = available
                self.assertEqual(audit.select_holdout(self.root, subtype, generation)[0]["id"], ref["id"])

    def test_case_frame_reencoded_for_generation_cannot_validate_its_own_pixels(self):
        source = (self.registry.parent / self.held_out["file"]).read_bytes()
        normalized = BytesIO()
        with Image.open(BytesIO(source)) as image:
            image.save(normalized, "PNG", compress_level=1)
        self.assertNotEqual(digest(normalized.getvalue()), digest(source))
        # scene_generation._reference_input records both of these signatures when
        # it accepts an existing case frame and normalizes it for the drawing API.
        generation = {"reference": {"frame": "after", "case_id": "old-capture",
                      "source_sha256": digest(source), "sha256": digest(normalized.getvalue())}}
        self.assertEqual(audit.select_holdout(self.root, SUBTYPE, generation), (None, None))

    def test_passed_readings_do_not_supply_a_missing_visual_witness(self):
        self.readings["fields"][1]["owner"] = "frag"
        self.save_case()
        self.write_registry([self.gen_ref])
        result = self.audit()
        self.assertEqual(result["status"], "inconclusive")
        self.assertIsNone(result["reference"])
        self.assertEqual([r["status"] for r in result["numeric_checks"]], ["supported", "supported"])
        self.assertEqual(self.ask.call_count, 1)

    def test_page_veto_reaches_training_zip_and_human_owner_correction_is_exportable(self):
        self.approve_native_candidate_boxes()
        self.audit()
        accepted = self.exported_fields()
        self.assertEqual([(f["owner"], f["raw_text"]) for f in accepted], [("smoke", "$300")])

        review = human_review.get_review(self.catalog, "buy")
        labels = []
        for row in review["labels"]:
            revised = {k: row[k] for k in ("id", "action", "value")}
            if revised["value"].get("owner") == "armor":
                revised.update(action="edit", value={**revised["value"], "owner": "frag"})
            labels.append(revised)
        human_review.save_review(self.catalog, {"case_id": "buy", "after_sha256": self.sha,
            "source_digest": review["source_digest"], "base_revision": review["revision"],
            "status": "approved", "labels": labels})
        self.assertEqual({(f["owner"], f["verification"]) for f in self.exported_fields()},
                         {("smoke", "human_review"), ("frag", "human_review")})

    def test_auto_reference_keeps_numbers_out_until_the_current_labels_pass(self):
        self.approve_native_candidate_boxes()
        self.assertEqual(training_export.preflight(self.catalog, self.query)["accepted"], 0)
        self.audit()
        valid_token = training_export.preflight(self.catalog, self.query)["preflight_id"]
        self.readings["fields"][0]["label"] = "Smoke price"
        self.save_case()
        self.approve_native_candidate_boxes()
        self.assertEqual(training_export.preflight(self.catalog, self.query)["accepted"], 0)
        with self.assertRaises(RevisionConflict):
            training_export.build(self.catalog, {**self.query, "preflight_id": valid_token})
        self.audit()
        self.assertEqual([f["owner"] for f in self.exported_fields()], ["smoke"])

    def test_currency_with_a_unit_cannot_bypass_the_numeric_veto(self):
        # Numeric schema permits an explicit currency code. Here the saved label
        # includes extra glyphs missing from the visible FRAG card and a bad owner.
        self.readings["fields"][1].update(raw_text="$300 USD", unit="USD")
        self.save_case()
        self.approve_native_candidate_boxes()
        receipt = self.audit()
        self.assertEqual([r["index"] for r in receipt["numeric_checks"]], [0, 1])
        self.assertEqual(receipt["numeric_checks"][1]["status"], "unconfirmed_reading")
        self.assertEqual([f["owner"] for f in self.exported_fields()], ["smoke"])
