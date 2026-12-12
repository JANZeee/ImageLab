import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit import cs2_feedback_labels as labels, cs2_page_audit as audit, hud_annotations
from game_edit.catalog import Catalog, RevisionConflict, digest


class FeedbackLabelTests(unittest.TestCase):
    def setUp(self):
        buf = BytesIO()
        Image.new("RGB", (100, 40), "black").save(buf, "PNG")
        self.image = buf.getvalue()
        self.sha = digest(self.image)
        self.field = {"key": "item_price", "label": "Item price", "owner": "Smoke", "raw_text": "$300",
                      "field_type": "number", "value": 300, "unit": None, "bbox_xyxy": [20, 12, 46, 30],
                      "region": "middle_center", "region_id": "shop", "evidence_type": "text", "status": "observed"}
        self.reading = {"image_sha256": self.sha, "image_size": [100, 40], "fields": [self.field],
                        "screen_type": "shop", "model": "reader"}
        self.proposal = {**self.field, "owner": "FRAG"}
        self.finding = {"action": "label", "source_bbox": self.field["bbox_xyxy"],
                        "field_index": 0, "evidence": "FRAG on the same card", "proposal": self.proposal}

    @staticmethod
    def check(row, **changes):
        return {"index": 0, "status": "supported", "claim": audit.claim(row), "literal_match": True,
                "observed_literal": row["raw_text"], "visible_owner": row["owner"],
                "evidence": "Named card and a price inside the outlined pixels.", **changes}

    def repair(self, changes=None, finding=None):
        def verify(image, rows, *args):
            return [self.check(row, **(changes or {})) for row in rows]
        with patch.object(audit, "verify_claims", side_effect=verify):
            return labels.repair_labels(self.image, self.reading, "07-buy-menu",
                                        [finding or self.finding], model="offline")

    def test_exact_read_and_owner_required_without_touching_parent(self):
        for failure in ({"visible_owner": "item #4"}, {"evidence": ""}, {"status": "wrong_owner"},
                        {"observed_literal": "300"}, {"visible_owner": "SMOKE"}):
            with self.subTest(failure=failure):
                out, trace = self.repair(failure)
                self.assertEqual(out, self.reading)
                self.assertEqual(trace["changes"][0]["status"], "rejected")
        out, trace = self.repair()
        self.assertEqual(out["fields"][0]["owner"], "FRAG")
        self.assertEqual(trace["draw_calls"], 0)
        self.assertEqual(self.field["owner"], "Smoke")

    def test_conflicting_or_stale_geometry_never_reaches_reviewer(self):
        self.reading["fields"].append({**self.field, "key": "other", "bbox_xyxy": [60, 10, 90, 30]})
        for finding in ({**self.finding, "source_bbox": [1, 1, 5, 5]},
                        {**self.finding, "proposal": {**self.proposal, "bbox_xyxy": [60, 10, 90, 30]}}):
            with patch.object(audit, "verify_claims") as verify:
                out, _ = labels.repair_labels(self.image, self.reading, "07-buy-menu", [finding], model="offline")
                self.assertEqual(out, self.reading)
                verify.assert_not_called()
        with self.assertRaises(RevisionConflict):
            labels.repair_labels(self.image, {**self.reading, "image_sha256": "stale"},
                                 "07-buy-menu", [self.finding], model="offline")

    def test_wallets_require_distinct_visible_accounts(self):
        field = {**self.field, "key": "player_currency", "label": "Player balance"}
        def veto(owners, witnesses):
            rows = [{**field, "owner": owner} for owner in owners]
            checks = [self.check(r, index=i, visible_owner=witnesses[i]) for i, r in enumerate(rows)]
            return labels._duplicate_wallets(rows, checks)
        self.assertEqual(veto(["header #1", "footer #2"], ["top balance", "player wallet"]), {0, 1})
        self.assertEqual(veto(["Talon", "Talon"], ["Talon balance", "Talon balance"]), {0, 1})
        self.assertEqual(veto(["Talon", "Rex"], ["Talon balance", "Rex balance"]), set())
        rows = [field, {**field, "key": "team_balance", "label": "Team balance", "owner": "Team"}]
        checks = [self.check(rows[0], visible_owner="Player wallet"), self.check(rows[1], index=1, visible_owner="Team wallet")]
        self.assertEqual(labels._duplicate_wallets(rows, checks), set())

    def test_shared_item_class_alone_cannot_support_a_price_owner(self):
        def match(owner, visible):
            field = {**self.field, "owner": owner}
            return labels._specific_owner(field, self.check(field, visible_owner=visible))
        self.assertFalse(match("SMOKE GRENADE", "HE GRENADE"))
        self.assertFalse(match("ARMOR", "HELMET + ARMOR"))
        self.assertTrue(match("SMOKE", "SMOKE GRENADE"))

    def test_version_is_atomic_idempotent_and_visible_to_normal_hud_export(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "pairs.json").write_text(json.dumps({"version": 1, "cases": []}), encoding="utf-8")
            cat = Catalog(base, base / "runs")
            parent = cat.save(self.image, self.image, {"source_kind": "generated_scene", "objects": [],
                              "generation": {"page_plan": {"game": "cs2", "page_subtype": "07-buy-menu"}}})
            fixed, trace = self.repair()
            args = (cat, parent["id"], self.sha, self.image, fixed)
            options = {"branch": "label only", "trace": trace, "request_id": "revision-1"}
            child = labels.publish_version(*args, **options)
            self.assertEqual(labels.publish_version(*args, **options)["id"], child["id"])
            self.assertEqual(child["parent_case_id"], parent["id"])
            self.assertEqual(cat.get(child["id"]).asset("after").read_bytes(), self.image)
            self.assertEqual(hud_annotations.report_for(cat, child["id"])["fields"][0]["owner"], "FRAG")
            with self.assertRaises(RevisionConflict):
                labels.publish_version(*args, **{**options, "trace": {}})


if __name__ == "__main__":
    unittest.main()
