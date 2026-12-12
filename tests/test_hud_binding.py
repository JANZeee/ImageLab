import base64
import json
import unittest
from copy import deepcopy
from io import BytesIO
from unittest.mock import patch

from PIL import Image

from game_edit import hud_binding


def reading(key, value, box, owner=None):
    field = {"key": key, "label": key, "value": value, "raw_text": str(value), "bbox_xyxy": list(box),
             "field_type": "number" if type(value) is int else "text", "status": "observed",
             "region_id": "panel", "evidence_type": "text"}
    if owner:
        field["owner"] = owner
    return field


def conflict_report():
    return {"fields": [
        reading("gold", 21, (100, 10, 122, 23), "panel #2"),
        reading("villages", 21, (100, 10, 122, 23), "panel #1"),
    ]}


def response(decisions):
    return [{"type": "text", "text": json.dumps({"decisions": decisions})}]


def choose(target=0, choice=0, literal="21", cue="Yellow coin immediately left of the digits"):
    return {"target": target, "choice": choice, "literal": literal, "cue": cue}


class HudBindingTests(unittest.TestCase):
    def setUp(self):
        self.image = Image.new("RGB", (320, 120), "#151823")
        self.image.paste("#ebaf21", (78, 10, 92, 21))

    def test_equal_values_on_distinct_rows_and_same_role_duplicates_do_not_trigger(self):
        fields = [reading("traction", "ON", (140, 20, 158, 32)),
                  reading("stability", "ON", (140, 48, 158, 60)),
                  reading("stability", "ON", (140, 48, 158, 60))]
        report = {"fields": deepcopy(fields)}
        with patch.object(hud_binding.gemini, "interact") as vision:
            hud_binding.prepare(report)
            hud_binding.resolve(report, self.image, model="vision", api_key="test")
        self.assertEqual(report, {"fields": fields})
        vision.assert_not_called()

    def test_two_candidates_share_one_crop_and_a_decision_keeps_the_right_owner(self):
        report = conflict_report()
        raw = self.image.tobytes()
        safe = reading("round", 4, (125, 55, 137, 72))
        report["fields"].append(deepcopy(safe))
        hud_binding.prepare(report)
        group, = report["binding_review"]["groups"]
        self.assertEqual(len(group["choices"]), 2)
        self.assertTrue(all(f["value"] is None and f["status"]=="unreadable" for f in report["fields"][:2]))
        with patch.object(hud_binding.gemini, "interact", return_value=response([choose()])) as vision:
            hud_binding.resolve(report, self.image, model="vision", api_key="test")
            saved = deepcopy(report)
            hud_binding.prepare(report)
            hud_binding.resolve(report, self.image, model="vision", api_key="test")
            self.assertEqual(report, saved)
        vision.assert_called_once()
        parts = vision.call_args.kwargs["parts"]
        self.assertEqual([p["type"] for p in parts], ["text","text","image"])
        instructions = json.loads(parts[1]["text"])
        self.assertEqual(instructions["target"], 0)
        self.assertEqual([o["role"] for o in instructions["options"]], ["gold","villages"])
        self.assertTrue(all(o["owner"] is None for o in instructions["options"]))
        self.assertNotIn("21", parts[1]["text"])
        tile = Image.open(BytesIO(base64.b64decode(parts[2]["data"]))).convert("RGB")
        self.assertTrue(any(color == (27,219,234) for _,color in tile.getcolors(tile.width*tile.height)))
        self.assertEqual(self.image.tobytes(), raw)
        winner, ordinary = report["fields"]
        self.assertEqual((winner["key"],winner["value"],winner["raw_text"],winner["binding_status"]),
                         ("gold",21,"21","supported"))
        self.assertEqual(ordinary, safe)
        review = report["binding_review"]
        self.assertEqual((review["status"],review["calls"]), ("reviewed",1))
        loser, = review["rejected"]
        self.assertEqual((loser["key"], loser["original_value"], loser["binding_status"]), ("villages",21,"rejected"))

    def test_missing_credentials_or_invalid_vote_never_promotes_conflicting_values(self):
        report = conflict_report()
        hud_binding.prepare(report)
        with patch.object(hud_binding.gemini,"interact") as vision:
            hud_binding.resolve(report,self.image,model="vision",api_key="")
            self.assertEqual(report["binding_review"]["calls"], 0)
            vision.assert_not_called()
        for vote in [choose(literal="021"),choose(choice=2),choose(choice=True),choose(choice=-1),
                     choose(cue="  "),choose(cue="x"*501),choose(target="0"),choose(target=13)]:
            with self.subTest(vote=vote):
                task = deepcopy(report)
                with patch.object(hud_binding.gemini,"interact",return_value=response([vote])):
                    hud_binding.resolve(task,self.image,model="vision",api_key="test")
                self.assertNotEqual(task["binding_review"]["status"], "reviewed")
                self.assertTrue(all(f["status"]=="unreadable" and f["value"] is None for f in task["fields"]))
                self.assertEqual(task["binding_review"]["rejected"],[])

    def test_failure_and_duplicate_target_keep_distinct_claims_pending(self):
        report = conflict_report()
        report["fields"] += [reading("cost",30,(25,72,48,90)), reading("balance",30,(25,72,48,90))]
        hud_binding.prepare(report)
        for reply in [response([choose(),choose()]), [{"type":"text","text":"{"}]]:
            with self.subTest(reply=reply):
                task = deepcopy(report)
                with patch.object(hud_binding.gemini,"interact",return_value=reply) as model:
                    hud_binding.resolve(task,self.image,model="vision",api_key="test")
                    hud_binding.resolve(task,self.image,model="vision",api_key="test")
                self.assertEqual(task["binding_review"]["status"], "unavailable")
                self.assertEqual(len(task["fields"]),4)
                self.assertTrue(all(f["value"] is None for f in task["fields"]))
                model.assert_called_once()
        with patch.object(hud_binding.gemini,"interact",side_effect=hud_binding.gemini.GeminiError("model unavailable")):
            hud_binding.resolve(report,self.image,model="vision",api_key="test")
        self.assertEqual(report["binding_review"]["status"], "unavailable")
        self.assertTrue(all(f["value"] is None for f in report["fields"]))

    def test_unidentified_sibling_abstains_while_named_and_caption_grounded_readings_survive(self):
        report = conflict_report()
        unknown = reading("gold", 6, (44,10,64,23), "panel #1")
        named = reading("gold", 42, (120,40,145,58), "Alice")
        anchored = reading("gold", 38, (120,70,145,88), "panel #3")
        anchored["bbox_evidence"]={"method":"caption_alignment","caption_bbox_xyxy":[30,70,77,88]}
        report["fields"].extend([unknown,deepcopy(named),deepcopy(anchored)])
        hud_binding.prepare(report)
        with patch.object(hud_binding.gemini,"interact",return_value=response([choose()])):
            hud_binding.resolve(report,self.image,model="vision",api_key="test")
        hud_binding.guard_unbound_siblings(report)
        hud_binding.guard_unbound_siblings(report)
        self.assertEqual((unknown["status"],unknown["value"],unknown["raw_text"]),("unreadable",None,"6"))
        unresolved, = report["binding_review"]["unresolved"]
        self.assertEqual((unresolved["key"],unresolved["original_value"]),("gold",6))
        self.assertEqual(report["binding_review"]["status"],"needs_review")
        self.assertIn(named,report["fields"])
        self.assertIn(anchored,report["fields"])
