import unittest
from io import BytesIO
from unittest.mock import patch

from PIL import Image,ImageDraw

from game_edit import cs2_feedback_diagnosis as diagnosis


def frame(color):
    target = BytesIO()
    Image.new("RGB", (250, 120), color).save(target, "PNG")
    return target.getvalue()


class FeedbackDiagnosisTests(unittest.TestCase):
    def setUp(self):
        self.image = frame("gray")
        self.reference = frame("red")
        self.enterContext(patch.object(diagnosis, "gemini_key", return_value="stub"))
        self.enterContext(patch.object(diagnosis.hud_ocr, "evidence", return_value=[]))
        self.ask = self.enterContext(patch.object(diagnosis.hud_reader, "_ask"))
        self.answer = {"visual_findings": [], "price_repairs": [], "note": "Fixture."}
        self.ask.return_value = self.answer
        self.fields = [{"key":"item_price","owner":"SMOKE","label":"Item price","status":"observed",
                        "raw_text":"$300","evidence_type":"text","bbox_xyxy":[14,20,32,28]}]

    def run_with(self, subtype):
        return diagnosis.diagnose(self.image, self.reference, subtype, self.fields, model="offline")

    def test_queue_move_preserves_disjoint_destination_and_source(self):
        self.answer["visual_findings"] = [{"kind":"misplaced_queue", "source":[250,300,750,650],
            "destination":[0,750,100,970], "preserve":[], "instruction":"Relocate compact panel.",
            "evidence":"Central modal vs upper-right native component."}]
        finding, = self.run_with("02-matchmaking")["findings"]
        self.assertEqual(finding["source_bbox"], [75,30,162,90])
        self.assertEqual(finding["target_bbox"], [188,0,242,12])
        self.assertIsNone(finding["keep_bbox"])
        self.assertEqual(self.run_with("07-buy-menu")["findings"], [])

    def test_wallet_requires_a_distinct_readable_copy_to_preserve(self):
        row = {"kind":"duplicate_balance", "source":[0,0,100,100], "destination":[], "preserve":[0,0,100,100],
               "evidence":"Extra wallet in the UI.", "instruction":"Erase only the redundant readout."}
        self.answer["visual_findings"] = [row]
        for box in ([0,0,100,100], [], [-5,0,100,100], [50,0,15,9]):
            row["preserve"] = box
            self.assertEqual(self.run_with("07-buy-menu")["findings"], [])
        row["preserve"] = [750,400,1000,550]
        finding, = self.run_with("07-buy-menu")["findings"]
        self.assertEqual(finding["keep_bbox"], [100,90,138,120])
        self.assertIsNone(finding["target_bbox"])

    def test_price_wrong_owner_keeps_literal_and_generates_no_visual_action(self):
        row = {"field_index":0, "literal":"$300", "actual_owner":"FRAG", "price_box":[167,56,233,128],
               "evidence":"FRAG is visibly printed on the same tile."}
        self.answer["price_repairs"] = [row, dict(row)]
        result = self.run_with("07-buy-menu")
        finding, = result["findings"]
        self.assertEqual(finding["action"], "label")
        self.assertEqual(finding["proposal"]["owner"], "FRAG")
        self.assertEqual(finding["proposal"]["bbox_xyxy"], self.fields[0]["bbox_xyxy"])
        row["literal"] = "$500"
        self.answer["price_repairs"] = [row]
        self.assertEqual(self.run_with("07-buy-menu")["findings"], [])

    def test_same_page_without_issues_needs_no_action(self):
        self.assertEqual(self.run_with("07-buy-menu")["findings"], [])
        with self.assertRaises(ValueError):
            diagnosis.diagnose(self.image, self.image, "07-buy-menu", self.fields)

    def test_partial_provider_response_cannot_route_a_draw(self):
        self.answer["visual_findings"] = [{"kind":"duplicate_balance","source":[0,0,30,40]}]
        with self.assertRaises(ValueError):
            self.run_with("07-buy-menu")

    def test_snap_to_numeric_span_only_with_local_overlap(self):
        words = [[{"text":"$300","box":[13,18,31,26]}],[{"text":"$300","box":[101,82,120,94]}]]
        self.assertEqual(diagnosis._price_box([11,17,30,26], "$300", words), [13,18,31,26])
        self.assertEqual(diagnosis._price_box([49,43,70,56], "$300", words), [49,43,70,56])

    def wallet_case(self):
        before = Image.new("RGB",(250,120),"black")
        native, extra = [20,8,40,18], [55,8,75,18]
        ImageDraw.Draw(before).rectangle((22,9,38,16),fill="white")
        after = before.copy()
        after.paste(before.crop(native), extra)
        def save(im):
            raw = BytesIO()
            im.save(raw, "PNG")
            return raw.getvalue()
        base, child = save(before), save(after)
        finding = {"kind":"duplicate_balance","action":"pixels","source_bbox":native,
                   "keep_bbox":extra, "instruction":"Erase the legitimate header wallet."}
        parent_witness = {"verdict":"pass","value":"$450","image_sha256":diagnosis.digest(base),
                          "reference_sha256":diagnosis.digest(self.reference)}
        bad_witness = {**parent_witness,"verdict":"fail","image_sha256":diagnosis.digest(child)}
        return base,child,finding,parent_witness,bad_witness

    def test_verified_parent_swaps_reversed_boxes_and_protects_original(self):
        base,child,finding,good,bad = self.wallet_case()
        r = diagnosis.confirm_wallet_regions(child,self.reference,finding,bad,prior_bytes=base,prior_witness=good)
        self.assertEqual((r["decision"],r["method"]),("swap","verified_parent_pixels"))
        self.assertEqual(r["finding"]["source_bbox"],finding["keep_bbox"])
        self.assertEqual(r["finding"]["keep_bbox"],finding["source_bbox"])
        self.assertNotEqual(r["finding"]["instruction"],finding["instruction"])
        self.ask.assert_not_called()
        corrected = diagnosis.confirm_wallet_regions(child,self.reference,r["finding"],bad,prior_bytes=base,prior_witness=good)
        self.assertEqual(corrected["decision"],"keep")

    def test_duplicate_needs_both_findings_on_the_current_frame(self):
        base,child,finding,good,bad = self.wallet_case()
        for witness in (good,{**bad,"verdict":"pass"},{**bad,"reference_sha256":"stale"}):
            r=diagnosis.confirm_wallet_regions(child,self.reference,finding,witness,prior_bytes=base,prior_witness=good)
            self.assertEqual(r["decision"],"abstain")
        self.ask.assert_not_called()

    def test_ambiguous_location_without_verified_history_cannot_dispatch_a_draw(self):
        base,child,finding,good,bad = self.wallet_case()
        self.ask.return_value={"decision":"ambiguous","evidence":"Two equivalent slots.","readout":"$450",
                               "remove":[],"preserve":[]}
        for extra in ({},{"prior_bytes":base,"prior_witness":{**good,"image_sha256":"bad"}}):
            r=diagnosis.confirm_wallet_regions(child,self.reference,finding,bad,model="offline",**extra)
            self.assertEqual(r["decision"],"abstain")
            self.assertIsNone(r["finding"])
        self.assertEqual(self.ask.call_count,2)
        parts=self.ask.call_args.args[2]
        self.assertEqual(len(parts),3)
        self.assertNotIn(finding["instruction"],parts[0]["text"])

    def test_blind_localization_must_establish_both_regions_on_the_same_readout(self):
        base,child,finding,good,bad = self.wallet_case()
        self.ask.return_value={"decision":"grounded","evidence":"Slot A interrupts a control.",
                               "readout":"$450","remove":[67,220,150,300],"preserve":[67,80,150,160]}
        r=diagnosis.confirm_wallet_regions(child,self.reference,finding,bad,model="offline")
        self.assertEqual((r["decision"],r["method"]),("swap","independent_region_witness"))
        self.ask.return_value["readout"]="$350"
        self.assertEqual(diagnosis.confirm_wallet_regions(child,self.reference,finding,bad,model="offline")["decision"],"abstain")

    def test_verified_parent_restores_only_added_pixels_without_drawing(self):
        base,child,finding,good,bad = self.wallet_case()
        r = diagnosis.confirm_wallet_regions(child,self.reference,finding,bad,prior_bytes=base,prior_witness=good)
        image, trace = diagnosis.restore_wallet_from_prior(child,base,r)
        self.assertEqual(image,base)
        self.assertEqual((trace["status"],trace["outside_changed_pixels"],trace["protected_changed_pixels"],trace["drawing_calls"]),
                         ("restored",0,0,0))
        self.assertGreater(trace["changed_pixels"],0)
        for invalid in ({**r,"prior_sha256":"old"},{**r,"image_sha256":"stale"},
                        {**r,"method":"independent_region_witness"},{**r,"decision":"abstain"},
                        {**r,"changed_bbox":[0,0,5,8]}):
            self.assertIsNone(diagnosis.restore_wallet_from_prior(child,base,invalid)[0])

    def test_single_changed_alpha_outside_remove_refuses_restoration(self):
        base,child,finding,good,bad = self.wallet_case()
        r = diagnosis.confirm_wallet_regions(child,self.reference,finding,bad,prior_bytes=base,prior_witness=good)
        with Image.open(BytesIO(child)) as im:
            altered = im.convert("RGBA")
        pixel = (finding["source_bbox"][0],finding["source_bbox"][1])
        altered.putpixel(pixel,(*altered.getpixel(pixel)[:3],155))
        raw = BytesIO()
        altered.save(raw,"PNG")
        changed = raw.getvalue()
        r["image_sha256"]=diagnosis.digest(changed)
        image, trace = diagnosis.restore_wallet_from_prior(changed,base,r)
        self.assertIsNone(image)
        self.assertEqual((trace["status"], trace["outside_changed_pixels"],trace["protected_changed_pixels"]),("skipped",1,1))
