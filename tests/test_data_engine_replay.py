import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import replay_data_engine as cli


class DataEngineReplayTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def save(self, root, sha, source="local_ppocr"):
        case = "private-name"
        path = root / "frame-labels-v5" / case / sha / "report.json"
        path.parent.mkdir(parents=True)
        fields = [{"key": "speed", "owner": "private-owner", "raw_text": str(i),
                   "bbox_xyxy": [10, 10, 20, 20]} for i in range(3)]
        checks = [{"index": i, "claim": cli.audit.claim(fields[i]), "status": verdict}
                  for i, verdict in enumerate(("wrong_owner", "supported", "uncertain"))]
        checks[2]["claim"][1] = "different-owner"
        payload = {"case_id": case, "image_sha256": sha, "prompt": "secret-input",
                   "ocr": {"word_source": source, "words": [], "numeric_checks": checks,
                           "hud": {"fields": fields, "image_sha256": sha}}}
        path.write_text(json.dumps(payload), encoding="utf8")
        return path

    def test_saved_disagreement_is_counted_and_duplicate_frames_are_stable(self):
        a, b = self.root / "a", self.root / "b"
        self.save(a, "a" * 64, source="gemini")
        self.save(a, "b" * 64, source="windows_ocr")
        original = self.save(b, "a" * 64)
        raw = original.read_bytes()
        with patch.object(cli.data_engine, "local_support", side_effect=lambda f, w: f["raw_text"] == "0") as gate:
            result = cli.replay([a, b])
            self.assertEqual(gate.call_count, 2)
            self.assertEqual(result, cli.replay([b, a]))
        self.assertEqual(original.read_bytes(), raw)
        self.assertEqual(result["unique_images"], 2)
        self.assertEqual(result["skipped_reports"], {"duplicate_image": 1})
        self.assertEqual(result["excluded_checks"], {"claim_mismatch": 2})
        totals = result["totals"]
        self.assertEqual(totals["match_rate"], .5)
        self.assertEqual(totals["matched"]["reasons"], {"wrong_owner": 1})
        self.assertEqual(totals["unmatched"]["supported"], 1)
        self.assertEqual(totals["unavailable"]["total"], 2)
        self.assertNotRegex(json.dumps(result), "private-|secret-input")

    def test_cli_is_read_only_and_rejects_stale_or_damaged_reports(self):
        path = self.save(self.root, "d" * 64)
        path.write_text("{", encoding="utf8")
        stale = self.save(self.root, "e" * 64)
        stale.write_text(stale.read_text().replace("e" * 64, "f" * 64), encoding="utf8")
        out = self.root / "report.json"
        with patch("builtins.print"):
            cli.main(["--runs", str(self.root), "--out", str(out)])
        result = json.loads(out.read_bytes())
        self.assertEqual(result["skipped_reports"], {"identity_mismatch": 1, "invalid_report": 1})
        self.assertIsNone(result["totals"]["match_rate"])
        with self.assertRaises(SystemExit), patch("sys.stderr"):
            cli.main(["--runs", str(self.root), "--out", str(stale)])

    def test_simulated_two_pass_budget_reuses_verdicts_without_network(self):
        path = self.save(self.root, "a" * 64)
        report = json.loads(path.read_bytes())
        report.update(status="ready", image_size=[600, 100])
        ocr = report["ocr"]
        fields = [{"raw_text": str(i), "owner": "private-owner", "key": "score", "status": "observed",
                   "evidence_type": "text", "field_type": "number", "bbox_xyxy": [20*i, 0, 20*i+15, 20],
                   "source": "gemini_region_reading" if i >= 17 else "initial"} for i in range(19)]
        ocr["hud"]["fields"] = fields
        ocr["words"] = [{"text": "0", "bbox_xyxy": fields[0]["bbox_xyxy"], "score": .99,
                         "cross_view": {"views": 2, "status": "supported", "score": .99}}]
        ocr["numeric_checks"] = [{"index": i, "claim": cli.audit.claim(f), "status": "supported",
                                  "judge_decision": "supported", "literal_match": True, "evidence": "cue",
                                  "visible_owner": "private-owner", "observed_literal": f["raw_text"]}
                                 for i, f in enumerate(fields)]
        ocr["numeric_checks"][-1].update(status="wrong_owner", judge_decision="wrong_owner")
        path.write_text(json.dumps(report), encoding="utf8")
        incomplete = self.save(self.root, "b" * 64)
        ocr["numeric_checks"].pop()
        report["image_sha256"] = ocr["hud"]["image_sha256"] = "b" * 64
        incomplete.write_text(json.dumps(report), encoding="utf8")
        out = self.root / "simulation.json"
        with (patch.object(cli.audit, "verify_claims", side_effect=AssertionError("No model calls")),
              patch("builtins.print")):
            cli.main(["--runs", str(self.root), "--simulate", "--out", str(out)])
        result = json.loads(out.read_bytes())
        sim = result["simulation"]
        self.assertEqual((sim["comparable_images"], sim["skipped_images"], sim["checks"]), (1, 1, 19))
        self.assertIsNone(result["cases"][1]["simulation"])
        totals = sim["totals"]
        self.assertEqual(totals, result["cases"][0]["simulation"])
        self.assertEqual(totals["full"]["full_batches"], 4)
        self.assertEqual(totals["adaptive"], {"full_batches": 3, "standard_batches": 1, "supported": 18,
                                              "deferred": 0, "deferred_supported": 0})
        self.assertEqual(totals["limited"], {"full_batches": 2, "standard_batches": 1, "supported": 17,
                                             "deferred": 2, "deferred_supported": 1})
        self.assertNotRegex(json.dumps(result), "private-|secret-input")
