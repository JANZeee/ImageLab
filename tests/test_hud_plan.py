import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image
from PIL.PngImagePlugin import PngInfo

from game_edit import hud_plan, pixel_labels, scene_generation
from game_edit.catalog import Catalog, RevisionConflict


def field(key, text, region="top_left"):
    return {"key": key, "text": text, "caption": key.upper(), "region": region}


def plan(*fields):
    return hud_plan.freeze({"mode": "text" if fields else "hidden", "palette": "ice", "fields": list(fields)}, "test")


class PlannedHudTests(unittest.TestCase):
    def test_layout_and_ink_share_a_frame_and_preserve_background(self):
        p = plan(field("cultures", "18"), field("harvest", "READY"), field("water", "40%", "bottom_right"))
        source = BytesIO()
        Image.new("RGB", (997, 641), "navy").save(source, format="PNG")
        out, labels = hud_plan.render(source.getvalue(), p)
        with Image.open(BytesIO(out)) as im:
            self.assertEqual(im.getpixel((450, 390)), (0, 0, 128))
            for f, label in zip(p["fields"], labels, strict=True):
                panel = hud_plan.panel_box(f, im.size)
                l, t, r, b = label["bbox_xyxy"]
                self.assertTrue(panel[0] <= l < r <= panel[2] and panel[1] <= t < b <= panel[3])
                self.assertGreater(len(im.crop((l,t,r,b)).getcolors(10000)), 1)
                self.assertEqual(label["attributes"]["label"], f["text"])
        self.assertEqual(hud_plan.render(source.getvalue(), plan()), (source.getvalue(), []))
        with self.assertRaises(ValueError):
            plan(field("x", "one"), field("x", "two"))

    def test_new_generation_preserves_native_image_and_keeps_intent_out_of_labels(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root/"pairs.json").write_text('{"version":1,"cases":[]}')
        catalog = Catalog(root, root/"runs")
        src = BytesIO()
        Image.new("RGB", (720,480), "navy").save(src, format="PNG")
        p = plan(field("streak", "TRIPLE"), field("lives", "8", "bottom_right"))
        req = {"prompt": "An arcade minigame", "request_id": "plan", "plan_hud": True, "use_game_memory": False}
        with (patch.object(scene_generation, "gemini_key", return_value="fixture"),
              patch.object(hud_plan, "prepare", return_value=p) as planner,
              patch.object(hud_plan, "render", side_effect=AssertionError("unexpected HUD overlay")),
              patch.object(scene_generation.gemini, "generate_image", return_value=src.getvalue()) as drawer):
            c = scene_generation.generate(catalog, req)
            self.assertEqual(scene_generation.generate(catalog, req)["id"], c["id"])
            with self.assertRaises(RevisionConflict):
                scene_generation.generate(catalog, {**req, "plan_hud": False})
            planner.assert_called_once()
            drawer.assert_called_once()
        self.assertIn("TRIPLE", drawer.call_args.args[0])
        self.assertEqual(c["generation"]["hud_expectations"]["fields"][1]["text"], "8")
        self.assertNotIn("hud_plan", c["generation"])
        self.assertFalse(c["has_object_reference"])
        self.assertEqual(c["objects"], [])
        self.assertEqual(src.getvalue(), catalog.get(c["id"]).asset("after").read_bytes())
        self.assertEqual(pixel_labels.report(catalog, c["id"], c["after_sha256"])["rows"], [])

    def test_provider_png_is_preserved_even_with_embedded_metadata(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root/"pairs.json").write_text('{"version":1,"cases":[]}')
        catalog = Catalog(root, root/"runs")
        meta = PngInfo()
        meta.add_text("source", "native image")
        buf = BytesIO()
        Image.new("RGB",(64,48),"navy").save(buf,format="PNG",pnginfo=meta,compress_level=1)
        raw = buf.getvalue()
        with (patch.object(scene_generation, "gemini_key", return_value="fixture"),
              patch.object(scene_generation.gemini,"generate_image_with_details",return_value=(raw,{}))):
            c = scene_generation.generate(catalog, {"prompt":"An original race", "reference_policy":"none",
                                                     "use_game_memory":False})
        self.assertEqual(catalog.get(c["id"]).asset("after").read_bytes(),raw)
        self.assertEqual(c["generation"]["native_output_sha256"],c["after_sha256"])

    def test_historical_rendered_frame_still_supports_pixel_recheck_and_export(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root/"pairs.json").write_text('{"version":1,"cases":[]}')
        catalog = Catalog(root, root/"runs")
        src = BytesIO()
        Image.new("RGB", (720,480), "navy").save(src, format="PNG")
        p = plan(field("streak", "TRIPLE"), field("lives", "8", "bottom_right"))
        image, objects = hud_plan.render(src.getvalue(), p)
        c = catalog.save(image, image, {"source_kind":"generated_scene","generation":{"hud_plan":p},
                         "has_object_reference":True,"objects":objects,"target_ids":[]})
        def reread(_image, boxes, _model):
            self.assertEqual(len(boxes), 2)
            return [{"legibility":"clear", "observed_text":"TRIPLE" if b[0] < 200 else "3"} for b in boxes]
        with patch.object(pixel_labels, "_read_regions", side_effect=reread):
            result = pixel_labels.report(catalog, c["id"], c["after_sha256"], read_pixels=True)
        self.assertEqual([f["status"] for f in result["hud_plan"]["fields"]], ["matched","needs_review"])
        self.assertEqual(result["hud_plan"]["fields"][1]["observed_text"], "3")
        known = next(r for r in result["rows"] if r["status"] == "matched")
        l,t,r,b = known["bbox_xyxy"]
        second = {**known, "source":"hud_reading", "bbox_xyxy":[l-1,t-1,r+1,b+1]}
        with patch.object(pixel_labels, "report", return_value={**result, "rows":[*result["rows"], second]}):
            with ZipFile(BytesIO(pixel_labels.export(catalog, c["id"], c["after_sha256"]))) as z:
                exported = json.loads(z.read("manifest.json"))["objects"]
                self.assertEqual([obj["bbox_xyxy"] for obj in exported], [known["bbox_xyxy"]])
