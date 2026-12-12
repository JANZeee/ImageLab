import base64
import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw

from game_edit.catalog import Catalog, digest
from game_edit.lab import LabServer
from game_edit.model_policy import vision_model


def png(image):
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def url(raw):
    return "data:image/png;base64," + base64.b64encode(raw).decode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class LayoutWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("game_edit.case_review.review_edit", return_value={
            "status": "pass", "source": "vlm_estimate", "reasons": ["fixture"], "annotations": [],
        }))
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.enterContext(patch.dict("os.environ", {
            "RAZERIMAGELAB_SETTINGS_DIR": str(self.root / "settings"), "GEMINI_API_KEY": "layout-fixture",
        }))
        (self.root / "pairs.json").write_text(
            '{"version":1,"cases":[]}', encoding="utf-8"
        )
        self.catalog = Catalog(self.root, self.root / "runs")
        server = LabServer(0, self.catalog)
        self.port = server.server_port
        self.addCleanup(server.server_close)
        worker = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}
        )
        worker.start()
        self.addCleanup(worker.join, 3)
        self.addCleanup(server.shutdown)
        self.scene = Image.new("RGBA", (48, 32), (25, 37, 49, 255))
        self.scene.putpixel((0, 0), (17, 40, 89, 0))
        self.raw = png(self.scene)
        self.objects = [
            {
                "id": "archer",
                "category": "people",
                "bbox_xyxy": [2, 6, 9, 25],
                "description": "弓箭手",
            },
            {
                "id": "guard",
                "category": "people",
                "bbox_xyxy": [31, 2, 40, 28],
                "description": "卫兵",
            },
        ]
        self.request = {
            "frame": "upload",
            "source_image": url(self.raw),
            "instruction": "请在场景中加入弓箭手和卫兵。",
            "objects": self.objects,
        }
        marker = Image.new("RGBA", (9, 12))
        draw = ImageDraw.Draw(marker)
        draw.ellipse((3, 1, 5, 4), fill="#ffe674")
        draw.rectangle((2, 4, 6, 8), fill="#cd7526")
        draw.line((3, 8, 2, 10), fill="#1571df", width=2)
        draw.line((5, 8, 6, 10), fill="#1571df", width=2)
        self.material = png(marker)
        self.assets = {obj["id"]: url(self.material) for obj in self.objects}

    def test_revise_uploaded_snapshot_without_uploading_it_again(self):
        original = self.http("/api/layouts", self.request, 201)["plan"]
        update = {
            "frame": "upload",
            "source_plan_id": original["plan_id"],
            "source_sha256": original["source_sha256"],
            "objects": self.objects[:1],
            "instruction": "只放置第一个人",
        }
        new = self.http("/api/layouts", update, 201)["plan"]
        self.assertEqual(new["source_sha256"], original["source_sha256"])
        self.assertNotEqual(new["plan_id"], original["plan_id"])
        self.assertEqual(
            len(self.http("/api/layouts/" + original["plan_id"])["objects"]), 2
        )
        self.http("/api/layouts", {**update, "source_sha256": "stale"}, 409)

    def test_ground_contact_separates_body_labels_and_reuses_one_cloud_appearance(self):
        plan = self.http("/api/layouts", self.request, 201)["plan"]
        path = "/api/layouts/" + plan["plan_id"] + "/render"
        exact = {"provider": "gemini", "plan_sha256": plan["plan_sha256"]}
        ground = {**exact, "ground_contact": {"protected_boxes": [[0, 28, 48, 32]]}}
        with patch("game_edit.layout_cloud.generate_layout_sprites",
                   return_value={k: self.material for k in self.assets}) as generate:
            grounded = self.http(path, ground, 201)["case"]
            legacy = self.http(path, exact, 201)["case"]
            self.assertEqual(self.http(path, ground, 201)["case"]["id"], grounded["id"])
            generate.assert_called_once()
            with patch.dict("os.environ", {"GEMINI_EDIT_MODEL": "gemini-second-appearance"}):
                replacement = self.http(path, ground, 201)["case"]
            self.assertNotEqual(replacement["id"], grounded["id"])
            self.assertEqual(generate.call_count, 2)
            self.assertEqual(generate.call_args.kwargs["model"], "gemini-second-appearance")
        self.assertNotEqual(grounded["id"], legacy["id"])
        self.assertEqual(grounded["objects"], legacy["objects"])
        proof = grounded["layout_verification"]
        self.assertEqual(proof["outside_allowed_support_changed_pixels"], 0)
        self.assertGreater(proof["outside_body_alpha_changed_pixels"], 0)
        self.assertEqual(proof["outside_changed_pixels"], proof["outside_body_box_changed_pixels"])
        raw_shadow = self.http(grounded["shadow_url"])
        self.assertEqual(digest(raw_shadow), proof["ground_contact"]["shadow_opacity_sha256"])
        with Image.open(BytesIO(raw_shadow)) as shadow, Image.open(BytesIO(self.http(grounded["alpha_url"]))) as alpha:
            self.assertFalse(ImageChops.multiply(alpha, shadow).getbbox())
            self.assertFalse(shadow.crop((0, 28, 48, 32)).getbbox())
        self.assertNotIn("ground_contact", legacy["layout_verification"])
        self.http(path, {**exact, "ground_contact": {"protected_boxes": [self.objects[0]["bbox_xyxy"]]}}, 400)
        self.http(path, {**exact, "ground_contact": {"support_bbox_xyxy": [-1, 0, 8, 8]}}, 400)
        path = "/api/objects/diagnose"
        args = {"case_id": grounded["id"], "object_id": "archer", "after_sha256": grounded["after_sha256"]}
        diagnostic = self.http(path, args)["diagnostic"]
        self.assertEqual(diagnostic["evidence"]["protected_changed_pixels"], 0)
        self.catalog.get(grounded["id"]).asset("shadow").write_bytes(self.raw)
        self.http(path, args, 409)

    def test_frozen_actor_contract_runs_through_render_diagnostics_and_label_revision(self):
        contract = {"foot_region_xyxy": [15, 23, 22, 28], "height_range_px": [18, 22],
                    "protected_boxes": [[28, 5, 38, 26]]}
        obj = {**self.objects[0], "bbox_xyxy": [3, 1, 41, 31], "actor_geometry": contract}
        plan = self.http("/api/layouts", {**self.request, "objects": [obj]}, 201)["plan"]
        self.assertEqual(plan["objects"][0]["actor_geometry"], contract)
        material = Image.new("RGBA", (19, 28))
        draw = ImageDraw.Draw(material)
        draw.ellipse((6, 2, 12, 8), fill="#eeaa66")
        draw.rectangle((4, 8, 14, 20), fill="#cf4a3e")
        draw.rectangle((5, 19, 8, 25), fill="#464960")
        draw.rectangle((11, 19, 14, 25), fill="#464960")
        request = {"provider": "assets", "plan_sha256": plan["plan_sha256"], "assets": {"archer": url(png(material))}}
        endpoint = "/api/layouts/" + plan["plan_id"] + "/render"
        case = self.http(endpoint, request, 201)["case"]
        measured = case["layout_verification"]["objects"][0]
        self.assertEqual(measured["planned_bbox_xyxy"], obj["bbox_xyxy"])
        self.assertNotEqual(measured["bbox_xyxy"], measured["planned_bbox_xyxy"])
        self.assertEqual(case["objects"][0]["bbox_xyxy"], measured["bbox_xyxy"])
        args = {"case_id": case["id"], "object_id": "archer", "after_sha256": case["after_sha256"], "policy": "exact"}
        check = self.http("/api/objects/diagnose", args)["diagnostic"]
        self.assertEqual(check["classification"], "pass")
        self.assertEqual(check["layout_policy"], "actor_geometry")
        self.assertEqual(check["evidence"]["actor_geometry"], measured["actor_geometry"])
        self.assertEqual(self.http(endpoint, request, 201)["case"]["id"], case["id"])
        self.assertEqual(sha(self.http(case["alpha_url"])), case["alpha_sha256"])
        revised = self.http("/api/annotations", {"case_id": case["id"], "annotation_revision": None,
                            "objects": [{**case["objects"][0], "bbox_xyxy": obj["bbox_xyxy"]}]}, 201)["case"]
        args["label_revision"] = revised["label_revision"]
        self.assertEqual(self.http("/api/objects/diagnose", args)["diagnostic"]["classification"], "annotation_error")
        relabeled = self.http("/api/objects/repair", args, 201)
        self.assertEqual(relabeled["case"]["objects"][0]["bbox_xyxy"], measured["bbox_xyxy"])
        self.assertEqual(relabeled["receipt"]["changed_pixels"], 0)
        self.catalog.get(case["id"]).asset("alpha").write_bytes(self.raw)
        self.http("/api/objects/diagnose", args, 409)

    def test_recover_saved_cloud_sheet_offline_without_requesting_generation_again(
        self,
    ):
        plan = self.http("/api/layouts", self.request, 201)["plan"]
        path = "/api/layouts/" + plan["plan_id"] + "/render"
        payload = {"provider": "gemini", "plan_sha256": plan["plan_sha256"]}

        def initially_unusable(source, plan, *, api_key, model, sheet_sink):
            sheet_sink(self.material)
            raise ValueError("素材图需要复核")

        with (
            patch.dict("os.environ", {"GEMINI_API_KEY": "mock"}),
            patch(
                "game_edit.layout_cloud.generate_layout_sprites",
                side_effect=initially_unusable,
            ) as generate,
            patch(
                "game_edit.layout_cloud.split_layout_sheet",
                return_value={k: self.material for k in self.assets},
            ) as split,
        ):
            self.http(path, payload, 400)
            result = self.http(path, payload, 201)["case"]
            generate.assert_called_once()
            split.assert_called_once_with(
                self.material, [o["id"] for o in self.objects]
            )
            self.assertEqual(
                result["layout_appearance_sheet"]["sha256"], digest(self.material)
            )

    def test_optional_matte_repair_requires_the_bound_reserved_color_sheet(self):
        from game_edit.layout_cloud import split_layout_sheet

        plan = self.http("/api/layouts", {**self.request, "objects": self.objects[:1]}, 201)["plan"]
        sheet = Image.new("RGB", (60, 80), "#ff00ff")
        draw = ImageDraw.Draw(sheet)
        draw.ellipse((22, 6, 37, 24), fill="#ae7543")
        draw.rectangle((16, 22, 42, 52), fill="#42403d")
        draw.rectangle((19, 50, 26, 70), fill="#333535")
        draw.rectangle((33, 50, 39, 70), fill="#333535")
        raw = png(sheet)

        def generate(source, frozen, *, api_key, model, sheet_sink):
            sheet_sink(raw)
            return split_layout_sheet(raw, ["archer"])

        path = "/api/layouts/" + plan["plan_id"] + "/render"
        payload = {"provider": "gemini", "plan_sha256": plan["plan_sha256"]}
        with patch("game_edit.layout_cloud.generate_layout_sprites", side_effect=generate):
            case = self.http(path, payload, 201)["case"]
        args = {"case_id": case["id"], "object_id": "archer", "after_sha256": case["after_sha256"],
                "matte_policy": "reserved_spill"}
        report = self.http("/api/objects/diagnose", args)["diagnostic"]
        self.assertEqual(report["evidence"]["matte_recovery"]["method"], "reserved_magenta_boundary_v1")
        asset_case = self.http(path, {**payload, "provider": "assets", "assets": {"archer": url(self.material)}}, 201)["case"]
        self.http("/api/objects/repair", {**args, "case_id": asset_case["id"], "after_sha256": asset_case["after_sha256"]}, 400)
        sheet_path = self.catalog.runs / "layouts" / plan["plan_id"] / case["layout_appearance_sheet"]["file"]
        sheet_path.write_bytes(self.material)
        self.http("/api/objects/repair", args, 409)

    def http(self, path, payload=None, status=200):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=8)
        try:
            body = None if payload is None else json.dumps(payload).encode()
            connection.request(
                "GET" if payload is None else "POST",
                path,
                body,
                {"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            data = response.read()
            self.assertEqual(response.status, status, data[:300])
            if response.getheader("Content-Type").startswith("application/json"):
                return json.loads(data)
            return data
        finally:
            connection.close()

    def render_diagnostic_fixture(self, *, wide, ground=None):
        box = [2, 4, 18 if wide else 10, 28]
        objects = [{**self.objects[0], "bbox_xyxy": box}, self.objects[1]]
        material = Image.new("RGBA", (12, 28))
        ImageDraw.Draw(material).rectangle((2, 2, 9, 25), fill="#bc705a")
        assets = {**self.assets, "archer": url(png(material))}
        plan = self.http("/api/layouts", {**self.request, "objects": objects}, 201)["plan"]
        case = self.http("/api/layouts/" + plan["plan_id"] + "/render", {
            "plan_sha256": plan["plan_sha256"], "provider": "assets", "assets": assets,
            **({"ground_contact": ground} if ground is not None else {}),
        }, 201)["case"]
        payload = {"case_id": case["id"], "object_id": "archer",
                   "label_revision": case.get("label_revision"), "after_sha256": case["after_sha256"]}
        return case, payload

    def test_refit_moves_ground_contact_with_the_feet(self):
        case, args = self.render_diagnostic_fixture(wide=True, ground={})
        result = self.http("/api/objects/repair", {**args, "policy": "envelope"}, 201)
        report = result["receipt"]
        self.assertEqual(report["action"], "refit_at_anchor")
        self.assertEqual(report["after"]["classification"], "pass")
        self.assertEqual(report["outside_object_and_ground_changed_pixels"], 0)
        self.assertNotEqual(result["case"]["shadow_sha256"], case["shadow_sha256"])
        self.assertEqual(result["case"]["shadow_sha256"], report["ground_contact"]["shadow_opacity_sha256"])

    def test_object_repair_http_respects_plan_and_other_person_and_is_idempotent(self):
        case, payload = self.render_diagnostic_fixture(wide=True)
        strict = self.http("/api/objects/diagnose", payload)["diagnostic"]
        self.assertEqual(strict["classification"], "visual_error")
        self.assertEqual(strict["visual_errors"], ["aspect_distortion"])
        deferred = self.http("/api/objects/repair", payload)
        self.assertEqual(deferred["receipt"]["action"], "defer")
        self.assertIsNone(deferred["case"])
        payload["policy"] = "envelope"
        result = self.http("/api/objects/repair", payload, 201)
        derived, receipt = result["case"], result["receipt"]
        self.assertEqual(derived["parent_case_id"], case["id"])
        self.assertEqual(derived["objects"][1], case["objects"][1])
        self.assertEqual(derived["objects"][0]["bbox_xyxy"], [6, 4, 14, 28])
        self.assertEqual(receipt["action"], "refit_at_anchor")
        self.assertEqual(receipt["steps_used"], 1)
        self.assertEqual(receipt["after"]["classification"], "pass")
        self.assertEqual(receipt["outside_object_changed_pixels"], 0)
        before = self.http(derived["before_url"])
        after = self.http(derived["after_url"])
        self.assertEqual(before, self.http(case["after_url"]))
        self.assertEqual(sha(after), receipt["after"]["evidence"]["image_sha256"])
        with Image.open(BytesIO(before)) as old, Image.open(BytesIO(after)) as new:
            delta = ImageChops.difference(old, new)
            self.assertIsNone(delta.crop(tuple(self.objects[1]["bbox_xyxy"])).getbbox(alpha_only=False))
            self.assertEqual(delta.getbbox(alpha_only=False), tuple(case["objects"][0]["bbox_xyxy"]))
        with patch("game_edit.object_diagnostics.repair_once", side_effect=AssertionError("duplicate repair")):
            replay = self.http("/api/objects/repair", payload, 201)
        self.assertEqual(replay, result)
        self.assertEqual(len(self.http("/api/cases")["cases"]), 2)
        self.assertEqual(derived["license"], case["license"])
        self.http("/api/annotations", {
            "case_id": derived["id"], "annotation_revision": None,
            "objects": [{**derived["objects"][0], "bbox_xyxy": [4, 4, 12, 28]}, derived["objects"][1]],
        }, 201)
        self.http("/api/objects/repair", payload, 409)

    def test_object_annotation_http_only_relabels_current_version(self):
        case, payload = self.render_diagnostic_fixture(wide=False)
        clean = self.http("/api/objects/repair", payload)
        self.assertIsNone(clean["case"])
        self.assertEqual(clean["receipt"]["action"], "no_change")
        wrong = [{**case["objects"][0], "bbox_xyxy": [3, 4, 11, 28]}, case["objects"][1]]
        revised = self.http("/api/annotations", {
            "case_id": case["id"], "annotation_revision": payload["label_revision"], "objects": wrong,
        }, 201)["case"]
        self.http("/api/objects/repair", payload, 409)
        payload["label_revision"] = revised["label_revision"]
        self.http("/api/objects/diagnose", {**payload, "after_sha256": "0" * 64}, 409)
        report = self.http("/api/objects/diagnose", payload)["diagnostic"]
        self.assertEqual(report["classification"], "annotation_error")
        self.assertEqual(report["annotation_errors"], ["visible_bbox_mismatch"])
        result = self.http("/api/objects/repair", payload, 201)
        derived, receipt = result["case"], result["receipt"]
        self.assertEqual(receipt["action"], "repair_annotation")
        self.assertEqual(receipt["changed_pixels"], 0)
        self.assertEqual(derived["parent_label_revision"], revised["label_revision"])
        self.assertEqual(derived["objects"][0]["bbox_xyxy"], case["objects"][0]["bbox_xyxy"])
        self.assertEqual(derived["objects"][1], revised["objects"][1])
        self.assertEqual(self.http(derived["after_url"]), self.http(case["after_url"]))
        self.assertEqual(receipt["after"]["classification"], "pass")
        self.assertEqual(self.http("/api/objects/diagnose", payload)["diagnostic"], report)

    def test_freeze_snapshot_render_from_assets_and_repeat_in_fresh_process(self):
        imported = self.http(
            "/api/pairs",
            {
                "title": "fixture",
                "instruction": "parent",
                "before": url(png(Image.new("RGB", self.scene.size, "white"))),
                "after": url(self.raw),
            },
            201,
        )["case"]
        payload = {
            "frame": "after",
            "case_id": imported["id"],
            "instruction": self.request["instruction"],
            "objects": self.objects,
        }
        with (
            patch("game_edit.gemini.interact") as planner,
            patch("game_edit.layout_cloud.generate_layout_sprites") as generator,
            patch("game_edit.layout_render.render_layout") as compositor,
        ):
            plan = self.http("/api/layouts", payload, 201)["plan"]
            planner.assert_not_called()
            generator.assert_not_called()
            compositor.assert_not_called()
        self.assertEqual(len(self.http("/api/cases")["cases"]), 1)
        path = "/api/layouts/" + plan["plan_id"]
        self.assertEqual(self.http(path), plan)
        self.assertEqual(
            self.http("/api/layouts?case_id=" + imported["id"])["plans"][0]["plan_id"],
            plan["plan_id"],
        )
        canonical = {k: v for k, v in plan.items() if k != "plan_sha256"}
        self.assertEqual(
            plan["plan_sha256"],
            sha(
                json.dumps(
                    canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                ).encode()
            ),
        )
        snapshot = self.http(path + "/source.png")
        self.assertEqual(sha(snapshot), plan["source_sha256"])
        self.assertNotEqual(self.http(path + "/preview.png"), snapshot)
        self.assertEqual(plan["source_case_id"], imported["id"])
        self.assertEqual(plan["source_frame"], "after")
        self.assertEqual(plan["objects"], self.objects)
        # Change the originating case after freeze. Rendering must read the
        # snapshot, even when the parent frame on disk has since been replaced.
        self.catalog.get(imported["id"]).asset("after").write_bytes(
            png(Image.new("RGBA", self.scene.size, "magenta"))
        )
        render = {
            "plan_sha256": plan["plan_sha256"],
            "provider": "assets",
            "assets": self.assets,
        }
        with patch("game_edit.layout_cloud.generate_layout_sprites") as generator:
            case = self.http(path + "/render", render, 201)["case"]
            generator.assert_not_called()
        self.assertEqual(self.http(case["before_url"]), snapshot)
        final = self.http(case["after_url"])
        self.assertEqual(sha(final), case["after_sha256"])
        self.assertEqual(plan, self.http(path))
        self.assertEqual(case["parent_case_id"], imported["id"])
        self.assertEqual(case["layout_plan_sha256"], plan["plan_sha256"])
        self.assertEqual(case["layout_plan_id"], plan["plan_id"])
        self.assertEqual(case["target_ids"], [o["id"] for o in self.objects])
        evidence = case["layout_verification"]
        self.assertEqual(
            (evidence["image_sha256"], evidence["source_sha256"]),
            (sha(final), sha(snapshot)),
        )
        self.assertEqual(
            (evidence["status"], evidence["outside_changed_pixels"]), ("pass", 0)
        )
        with (
            Image.open(BytesIO(final)) as result,
            Image.open(BytesIO(snapshot)) as source,
        ):
            check = result.convert("RGBA")
            for expected, annotation, measured in zip(
                self.objects, case["objects"], evidence["objects"], strict=True
            ):
                box = tuple(expected["bbox_xyxy"])
                for field in ("id", "category", "bbox_xyxy"):
                    self.assertEqual(annotation[field], expected[field])
                    self.assertEqual(measured[field], expected[field])
                self.assertEqual(
                    annotation["attributes"]["description"], expected["description"]
                )
                self.assertEqual(measured["sprite_sha256"], sha(self.material))
                delta = ImageChops.difference(source.crop(box), check.crop(box))
                self.assertEqual(
                    delta.getbbox(alpha_only=False),
                    (0, 0, box[2] - box[0], box[3] - box[1]),
                )
                check.paste(source.crop(box), box)
            self.assertIsNone(
                ImageChops.difference(self.scene, check).getbbox(alpha_only=False)
            )

        # A separate interpreter has no shared locks, globals, or server cache.
        script = """
import json, sys
from pathlib import Path
from unittest.mock import patch
from game_edit.catalog import Catalog
from game_edit.layout import execute
root = Path(sys.argv[1])
with patch("game_edit.layout_render.render_layout", side_effect=AssertionError("duplicate render")):
    case = execute(Catalog(root, root / "runs"), sys.argv[2], json.load(sys.stdin), api_key="", model="")
print(case["id"])
"""
        retry = subprocess.run(
            [sys.executable, "-c", script, str(self.root), plan["plan_id"]],
            input=json.dumps(render),
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertEqual(retry.stdout.strip(), case["id"])
        self.assertEqual(len(self.http("/api/cases")["cases"]), 2)

    def test_bad_geometry_stale_preconditions_and_tampering_refuse_publication(self):
        overlap = {**self.objects[1], "bbox_xyxy": [8, 12, 20, 25]}
        self.http(
            "/api/layouts", {**self.request, "objects": [self.objects[0], overlap]}, 400
        )
        self.http("/api/layouts", {**self.request, "source_sha256": "0" * 64}, 409)
        self.assertEqual(self.http("/api/layouts")["plans"], [])
        plan = self.http("/api/layouts", self.request, 201)["plan"]
        folder = self.catalog.runs / "layouts" / plan["plan_id"]
        path = "/api/layouts/" + plan["plan_id"] + "/render"
        render = {
            "provider": "assets",
            "plan_sha256": plan["plan_sha256"],
            "assets": self.assets,
        }
        for overrides, code in [
            ({"plan_sha256": ""}, 409),
            ({"assets": {"archer": self.assets["archer"]}}, 400),
            ({"provider": "unknown"}, 400),
            ({"provider": "openai"}, 400),
            ({"provider": "gemini", "model": "gpt-image-1"}, 400),
        ]:
            with self.subTest(overrides=overrides):
                self.http(path, {**render, **overrides}, code)
        self.http("/api/layouts/" + "0" * 32 + "/render", render, 404)
        (folder / "source.png").write_bytes(
            png(Image.new("RGB", self.scene.size, "pink"))
        )
        self.http(path, render, 409)
        altered = {**plan, "instruction": "tampered"}
        (folder / "plan.json").write_text(json.dumps(altered), encoding="utf-8")
        self.http("/api/layouts/" + plan["plan_id"], status=409)
        self.assertEqual(self.http("/api/cases")["cases"], [])

    def test_cloud_retry_discards_invisible_appearance_and_recovers_verified_materials(
        self,
    ):
        plan = self.http("/api/layouts", self.request, 201)["plan"]
        path = "/api/layouts/" + plan["plan_id"] + "/render"
        payload = {"plan_sha256": plan["plan_sha256"]}
        ok = {obj["id"]: self.material for obj in self.objects}
        invisible = Image.new("RGBA", (6, 6))
        ImageDraw.Draw(invisible).rectangle(
            (1, 1, 4, 4), fill=self.scene.getpixel((3, 8))
        )
        bad = {**ok, "archer": png(invisible)}
        with (
            patch.dict("os.environ", {"GEMINI_API_KEY": "mock"}),
            patch(
                "game_edit.layout_cloud.generate_layout_sprites", side_effect=[bad, ok]
            ) as generator,
        ):
            self.http(path, payload, 400)
            self.assertEqual(self.http("/api/cases")["cases"], [])
            with patch.object(
                Catalog, "save", side_effect=OSError("simulated publication failure")
            ):
                self.http(path, payload, 500)
            self.assertEqual(self.http("/api/cases")["cases"], [])
            result = self.http(path, payload, 201)["case"]
            self.assertEqual(generator.call_count, 2)
        self.assertEqual(result["editor_provider"], "gemini")
        self.assertEqual(result["layout_verification"]["status"], "pass")

    def test_model_proposal_reads_selected_source_and_saves_no_plan_or_case(self):
        model_objects = [
            {"description": "左侧", "bbox_xyxy": [51, 190, 170, 780]},
            {"description": "右侧", "bbox_xyxy": [710, 55, 900, 892]},
        ]
        reply = [{"type": "text", "text": json.dumps({"people": model_objects})}]
        with patch("game_edit.gemini.interact", return_value=reply) as planner:
            proposal = self.http("/api/layouts/propose", {**self.request, "count": 2})[
                "proposal"
            ]
        planner.assert_called_once()
        text, photo = planner.call_args.kwargs["parts"]
        self.assertIn(self.request["instruction"], text["text"])
        self.assertEqual(photo["mime_type"], "image/jpeg")
        with Image.open(BytesIO(base64.b64decode(photo["data"]))) as image:
            self.assertEqual((image.format, image.size), ("JPEG", self.scene.size))
        self.assertEqual(
            [o["bbox_xyxy"] for o in proposal["objects"]],
            [[2, 6, 9, 25], [34, 1, 44, 29]],
        )
        self.assertEqual(proposal["model"], vision_model("planner"))
        self.assertEqual(proposal["provider"], "gemini")
        self.assertNotIn("plan_sha256", proposal)
        self.assertEqual(self.http("/api/layouts")["plans"], [])
        self.assertEqual(self.http("/api/cases")["cases"], [])

    def test_legacy_or_invalid_proposal_never_publishes_a_layout(self):
        payload = {**self.request, "count": 1}
        with patch("game_edit.gemini.interact") as model:
            self.http("/api/layouts/propose", {**payload, "provider": "ollama"}, 400)
            self.http("/api/layouts/propose", {**payload, "model": "qwen3-vl"}, 400)
            model.assert_not_called()
            # Identical normalized bounds can round to different pixel coordinates.
            model.return_value = [{"type": "text", "text": json.dumps({
                "people": [{"bbox_xyxy": [51, 15, 51, 20], "description": "empty"}],
            })}]
            self.http("/api/layouts/propose", payload, 502)
            model.assert_called_once()
        self.assertEqual(self.http("/api/layouts")["plans"], [])
