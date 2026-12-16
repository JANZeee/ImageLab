import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

from game_edit import annotation_policy
from game_edit import data_engine as engine
from game_edit import frame_annotations as fa
from game_edit.catalog import Catalog
from game_edit.job_progress import Cancelled

REVIEW, RECHECK = "gemini-3.1-flash-lite", "gemini-4-argon"


def field(i):
    x = 10 + 30 * i
    return {"label": "Points", "key": "score", "owner": f"Row {i}", "raw_text": str(10+i), "value": 10+i,
                "status": "observed", "evidence_type": "text", "field_type": "number", "bbox_xyxy": [x, 20, x+18, 32]}


def local(f):
    return {"text": f["raw_text"], "bbox_xyxy": f["bbox_xyxy"], "score": .98,
                "cross_view": {"status": "supported", "views": 2, "score": .94, "alternatives": []}}


def judge(image, rows, subtype, model, key):
    return [{"index": i, "claim": engine.audit.claim(f), "literal_match": True,
                 "observed_literal": f["raw_text"], "visible_owner": f["owner"],
                 "judge_decision": "supported", "status": "supported", "evidence": "Same row"}
            for i, f in enumerate(rows)]


class NumericRoutingTests(unittest.TestCase):
    def setUp(self):
        self.image = Image.new("RGB", (960, 180))
        self.rows = [field(i) for i in range(20)]
        self.ask = self.enterContext(patch.object(engine.audit, "verify_claims", side_effect=judge))
        self.enterContext(patch.object(engine, "gemini_key", return_value=""))

    def reviewer(self, mode="adaptive", **kw):
        return engine.NumericReview(self.image, "gameplay", mode=mode, review=REVIEW,
                                    recheck=RECHECK, signature="v1/"+mode, **kw)

    def test_ppocr_gate_rejects_shifted_partial_duplicate_conflicting_or_weak_words(self):
        f = field(0)
        w = local(f)
        self.assertTrue(engine.local_support(f, [w]))
        for words in ([w, w], [dict(w, text="1")], [dict(w, bbox_xyxy=[11, 20, 14, 32])],
                      [dict(w, bbox_xyxy=[24, 20, 42, 32])], [dict(w, score=.76)],
                      [dict(w, cross_view=dict(w["cross_view"], views=1))],
                      [dict(w, cross_view=dict(w["cross_view"], alternatives=["11"]))]):
            self.assertFalse(engine.local_support(f, words))

    def test_never_change_provider_or_use_unknown_more_expensive_or_same_model(self):
        self.assertTrue(engine.cheaper_review(REVIEW, RECHECK))
        for name in ("openai:gpt-4o-mini", RECHECK, "gemini-unknown"):
            self.assertFalse(engine.cheaper_review(name, RECHECK))
        self.assertFalse(engine.cheaper_review(RECHECK, REVIEW))

    def test_standard_review_still_sees_pixels_and_conflicts_are_not_promoted(self):
        def verify(*args):
            checks = judge(*args)
            if args[3] == REVIEW:
                checks[0].update(status="wrong_owner", judge_decision="wrong_owner")
                checks[1].update(status="uncertain", judge_decision="uncertain")
            return checks
        self.ask.side_effect = verify
        rows = self.rows[:9]
        rev = self.reviewer(words=[local(f) for f in rows[:8]])
        results = rev.run(rows)
        self.assertEqual([(c.args[3], len(c.args[1])) for c in self.ask.call_args_list],
                         [(REVIEW, 8), (RECHECK, 3)])
        self.assertEqual([r["status"] for r in results], ["conflict"]+["supported"]*8)
        self.assertEqual(rev.receipt(results, rows)["escalated"], 2)
        self.assertEqual(rev.receipt(results, rows)["hard_examples"][0]["reason"], "conflict")

    def test_mixed_small_batch_stays_together_and_extra_still_requires_a_judge(self):
        rev = self.reviewer(words=[local(field(1))])
        rev.run(self.rows[:3])
        rev.run([field(1)], extra=True)
        self.assertEqual([call.args[3] for call in self.ask.call_args_list], [RECHECK, REVIEW])

    def test_retry_reuses_only_completed_batches_and_cannot_exceed_limit(self):
        cache = Path(self.enterContext(tempfile.TemporaryDirectory())) / "cache"
        self.ask.side_effect = [judge(self.image, self.rows[:8], "", "", ""), Cancelled()]
        with self.assertRaises(Cancelled):
            self.reviewer("limited", cache=cache, sha="a"*64).run(self.rows)
        self.ask.reset_mock()
        self.ask.side_effect = judge
        rev = self.reviewer("limited", cache=cache, sha="a"*64)
        results = rev.run(self.rows)
        self.assertEqual(self.ask.call_count, 1)
        receipt = rev.receipt(results, self.rows)
        self.assertEqual((receipt["reused"], receipt["pending"]), (8, 4))
        stronger = self.reviewer("full", cache=cache, sha="a"*64)
        checks = stronger.run(self.rows)
        self.assertEqual(self.ask.call_count, 2)
        self.assertEqual(stronger.receipt(checks, self.rows)["reused"], 16)
        self.reviewer("full", cache=cache, sha="b"*64).run(self.rows)
        self.assertEqual(self.ask.call_count, 5)

    def test_failed_recheck_deferred_without_losing_other_batches(self):
        self.ask.side_effect = [RuntimeError("offline"), judge(self.image, self.rows[8:10], "", "", "")]
        rev = self.reviewer()
        results = rev.run(self.rows[:10])
        self.assertTrue(rev.failed)
        self.assertEqual([c["status"] for c in results], ["deferred"]*8+["supported"]*2)
        self.assertEqual(rev.receipt(results, self.rows)["pending"], 0)

    def test_same_frame_reuse_matches_owner_not_just_index(self):
        rows = [field(0), field(1)]
        checks = judge(self.image, rows, "", "", "")
        checks[0]["claim"][1] = "Different row"
        result = self.reviewer().run(rows, {"numeric_checks": checks, "model": RECHECK, "page_subtype": "gameplay"})
        self.assertEqual([c["route"] for c in result], ["full", "page_audit"])
        self.assertEqual(self.ask.call_args.args[1], [field(0)])

    def test_actual_parent_reuses_only_unchanged_context_and_preserves_retry_results(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict("os.environ", {"RAZERIMAGELAB_SETTINGS_DIR":str(root/"settings"),
                                                    "RAZERIMAGELAB_OCR_MODELS":""}))
        self.enterContext(patch.object(fa, "_gemini_words", return_value={"words":[]}))
        self.enterContext(patch.object(fa, "_ground_words", return_value={"words":[]}))
        self.enterContext(patch.object(fa, "vision_model", side_effect=lambda r: REVIEW if r=="review" else RECHECK))
        extra = self.enterContext(patch.object(fa, "_discover_numbers", return_value=[]))
        fields = [dict(field(0), key="health", region_id="healthbar", label="Health"),
                  dict(field(19), key="speed", region_id="dashboard", label="Speed")]
        self.enterContext(patch.object(fa.hud_annotations, "report_for",
                                      return_value={"fields":fields, "screen_type":"gameplay"}))
        (root/"pairs.json").write_text('{"version":1,"cases":[]}', encoding="utf8")
        cat = Catalog(root, root/"runs")
        def encode(frame):
            data = BytesIO()
            frame.save(data, "PNG")
            return data.getvalue()
        raw = encode(self.image)
        parent = cat.save(raw, raw, {"source_kind":"screenshot","objects":[]})
        annotation_policy.save_defaults({"targets":"none","ocr_engine":"vlm","revision":"initial"})
        def process(case):
            args = (cat, case["id"], case["after_sha256"])
            fa.enqueue(*args, retry=True)
            fa.process(*args)
            return fa.status(*args)["ocr"]
        self.assertEqual(process(parent)["data_engine"]["full"], 2)
        self.image.putpixel((585, 25), (255,255,255))
        child = cat.save(raw, encode(self.image), {"source_kind":"model_edit", "parent_frame":"after",
                         "parent_case_id":parent["id"], "parent_image_sha256":parent["after_sha256"],"objects":[]})
        ocr = process(child)
        self.assertEqual([c["route"] for c in ocr["numeric_checks"]], ["parent","full"])
        self.assertEqual(len(self.ask.call_args.args[1]), 1)
        self.assertEqual(process(child), ocr)
        self.assertEqual(self.ask.call_count, 2)
        self.assertEqual(extra.call_count, 2)

    def test_task_mode_ocr_route_two_pass_budget_and_archive(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict("os.environ", {"RAZERIMAGELAB_SETTINGS_DIR": str(root/"settings")}))
        self.enterContext(patch.object(annotation_policy, "available", return_value=["ppocr", "vlm"]))
        self.enterContext(patch.object(fa, "vision_model", side_effect=lambda r: REVIEW if r=="review" else RECHECK))
        self.enterContext(patch.object(fa, "gemini_key", return_value=""))
        self.enterContext(patch.object(annotation_policy, "local_words", return_value=[local(field(0))]))
        self.enterContext(patch.object(fa.hud_annotations, "report_for", return_value={"fields": self.rows[:12]}))
        discover = self.enterContext(patch.object(fa, "_discover_numbers", return_value=self.rows[12:]))
        (root/"pairs.json").write_text('{"version":1,"cases":[]}', encoding="utf8")
        cat = Catalog(root, root/"runs")
        content = BytesIO()
        self.image.save(content, "PNG")
        raw = content.getvalue()
        source = cat.save(raw, raw, {"source_kind":"screenshot", "objects":[]})
        cid, sha = source["id"], source["after_sha256"]
        annotation_policy.save_defaults({"targets": "none", "ocr_engine": "ppocr", "revision": "initial", "hud_review": "limited"})
        fa.enqueue(cat, cid, sha)
        fa.process(cat, cid, sha)
        receipt = fa.status(cat, cid, sha)
        self.assertEqual(receipt["status"], "ready")
        self.assertEqual(discover.call_args.kwargs["model"], REVIEW)
        report = receipt["ocr"]["data_engine"]
        self.assertEqual((report["standard"], report["full"], report["full_batches"], report["pending"]), (1, 11, 2, 8))
        self.assertEqual([row["index"] for row in report["hard_examples"]], list(range(12,20)))
        with ZipFile(BytesIO(fa.export(cat, cid, sha))) as z:
            exported = json.loads(z.read("ocr.json"))
            self.assertEqual(exported["data_engine"], report)
            self.assertEqual(len(exported["verified_hud_numbers"]), 12)
            self.assertEqual(z.read("image.png"), raw)
        child = cat.save(raw, raw, {"source_kind": "model_edit", "parent_frame": "after",
                         "parent_image_sha256": sha, "parent_case_id": cid, "objects": []})
        self.assertEqual(annotation_policy.policy(cat, cat.get(child["id"]))["hud_review"], "limited")
        fa.apply_policy(cat, dict(case_id=cid, after_sha256=sha, **{**receipt["annotation_policy"],"hud_review":"full"}))
        fa.process(cat, cid, sha)
        result = fa.status(cat, cid, sha)["ocr"]
        self.assertEqual(result["data_engine"]["pending"], 0)
        self.assertEqual(len(result["verified_hud_numbers"]), 20)
        self.assertEqual(discover.call_args.kwargs["model"], RECHECK)
        self.assertEqual(annotation_policy.policy(cat, cat.get(child["id"]))["hud_review"], "full")
