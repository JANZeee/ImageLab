import base64
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image

from game_edit.catalog import Catalog, digest, timestamp_title
from game_edit.demo import DEMO_INTENT, demo_edit, demo_source
from game_edit.lab import LabServer
from game_edit.replay import review_saved
from game_edit.workflow import EditTools, run_edit


def png(color, size=(30, 20)):
    output = BytesIO()
    Image.new("RGB", size, color).save(output, format="PNG")
    return output.getvalue()


def data_url(data):
    return "data:image/png;base64," + base64.b64encode(data).decode()


class LabTests(unittest.TestCase):
    def setUp(self):
        cloud_env = {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": "", "OPENAI_API_KEY": ""}
        self.enterContext(patch.dict("os.environ", cloud_env))
        self.enterContext(patch("game_edit.gemini_credential._read_saved_key", return_value=""))
        self.hud = self.enterContext(patch("game_edit.hud_reader.read_hud", return_value={
            "screen_type": "unknown", "regions": [], "fields": [],
        }))
        self.semantic = self.enterContext(patch("game_edit.case_review.review_edit", return_value={
            "status": "pass", "source": "vlm_estimate", "reasons": ["checked"], "annotations": [],
        }))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.enterContext(patch.dict("os.environ", {"RAZERIMAGELAB_SETTINGS_DIR": str(root / "settings")}))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}', encoding="utf-8")
        self.catalog = Catalog(root, root / "runs")
        self.server = LabServer(0, self.catalog)
        self.addCleanup(self.server.server_close)
        self.worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.worker.start()
        self.addCleanup(self.worker.join, 3)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def request(self, path, payload=None, extra=None):
        request = Request(
            self.base + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Content-Type": "application/json", **(extra or {})},
        )
        try:
            with urlopen(request, timeout=10) as response:
                return json.load(response)
        except HTTPError as error:
            error.close()
            raise

    def imported(self):
        return self.request(
            "/api/pairs",
            {
                "title": "开发图",
                "instruction": "加一个血条",
                "before": data_url(png("black")),
                "after": data_url(png("black")),
            },
        )["case"]

    def test_single_screenshot_opens_as_a_source_and_becomes_an_edit(self):
        source = self.request("/api/screenshots", {
            "title": "Capture 1", "source_image": data_url(png("navy")),
        })["case"]
        self.assertEqual(source["source_kind"], "screenshot")
        self.assertFalse(source["has_object_reference"])
        self.assertEqual(source["before_sha256"], source["after_sha256"])
        pair = self.catalog.get(source["id"])
        self.assertEqual(pair.asset("before"), pair.asset("after"))
        self.assertTrue(self.request("/api/config")["screenshot_import_available"])
        self.assertIn(source["id"], [row["id"] for row in self.request("/api/cases")["cases"]])

        edited = self.request("/api/edits/hud", {
            "frame": "after", "case_id": source["id"], "x": 2, "y": 4, "width": 16, "hp": 75,
        })["case"]
        self.assertEqual(edited["parent_case_id"], source["id"])
        self.assertNotEqual(edited["after_sha256"], source["after_sha256"])
        with self.catalog.snapshot() as snap:
            rows = json.loads((snap / "pairs.json").read_text(encoding="utf-8"))["cases"]
        self.assertEqual([row["id"] for row in rows], [edited["id"]])

    def test_workspace_pack_isolates_edits_media_and_history(self):
        pack = self.catalog.dataset / "packs" / "rally"
        pack.mkdir(parents=True)
        (pack / "pairs.json").write_text(
            '{"version":1,"title":"Rally","cases":[]}', encoding="utf-8"
        )
        config = self.request("/api/config?pack=rally")
        self.assertEqual(config["pack"], "rally")
        health = self.request("/api/health")
        for name in ("workspace_id", "dataset_id"):
            self.assertRegex(config[name], r"^[0-9a-f]{64}$")
            self.assertEqual(config[name], health[name])
        self.assertIn({"id": "rally", "title": "Rally"}, config["packs"])
        new = self.request(
            "/api/edits/hud?pack=rally",
            {
                "frame": "upload",
                "source_image": data_url(png("navy")),
                "hp": 80,
                "x": 0,
                "y": 0,
                "width": 12,
            },
        )["case"]
        self.assertTrue(new["after_url"].endswith("?pack=rally"))
        with urlopen(self.base + new["after_url"]) as response:
            self.assertEqual(digest(response.read()), new["after_sha256"])
        self.assertEqual(self.request("/api/cases")["cases"], [])
        run = self.request(
            "/api/experiments?pack=rally", {"strategy": "components", "split": "dev"}
        )
        self.assertEqual(run["aggregate"]["case_count"], 1)
        self.assertFalse(self.request("/api/experiments")["runs"])
        inherited = self.request(
            "/api/pairs",
            {
                "title": "同一截图",
                "instruction": "新编辑",
                "before": data_url(png("navy")),
                "after": data_url(png("red")),
            },
        )["case"]
        self.assertEqual(inherited["scene_group"], new["scene_group"])
        with self.assertRaises(HTTPError):
            self.request("/api/experiments/" + run["id"])
        for invalid in ("missing", "..%2F..", "rally&pack=base"):
            with self.assertRaises(HTTPError) as error:
                self.request("/api/cases?pack=" + invalid)
            self.assertEqual(error.exception.code, 400)

    def test_published_frames_queue_annotations_for_their_own_pixels(self):
        upload = self.request("/api/screenshots", {"source_image":data_url(png("navy"))})["case"]
        with (patch.dict("os.environ", {"GEMINI_API_KEY":"offline-fixture"}),
              patch("game_edit.gemini.generate_image_with_details", return_value=(png("blue"),{}))):
            gen = self.request("/api/generations", {"prompt":"An original kart racing game scene",
                               "reference_policy":"none","use_game_memory":False,"plan_hud":False})["case"]
        with (patch.dict("os.environ", {"GEMINI_API_KEY":"offline-fixture"}),
              patch("game_edit.lab.review_edit",return_value={"status":"pass","source":"vlm_estimate","reasons":[],"annotations":[]}),
              patch("game_edit.lab.edit_image", return_value=png("red"))):
            edit = self.request("/api/edits/gemini", {"case_id":upload["id"], "frame":"after",
                                "instruction":"Add a teammate", "request_id":"edited-ocr-check"})["case"]
        hud_edit = self.request("/api/edits/hud", {"case_id":upload["id"], "frame":"after",
                                "x":2, "y":4, "width":16, "hp":75})["case"]
        imported_pair = self.imported()
        self.assertEqual(edit["parent_case_id"], upload["id"])
        self.assertNotEqual(edit["after_sha256"], upload["after_sha256"])
        for frame in (upload, gen, edit, hud_edit, imported_pair):
            with self.subTest(source=frame["source_kind"]):
                url = f"/api/frame-annotations?case_id={frame['id']}&after_sha256={frame['after_sha256']}"
                report = self.request(url)["report"]
                self.assertEqual((report["status"], report["case_id"], report["image_sha256"]),
                                 ("processing", frame["id"], frame["after_sha256"]))
                dense = self.request(f"/api/perception/{frame['id']}/{frame['after_sha256']}")
                self.assertEqual((dense["status"], dense["case_id"], dense["after_sha256"]),
                                 ("processing", frame["id"], frame["after_sha256"]))
        with self.assertRaises(HTTPError) as stale:
            self.request(f"/api/frame-annotations?case_id={edit['id']}&after_sha256={upload['after_sha256']}")
        self.assertEqual(stale.exception.code, 409)

    def test_queue_failure_in_one_annotation_service_preserves_image_and_other_job(self):
        for service in ("frame_annotations", "perception"):
            with self.subTest(service=service), patch(f"game_edit.{service}.enqueue", side_effect=OSError):
                case = self.request("/api/screenshots", {"source_image":data_url(png("navy"))})["case"]
                self.assertIn(service + "_error", case)
                cid, sha = case["id"], case["after_sha256"]
                self.assertEqual(digest(self.catalog.get(cid).asset("after").read_bytes()), sha)
                if service == "perception":
                    other = self.request(f"/api/frame-annotations?case_id={cid}&after_sha256={sha}")["report"]
                else:
                    other = self.request(f"/api/perception/{cid}/{sha}")
                self.assertEqual(other["status"], "processing")

    def test_cs2_auto_feedback_runs_after_saved_generation_and_preserves_rgb_on_failure(self):
        task = self.request("/api/tasks", {"request_id":"queue-feedback-test"})["task"]
        payload = {"task_id":task["id"], "prompt":"CS2 matchmaking queue, waiting for players.",
                   "reference_policy":"auto", "request_id":"cs2-one-draw", "cs2_feedback":True}
        with (patch.dict("os.environ", {"GEMINI_API_KEY":"offline-fixture"}),
              patch("game_edit.gemini.generate_image_with_details", return_value=(png("blue"),{})) as draw,
              patch("game_edit.cs2_page_audit.run", return_value={"status":"needs_review"}),
              patch("game_edit.cs2_feedback.execute", side_effect=OSError("fixture")) as repair):
            with self.assertRaises(HTTPError) as err:
                self.request("/api/generations",{**payload,"reference_policy":"none"})
            self.assertEqual(err.exception.code,400)
            draw.assert_not_called()
            saved=self.request("/api/generations",payload)
            self.assertIn("cs2_feedback_error",saved["case"])
            self.assertEqual(saved["case"]["id"],saved["task"]["root_case_id"])
            self.assertEqual(repair.call_args.args[1:],(saved["case"]["id"],saved["case"]["after_sha256"]))
            self.assertEqual(draw.call_count,1)

    def test_optional_gameplay_review_validates_before_drawing_and_preserves_task_on_failure(self):
        task = self.request("/api/tasks", {"request_id": "fidelity-integration"})["task"]
        payload = {"task_id": task["id"], "prompt": "A gameplay view of an original canyon race",
                   "request_id": "one-draw"}
        with (patch.dict("os.environ", {"GEMINI_API_KEY": "offline-fixture"}),
              patch("game_edit.gemini.generate_image", return_value=png("blue")) as draw,
              patch("game_edit.gameplay_fidelity.run", side_effect=OSError("local fixture")) as audit):
            for options in (None, {"game": "unknown"}, {"game": "asphalt", "repair": "true"}):
                with self.subTest(options=options), self.assertRaises(HTTPError) as invalid:
                    self.request("/api/generations", {**payload, "fidelity": options})
                self.assertEqual(invalid.exception.code, 400)
            draw.assert_not_called()
            audit.assert_not_called()
            saved = self.request("/api/generations", {**payload, "fidelity": {"game": "asphalt", "repair": True}})
            self.assertEqual(saved["report"]["status"], "error")
            self.assertEqual(saved["case"]["id"], saved["task"]["root_case_id"])
            self.assertEqual(audit.call_args.args[1], {"case_id": saved["case"]["id"],
                             "after_sha256": saved["case"]["after_sha256"], "game": "asphalt", "repair": True})
            replay = self.request("/api/generations", payload)
            self.assertEqual(replay["case"]["id"], saved["case"]["id"])
            self.assertNotIn("report", replay)
            self.assertEqual(draw.call_count, 1)
            self.assertEqual(audit.call_count, 1)

    def test_accepted_gameplay_version_is_selected_inside_the_original_task(self):
        task = self.request("/api/tasks", {"request_id": "fidelity-task"})["task"]
        payload = {"task_id": task["id"], "prompt": "An original desert rally at noon",
                   "request_id": "one-draw", "fidelity": {"game": "asphalt", "repair": True}}

        def accept(catalog, request):
            parent = catalog.get(request["case_id"])
            child = catalog.save(parent.asset("after").read_bytes(), png("red"), {
                "title": "Corrected frame", "parent_case_id": request["case_id"],
                "parent_frame": "after", "parent_image_sha256": request["after_sha256"],
                "group": "game", "split": "dev", "source_kind": "model_edit",
                "objects": [], "has_object_reference": False})
            return {"case": child, "report": {"status": "improved", "selected_case_id": child["id"]}}

        with (patch.dict("os.environ", {"GEMINI_API_KEY": "offline-fixture"}),
              patch("game_edit.gemini.generate_image", return_value=png("blue")) as draw,
              patch("game_edit.gameplay_fidelity.run", side_effect=accept)):
            result = self.request("/api/generations", payload)
        self.assertEqual(result["report"]["selected_case_id"], result["case"]["id"])
        self.assertEqual(result["task"]["case_ids"], [result["task"]["root_case_id"], result["case"]["id"]])
        self.assertEqual(self.request("/api/tasks/" + task["id"])["task"]["latest_case_id"], result["case"]["id"])
        report = result["case"]["hud_readings"]
        self.assertEqual(report["case_id"], result["case"]["id"])
        self.assertEqual(report["image_sha256"], result["case"]["after_sha256"])
        self.assertEqual(report["screen_type"], "unknown")
        self.assertEqual(self.hud.call_args.args, (self.catalog.get(result["case"]["id"]).asset("after").read_bytes(),))
        self.hud.assert_called_once()
        draw.assert_called_once()

    def test_edit_reopens_with_new_screen_fields_bound_to_the_output(self):
        source = self.request("/api/screenshots", {"source_image": data_url(png("navy"))})["case"]
        self.hud.return_value = {
            "screen_type": "inventory",
            "regions": [{"id": "backpack", "label": "Backpack", "bbox_xyxy": [0, 0, 30, 20]}],
            "fields": [{"key": "occupied_slots", "label": "Occupied slots", "owner": "Backpack",
                        "status": "observed", "field_type": "number", "evidence_type": "text",
                        "region_id": "backpack", "raw_text": "3", "value": 3, "bbox_xyxy": [2, 4, 6, 9]}],
        }
        with patch.dict("os.environ", {"GEMINI_API_KEY": "fixture"}):
            edited = self.request("/api/edits/hud", {
                "frame": "after", "case_id": source["id"], "x": 2, "y": 4, "width": 16, "hp": 75,
            })["case"]
            report = self.request("/api/annotations/hud/" + edited["id"])
        self.assertEqual(report, edited["hud_readings"])
        self.assertEqual(report["image_sha256"], edited["after_sha256"])
        self.assertNotEqual(report["image_sha256"], source["after_sha256"])
        self.assertEqual(report["fields"], self.hud.return_value["fields"])
        self.assertEqual(report["regions"], self.hud.return_value["regions"])
        self.hud.assert_called_once()

    def test_gameplay_routes_respect_the_current_pack_and_serve_only_known_assets(self):
        directory = self.catalog.dataset / "packs" / "fidelity"
        directory.mkdir(parents=True)
        (directory / "pairs.json").write_text('{"version":1,"cases":[]}', encoding="utf-8")
        case = self.request("/api/screenshots?pack=fidelity", {"title": "Race", "source_image": data_url(png("blue"))})["case"]
        data = {"case_id": case["id"], "after_sha256": case["after_sha256"], "game": "asphalt", "repair": False}
        self.assertTrue("gameplay_fidelity_available" in self.request("/api/config?pack=fidelity"))
        report = {"id": "a" * 32, "status": "reviewed", "selected_case_id": case["id"]}
        with (patch("game_edit.gameplay_fidelity.run", return_value={"case": case, "report": report}) as run,
              patch("game_edit.gameplay_fidelity.latest", return_value=report) as latest,
              patch("game_edit.gameplay_fidelity.artifact", return_value=png("red")) as artifact):
            saved = self.request("/api/gameplay-fidelity?pack=fidelity", data)
            self.assertEqual(saved["report"], report)
            self.assertEqual(run.call_args.args[0].dataset, directory)
            self.assertEqual(self.request("/api/gameplay-fidelity/" + case["id"] + "?pack=fidelity")["report"], report)
            self.assertEqual(latest.call_args.args[0].dataset, directory)
            asset = self.base + "/api/gameplay-fidelity/artifacts/" + report["id"]
            with urlopen(asset + "/ref-1.png?pack=fidelity", timeout=5) as res:
                self.assertEqual(res.headers.get_content_type(), "image/png")
                self.assertEqual(res.read(), png("red"))
            self.assertEqual(artifact.call_args.args[1:], (report["id"], "ref-1.png"))
            with self.assertRaises(HTTPError) as bad:
                self.request("/api/gameplay-fidelity/artifacts/" + report["id"] + "/report.json")
            self.assertEqual(bad.exception.code, 404)

    def test_settings_switch_routes_the_next_draw_and_preserves_prior_task_receipts(self):
        first, second = "gemini-3.1-flash-image", "gemini-3-pro-image"
        light, pro = "gemini-3.1-flash-lite", "gemini-2.5-pro"
        directory = {"models": [{"name": "models/" + name, "supportedGenerationMethods": ["generateContent"]}
                                for name in (first, second, light, pro)]}
        profile = {"RAZERIMAGELAB_SETTINGS_DIR": str(self.catalog.runs / "test-settings"),
                   "GEMINI_API_KEY": "test-only", "GEMINI_GENERATION_MODEL": first, "GEMINI_REVIEW_MODEL": light}
        local = {"Origin": self.base}
        with (patch.dict("os.environ", profile),
              patch("game_edit.agent_settings._request_page", return_value=directory),
              patch("game_edit.agent_settings._probe"),
              patch("game_edit.gemini.generate_image", return_value=png("cyan")) as draw):
            initial = self.request("/api/settings")
            verified = self.request("/api/settings/smoke", {"revision": initial["revision"]}, local)
            request = {"prompt": "A game level", "request_id": "first-draw"}
            original = self.request("/api/generations", request)["case"]
            switched = {**verified["roles"], "generation": second, "review": pro}
            self.request("/api/settings/models", {"revision": verified["revision"], "roles": switched}, local)
            repeated = self.request("/api/generations", request)["case"]
            fresh = self.request("/api/generations", {**request, "request_id": "next-draw"})["case"]
            self.assertEqual([(c["generation"]["model"], c["semantic_review"]["model"])
                              for c in (original, repeated, fresh)], [(first, light), (first, light), (second, pro)])
            self.assertEqual([call.kwargs["model"] for call in draw.call_args_list], [first, second])
            self.assertEqual(self.request("/api/config")["agents"]["generation"], second)

    def test_generated_frame_keeps_provenance_and_can_be_annotated_and_edited(self):
        pack = self.catalog.dataset / "packs" / "scenes"
        pack.mkdir(parents=True)
        (pack / "pairs.json").write_text('{"version":1,"cases":[]}', encoding="utf-8")
        route = "/api/generations?pack=scenes"
        prompt = "  海岸边的仓库\n下午的潮汐  "
        settings = {"GEMINI_API_KEY": "cloud-test-only", "GEMINI_IMAGE_MODEL": "gemini-image-fallback",
                    "GEMINI_GENERATION_MODEL": "gemini-fixture-image", "GEMINI_REVIEW_MODEL": "gemini-first-review"}
        with patch.dict("os.environ", settings), patch("game_edit.gemini.generate_image") as model:
            config = self.request("/api/config")["scene_generation"]
            self.assertNotIn("cloud-test-only", json.dumps(config))
            self.assertEqual(config["providers"]["gemini"], {"available": True, "model": "gemini-fixture-image"})
            preset = config["presets"][0]
            req = {"prompt": prompt, "provider": "gemini", "title": "My harbour",
                   "preset_id": preset["id"], "request_id": "first-generation"}
            model.return_value = png("cyan")
            with patch("game_edit.local_scene.available", side_effect=AssertionError("checked unrelated local weights")):
                row = self.request(route, req)["case"]
            self.assertTrue(row["generation"]["model_prompt"].endswith(prompt))
            model.assert_called_once_with(row["generation"]["model_prompt"], api_key="cloud-test-only", model="gemini-fixture-image")
            self.assertEqual((row["source_kind"], row["title"]), ("generated_scene", "My harbour"))
            self.assertEqual(row["objects"], [])
            self.assertFalse(row["has_object_reference"])
            self.assertEqual(row["generation"]["prompt"], prompt)
            self.assertEqual(row["generation"]["provider"], "gemini")
            self.assertEqual(row["generation"]["model"], "gemini-fixture-image")
            self.assertEqual(row["generation"]["preset_id"], preset["id"])
            self.assertEqual(row["semantic_review"]["role"], "review")
            self.assertEqual(row["semantic_review"]["model"], "gemini-first-review")
            self.assertEqual((row["width"], row["height"]), (30, 20))
            self.assertEqual(row["before_sha256"], row["after_sha256"])
            cat = self.catalog.select_pack("scenes")
            pair = cat.get(row["id"])
            self.assertEqual(pair.asset("before"), pair.asset("after"))
            self.assertEqual(len(list(pair.root.glob("*.png"))), 1)
            for role in ("before", "after"):
                self.assertTrue(row[role + "_url"].endswith("?pack=scenes"))
                with urlopen(self.base + row[role + "_url"]) as response:
                    self.assertEqual(digest(response.read()), row["after_sha256"])
            annotated = self.request("/api/annotations?pack=scenes", {
                "case_id": row["id"], "objects": [{"category": "building", "bbox_xyxy": [2, 1, 5, 4]}],
            })["case"]
            self.assertEqual(annotated["generation"], row["generation"])
            with self.assertRaises(HTTPError) as excluded:
                self.request("/api/blind/batches?pack=scenes", {"case_ids": [row["id"]], "reviewers": ["A", "B"]})
            self.assertEqual(excluded.exception.code, 400)
            with (
                patch.dict("os.environ", {"GEMINI_GENERATION_MODEL": "gemini-changed-image",
                                          "GEMINI_REVIEW_MODEL": "gemini-changed-review"}),
                patch("game_edit.scene_generation.gemini_key", side_effect=AssertionError("checked provider on replay")),
                patch("game_edit.scene_generation.PRESETS", cat.runs / "removed-presets.json"),
            ):
                replay = self.request(route, req)["case"]
                self.assertEqual(replay["objects"], annotated["objects"])
                self.assertEqual(replay["generation"], row["generation"])
                self.assertEqual(replay["semantic_review"], row["semantic_review"])
                self.semantic.assert_called_once()
            with self.assertRaises(HTTPError) as conflict:
                self.request(route, {**req, "title": "Another name"})
            self.assertEqual(conflict.exception.code, 409)
            self.assertEqual(model.call_count, 1)
            self.assertFalse(self.request("/api/cases")["cases"])
            edit = self.request("/api/edits/hud?pack=scenes", {
                "case_id": row["id"], "frame": "after", "x": 3, "y": 11, "width": 15, "hp": 80,
            })["case"]
            self.assertEqual(edit["parent_case_id"], row["id"])
            with cat.snapshot() as snapshot:
                records = json.loads((snapshot / "pairs.json").read_bytes())["cases"]
                self.assertEqual([r["id"] for r in records], [edit["id"]])

    def test_reference_scene_can_be_edited_removed_and_reopened_in_the_same_pack(self):
        folder = self.catalog.dataset / "packs" / "studio"
        folder.mkdir(parents=True)
        (folder / "pairs.json").write_text('{"version":1,"cases":[]}', encoding="utf-8")
        pack = "?pack=studio"
        scene_pixels = png("blue")
        reference = self.request("/api/screenshots" + pack, {
            "title": "Camera reference", "source_image": data_url(png("navy")),
        })["case"]
        request = {"prompt": "A blue practice arena", "request_id": "reference-arena",
                   "reference": {"frame": "after", "case_id": reference["id"], "source_sha256": reference["after_sha256"]}}
        with (patch("game_edit.scene_generation.gemini_key", return_value="fixture"),
              patch("game_edit.gemini.generate_from_reference_with_details", return_value=(scene_pixels, {})) as draw):
            root = self.request("/api/generations" + pack, request)["case"]
            self.assertNotIn("parent_case_id", root)
            self.assertFalse(root["has_object_reference"])
            self.assertTrue(root["reference_url"].endswith(pack))
            with urlopen(self.base + root["reference_url"]) as response:
                self.assertEqual(digest(response.read()), root["generation"]["reference"]["sha256"])
            self.assertEqual(self.request("/api/generations" + pack, request)["case"]["id"], root["id"])
            draw.assert_called_once()
        frame = {"case_id": root["id"], "frame": "after", "after_sha256": root["after_sha256"]}
        subject = Image.new("L", (30, 20))
        subject.paste(255, (5, 4, 9, 12))
        with patch("game_edit.point_removal.segment_person", return_value=(subject, Image.new("L", subject.size), {})):
            proposal = self.request("/api/edits/remove/propose" + pack, {**frame, "point_xy": [6, 6]})["proposal"]
        with (patch("game_edit.lab.api_key", return_value="fixture"),
              patch("game_edit.gemini.edit_with_mask_reference", return_value=(png("gray", (1024, 1024)), {})) as fill):
            painted = self.request("/api/edits/remove" + pack, {
                **frame, "mask_image": proposal["subject_mask"], "padding_px": 2, "feather_px": 0,
                "point_selection": {k: proposal[k] for k in ("proposal_id", "source_sha256", "point_xy")} | {"include_shadow": False},
            })["case"]
            fill.assert_called_once()
        self.assertEqual(painted["semantic_recheck"]["role"], "recheck")
        self.assertEqual(painted["pixel_checks"]["outside_changed_pixels"], 0)
        self.assertEqual(painted["generation_origin"]["image_sha256"], root["after_sha256"])
        self.assertFalse(painted["has_object_reference"])
        self.assertNotEqual(painted["selection_sha256"], painted["mask_sha256"])
        for role in ("selection", "mask"):
            self.assertTrue(painted[role + "_url"].endswith(pack))
            with urlopen(self.base + painted[role + "_url"]) as response:
                self.assertEqual(digest(response.read()), painted[role + "_sha256"])
        self.request("/api/annotations" + pack, {"case_id": root["id"], "objects": []})
        hud = self.request("/api/edits/hud" + pack, {"frame": "after", "case_id": root["id"],
                               "x": 3, "y": 3, "width": 16, "hp": 75})["case"]
        self.assertEqual(hud["generation_origin"]["case_id"], root["id"])
        target = hud["restore_target_id"]
        self.semantic.reset_mock()
        with patch("game_edit.lab.api_key", side_effect=AssertionError("unexpected credential lookup")):
            removed = self.request("/api/edits/remove" + pack, {
                "provider": "restore_source", "frame": "after", "case_id": hud["id"], "target_id": target,
                "after_sha256": hud["after_sha256"], "annotation_revision": hud.get("label_revision"),
            })["case"]
        self.semantic.assert_not_called()
        self.assertEqual(removed["generation_origin"], hud["generation_origin"])
        self.assertEqual(removed["generation_origin"]["prompt"], request["prompt"])
        self.assertEqual(removed["generation_origin"]["reference"], root["generation"]["reference"])
        self.assertEqual(removed["parent_case_id"], hud["id"])
        self.assertTrue(removed["pixel_checks"]["source_restored_exactly"])
        self.assertEqual(removed["removal"]["inference_calls"], 0)
        self.assertEqual(removed["removal"]["removed_object_ids"], [target])
        self.assertTrue(removed["has_object_reference"])
        self.assertEqual(removed["objects"], [])
        for frame in (painted, hud, removed):
            report = self.request(f"/api/frame-annotations{pack}&case_id={frame['id']}&after_sha256={frame['after_sha256']}")["report"]
            self.assertEqual((report["status"], report["case_id"]), ("processing", frame["id"]))
        listed = {row["id"]: row for row in self.request("/api/cases" + pack)["cases"]}
        self.assertEqual(listed[removed["id"]]["generation_origin"], removed["generation_origin"])
        self.assertEqual(listed[hud["id"]]["objects"][0]["id"], target)
        self.assertFalse(self.request("/api/cases")["cases"])

    def test_pubg_validation_can_run_on_a_saved_generation_without_redrawing(self):
        request = {"prompt": "PUBG PC 第三人称室内", "request_id": "pubg-separate-judge"}
        report = {"status": "completed", "intent": {"status": "pass"}, "fidelity": {"status": "fail"}}
        with (patch.dict("os.environ", {"GEMINI_API_KEY": "test"}), patch("game_edit.gemini.generate_image", return_value=png("green")) as draw,
              patch("game_edit.pubg_validation.run", return_value=report) as judge):
            with self.assertRaises(HTTPError) as invalid:
                self.request("/api/generations", {**request, "pubg_validation": "true"})
            self.assertEqual(invalid.exception.code, 400)
            draw.assert_not_called()
            original = self.request("/api/generations", request)
            judge.assert_not_called()
            case = original["case"]
            replayed = self.request("/api/generations", {**request, "pubg_validation": True})
            self.assertEqual(replayed["case"]["id"], case["id"])
            self.assertEqual(replayed["pubg_validation_report"], report)
            payload = {"case_id": case["id"], "after_sha256": case["after_sha256"]}
            self.assertEqual(judge.call_args.args[1], payload)
            judge.side_effect = RuntimeError("mocked outage")
            interrupted = self.request("/api/generations", {**request, "pubg_validation": True})
            self.assertIn("pubg_validation_error", interrupted)
            self.assertEqual(interrupted["case"]["id"], case["id"])
            judge.side_effect = None
            self.assertEqual(self.request("/api/pubg-validation", payload), {"report": report})
            draw.assert_called_once()
            with patch("game_edit.pubg_validation.latest", return_value=report):
                self.assertEqual(self.request("/api/pubg-validation/" + case["id"]), {"report": report})

    def test_scene_generation_validates_before_model_and_keeps_failed_retries_offline(self):
        from game_edit.gemini import GeminiError

        req = {"provider": "gemini", "prompt": "a small village", "request_id": "village"}
        with patch.dict("os.environ", {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""}), patch("game_edit.gemini.generate_image") as model:
            with self.assertRaises(HTTPError) as missing:
                self.request("/api/generations", req)
            self.assertEqual(missing.exception.code, 400)
            with patch.dict("os.environ", {"GOOGLE_API_KEY": "test", "GEMINI_IMAGE_MODEL": "gemini-fixture"}):
                for override in ({"provider": []}, {"title": []}, {"title": "t" * 161}, {"prompt": ""},
                                 {"prompt": "x" * 8001}, {"preset_id": "unknown"}, {"seed": 1},
                                 {"request_id": "../bad"}, {"source_image": "data:"}, {"api_key": "user key"}):
                    with self.subTest(override=list(override)), self.assertRaises(HTTPError) as invalid:
                        self.request("/api/generations", {**req, **override})
                    self.assertEqual(invalid.exception.code, 400)
                model.assert_not_called()
                model.side_effect = GeminiError("Gemini 请求失败（HTTP 429）。")
                for _ in range(2):
                    with self.assertRaises(HTTPError) as error:
                        self.request("/api/generations", req)
                    self.assertEqual(error.exception.code, 502)
                model.assert_called_once()
                self.assertTrue(model.call_args.args[0].endswith(req["prompt"]))
                self.assertEqual(model.call_args.kwargs, {"api_key": "test", "model": "gemini-fixture"})
                self.assertFalse(self.request("/api/cases")["cases"])
                model.side_effect = None
                model.return_value = png("black")
                fresh = {**req, "request_id": "fresh"}
                case = self.request("/api/generations", {**fresh, "title": " "})["case"]
                self.assertEqual(case["title"], timestamp_title(case["created_at"]))
                self.assertEqual(case["generation"]["prompt"], req["prompt"])
                self.assertEqual(self.request("/api/generations", fresh)["case"]["id"], case["id"])

    def test_inflight_requests_only_call_gemini_once(self):
        started, finish = threading.Event(), threading.Event()

        def generate(prompt, *, api_key, model):
            started.set()
            self.assertTrue(finish.wait(5))
            return png("gray")

        req = {"prompt": "a bay", "request_id": "one-generation"}
        with (patch.dict("os.environ", {"GEMINI_API_KEY": "fixture"}),
              patch("game_edit.gemini.generate_image", side_effect=generate) as model,
              ThreadPoolExecutor(1) as worker):
            first = worker.submit(self.request, "/api/generations", req)
            try:
                self.assertTrue(started.wait(5))
                with self.assertRaises(HTTPError) as busy:
                    self.request("/api/generations", req)
                self.assertEqual(busy.exception.code, 409)
            finally:
                finish.set()
            row = first.result()["case"]
            self.assertEqual(row["generation"]["provider"], "gemini")
            self.assertEqual(self.request("/api/generations", req)["case"]["id"], row["id"])
            self.assertEqual(model.call_count, 1)
            self.assertEqual(self.semantic.call_count, 1)
            self.assertIsNone(self.semantic.call_args.args[0])

    def test_retired_generation_and_removal_providers_are_rejected(self):
        for provider in ("openai", "local"):
            for route in ("/api/edits/remove", "/api/generations"):
                with self.subTest(provider=provider, route=route), self.assertRaises(HTTPError) as err:
                    self.request(route, {"provider":provider, "prompt":"example"})
                self.assertEqual(err.exception.code, 400)

    def test_gemini_removal_posts_source_and_reference_mask_in_one_generate_content_request(self):
        buffer = BytesIO()
        Image.new("RGB", (1024, 1024), "white").save(buffer, format="JPEG")
        raw = buffer.getvalue()
        reply = {"modelVersion": "gemini-test-model-002", "candidates": [{
            "finishReason": "STOP", "content": {"parts": [
                {"inlineData": {"data": base64.b64encode(raw).decode(), "mimeType": "image/jpeg"}}
            ]}
        }]}
        with (
            patch("game_edit.lab.api_key", return_value="fixture"),
            patch.dict("os.environ", {"GEMINI_EDIT_MODEL": "gemini-test-edit", "GEMINI_REMOVAL_MODEL": "gemini-test-model",
                                      "GEMINI_RECHECK_MODEL": "gemini-test-recheck"}),
            patch("game_edit.gemini._post", return_value=reply) as post,
        ):
            cfg = self.request("/api/config")
            self.assertTrue(cfg["gemini_removal_available"])
            self.assertNotIn("openai_removal_available", cfg)
            self.assertEqual(cfg["gemini_image_model"], "gemini-test-edit")
            self.assertEqual(cfg["agents"]["removal"], "gemini-test-model")
            case = self.request("/api/edits/remove", {
                "provider": "gemini", "frame": "upload", "source_image": data_url(png("black")),
                "bbox_xyxy": [1, 2, 6, 7],
            })["case"]
        post.assert_called_once()
        url, body, key = post.call_args.args
        self.assertEqual(url, "https://generativelanguage.googleapis.com/v1beta/models/gemini-test-model:generateContent")
        self.assertEqual(key, "fixture")
        self.assertEqual(body["generationConfig"], {
            "responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "1:1", "imageSize": "1K"},
        })
        self.assertEqual(len(body["contents"]), 1)
        self.assertEqual(body["contents"][0]["role"], "user")
        source, mask, instruction = body["contents"][0]["parts"]
        self.assertEqual(source["inlineData"]["mimeType"], "image/png")
        self.assertEqual(mask["inlineData"]["mimeType"], "image/png")
        self.assertEqual(digest(base64.b64decode(source["inlineData"]["data"])), case["removal"]["request_image_sha256"])
        self.assertEqual(digest(base64.b64decode(mask["inlineData"]["data"])), case["removal"]["request_mask_sha256"])
        self.assertEqual(instruction, {"text": case["removal"]["prompt"]})
        self.assertEqual(case["removal"]["request_endpoint"], url)
        self.assertEqual(case["removal"]["response_model_version"], "gemini-test-model-002")
        self.assertEqual(case["semantic_recheck"]["model"], "gemini-test-recheck")
        self.assertEqual(case["removal"]["raw_response_sha256"], digest(raw))
        self.assertEqual(case["removal"]["raw_response_format"], "JPEG")
        self.assertEqual(case["pixel_checks"]["outside_changed_pixels"], 0)

    def test_import_draw_annotate_and_compare_via_http(self):
        parent = self.imported()
        self.assertFalse(parent["has_object_reference"])
        case = self.request(
            "/api/edits/hud",
            {
                "case_id": parent["id"],
                "hp": 50,
                "x": 3,
                "y": 4,
                "width": 12,
                "frame": "after",
            },
        )["case"]
        self.assertEqual(case["objects"][0]["bbox_xyxy"], [3, 4, 15, 10])
        with urlopen(self.base + case["after_url"]) as response:
            data = response.read()
        self.assertEqual(digest(data), case["after_sha256"])
        with Image.open(BytesIO(data)) as image:
            self.assertEqual(image.getpixel((4, 3))[:3], (0, 0, 0))
            self.assertEqual(image.getpixel((5, 6))[:3], (163, 255, 73))
            self.assertNotEqual(image.getpixel((9, 6)), image.getpixel((5, 6)))
        for strategy in ("diff-envelope", "components"):
            result = self.request(
                "/api/experiments", {"strategy": strategy, "split": "dev"}
            )
            self.assertEqual(result["aggregate"]["case_count"], 2)
            self.assertEqual(result["aggregate"]["scored_cases"], 1)
            self.assertEqual(result["model_calls"], 0)
        self.assertEqual(result["comparison"]["baseline_strategy"], "diff-envelope")
        updated = self.request(
            "/api/annotations", {"case_id": parent["id"], "objects": []}
        )["case"]
        self.assertEqual(updated["annotation_source"], "human_local")
        new = self.request(
            "/api/experiments", {"strategy": "components", "split": "dev"}
        )
        self.assertIsNone(new["comparison"])
        self.assertEqual(new["aggregate"]["scored_cases"], 2)
        self.assertEqual(len(self.request("/api/experiments")["runs"]), 3)
        self.assertEqual(self.request("/api/experiments/" + result["id"]), result)

    def test_boundaries_and_no_implicit_model_calls(self):
        with self.assertRaises(HTTPError) as error:
            self.request("/api/pairs", {}, {"Origin": "https://other.example"})
        self.assertEqual(error.exception.code, 403)
        for route, payload in [
            (
                "/api/pairs",
                {
                    "title": "x",
                    "instruction": "y",
                    "before": data_url(b"invalid"),
                    "after": "",
                },
            ),
            ("/api/edits/gemini", {}),
        ]:
            with patch.dict("os.environ", {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""}):
                with self.subTest(route=route), self.assertRaises(HTTPError) as error:
                    self.request(route, payload)
                self.assertEqual(error.exception.code, 400)
        parent = self.imported()
        with self.assertRaises(HTTPError):
            self.request(
                "/api/annotations",
                {
                    "case_id": parent["id"],
                    "objects": [
                        {"category": "hud", "bbox_xyxy": [0, 0, 100, 200]},
                    ],
                },
            )
        self.assertFalse(self.catalog.get(parent["id"]).data["has_object_reference"])

    def test_single_upload_produces_offline_hud_pair(self):
        sample = {
            "frame": "upload",
            "source_image": data_url(png("navy")),
            "hp": 65,
            "x": 3,
            "y": 4,
            "width": 16,
        }
        with patch.dict("os.environ", {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""}):
            case = self.request("/api/edits/hud", sample)["case"]
        self.assertEqual(case["target_ids"], ["hud-1"])
        self.assertEqual(case["objects"][0]["bbox_xyxy"], [3, 4, 19, 10])
        self.assertEqual(case["objects"][0]["attributes"]["hp"], 65)
        self.assertEqual(case["scene_group"], case["id"])
        self.assertEqual(case["split"], "dev")
        stored = self.catalog.get(case["id"])
        with (
            Image.open(stored.asset("before")) as before,
            Image.open(stored.asset("after")) as after,
        ):
            self.assertEqual(after.getpixel((2, 4))[:3], before.getpixel((2, 4)))
            self.assertEqual(after.getpixel((5, 6))[:3], (163, 255, 73))

    def test_linked_hud_survives_manual_review_and_stale_requests(self):
        parent = self.imported()
        actor = self.request(
            "/api/annotations",
            {
                "case_id": parent["id"],
                "annotation_revision": None,
                "objects": [{"category": "robot", "bbox_xyxy": [2, 10, 14, 19]}],
            },
        )["case"]["objects"][0]
        edit = {
            "case_id": parent["id"],
            "hp": 65,
            "x": 1,
            "y": 1,
            "width": 12,
            "frame": "after",
            "owner_id": actor["id"],
        }
        with self.assertRaises(HTTPError):
            self.request("/api/edits/hud", {**edit, "frame": "before"})
        case = self.request("/api/edits/hud", edit)["case"]
        hud = case["objects"][0]
        self.assertEqual(hud["owner_id"], actor["id"])
        self.assertEqual(case["target_ids"], [hud["id"]])
        objects = [
            {
                "id": obj["id"],
                "category": obj["category"],
                "bbox_xyxy": obj["bbox_xyxy"],
            }
            for obj in case["objects"]
        ]
        objects[0]["bbox_xyxy"] = [0, 1, 13, 7]
        submitted = {
            "case_id": case["id"],
            "annotation_revision": None,
            "objects": objects,
        }
        saved = self.request("/api/annotations", submitted)["case"]
        changed = saved["objects"][0]
        self.assertEqual(
            changed["attributes"], {"hp": 65, "max_hp": 100, "filled_pixels": 5}
        )
        self.assertEqual(changed["attributes_source"], "deterministic_pixels")
        self.assertEqual(changed["owner_id"], actor["id"])
        self.assertEqual(changed["id"], hud["id"])
        self.assertEqual(saved["target_ids"], [hud["id"]])
        with self.assertRaises(HTTPError) as stale:
            self.request("/api/annotations", submitted)
        self.assertEqual(stale.exception.code, 409)
        with self.assertRaises(HTTPError) as dangling:
            self.request(
                "/api/annotations",
                {
                    **submitted,
                    "annotation_revision": saved["label_revision"],
                    "objects": objects[:1],
                },
            )
        self.assertEqual(dangling.exception.code, 400)
        self.assertEqual(
            self.catalog.get(case["id"]).data["label_revision"], saved["label_revision"]
        )
        self.assertEqual(
            1, len(list((self.catalog.labels / case["id"]).glob("*.json")))
        )

    def test_single_image_model_edit_review_yields_provisional_boxes(self):
        obj = {
            "id": "robot",
            "category": "robot",
            "bbox_xyxy": [3, 4, 8, 10],
            "attributes": {},
            "source": "vlm_estimate",
        }
        report = {
            "status": "pass",
            "source": "vlm_estimate",
            "reasons": ["ok"],
            "annotations": [obj],
        }
        parent = self.imported()
        payload = {
            "frame": "upload",
            "source_image": data_url(png("black")),
            "review": True,
            "instruction": "add a game character",
        }
        with (
            patch.dict("os.environ", {"GEMINI_API_KEY": "test-only", "GEMINI_EDIT_MODEL": "gemini-edit-fixture",
                                      "GEMINI_REVIEW_MODEL": "gemini-review-fixture"}),
            patch("game_edit.lab.edit_image", return_value=png("red")) as editor,
            patch("game_edit.lab.review_edit", return_value=report) as reviewer,
        ):
            result = self.request("/api/edits/gemini", payload)["case"]
        self.assertEqual(editor.call_count, 1)
        self.assertEqual(reviewer.call_count, 1)
        self.assertEqual(editor.call_args.kwargs["model"], "gemini-edit-fixture")
        self.assertEqual(reviewer.call_args.kwargs["model"], "gemini-review-fixture")
        self.assertEqual(result["scene_group"], parent["scene_group"])
        self.assertEqual(result["review_status"], "pass")
        self.assertEqual(result["review_reasons"], ["ok"])
        self.assertEqual(result["objects"], [obj])
        self.assertFalse(result["has_object_reference"])

    def test_local_edits_only_inherit_confirmed_objects_and_owner_chains(self):
        frame = png("black")
        sprite = BytesIO()
        Image.new("RGBA", (2, 2), (255, 0, 0, 200)).save(sprite, "PNG")
        actor = {"id": "actor", "category": "player", "bbox_xyxy": [2, 2, 5, 5],
                 "source": "human_local"}
        coin = {"id": "coin", "category": "coin", "bbox_xyxy": [8, 2, 12, 5],
                "bbox_source": "model_detection"}
        linked = {"id": "icon", "category": "icon", "bbox_xyxy": [6, 2, 8, 5], "owner_id": "coin"}
        for flags, eligible in (
            ({"has_object_reference": False, "ground_truth": True}, []),
            ({"has_object_reference": True, "annotation_source": "vlm_estimate"}, []),
            ({"ground_truth": True}, ["actor"]),
            ({"has_object_reference": True, "annotation_source": "deterministic_pixels"}, ["actor"]),
        ):
            with self.subTest(flags=flags):
                parent = self.catalog.save(frame, frame, {
                    **flags, "objects": [actor, coin, linked], "title": "edit reference regression",
                })
                self.assertEqual(parent["reference_object_ids"], eligible)
                self.assertEqual(parent["objects"], [actor, coin, linked])
                source = {"case_id": parent["id"], "frame": "after", "x": 16, "y": 10, "width": 8}
                for owner_id in ("coin", "icon", *([] if eligible else ["actor"])):
                    with self.assertRaises(HTTPError) as failure:
                        self.request("/api/edits/hud", {**source, "hp": 70, "owner_id": owner_id})
                    self.assertEqual(failure.exception.code, 400)
                linked_owner = {"owner_id": eligible[0]} if eligible else {}
                hud = self.request("/api/edits/hud", {**source, **linked_owner, "hp": 70})["case"]
                placed = self.request("/api/edits/composite", {
                    **source, "category": "beacon", "asset_image": data_url(sprite.getvalue()),
                })["case"]
                for edited in (hud, placed):
                    self.assertTrue(edited["has_object_reference"])
                    self.assertEqual([o["id"] for o in edited["objects"]], [*edited["target_ids"], *eligible])
                if eligible:
                    self.assertEqual(hud["objects"][0]["owner_id"], "actor")

    def test_review_uses_existing_bytes_and_detects_replacement(self):
        run, _ = run_edit(
            demo_source(),
            "image/png",
            DEMO_INTENT,
            tools=EditTools("local-hud", demo_edit),
            runs_dir=self.catalog.runs,
        )
        original = (run / "edited.png").read_bytes()
        initial_record = (run / "review.json").read_bytes()
        review, status = review_saved(run)
        self.assertEqual(status, "pass")
        self.assertEqual(
            json.loads(review.read_text(encoding="utf-8"))["image_sha256"],
            digest(original),
        )
        self.assertEqual((run / "review.json").read_bytes(), initial_record)
        self.assertEqual((run / "edited.png").read_bytes(), original)
        (run / "edited.png").write_bytes(png("red"))
        with self.assertRaisesRegex(ValueError, "摘要"):
            review_saved(run)

    def test_openai_routes_cannot_start_new_edits(self):
        for route in ("/api/edits/openai", "/api/edits/intent/local-model"):
            with self.assertRaises(HTTPError) as error:
                self.request(route, {})
            self.assertEqual(error.exception.code, 404)
        self.assertFalse(self.request("/api/cases")["cases"])

    def test_unavailable_gemini_reviewer_keeps_candidate_for_review_only_retry(self):
        from game_edit.gemini import GeminiError
        request = {"frame": "upload", "source_image": data_url(png("black")), "instruction": "insert courier"}
        with (patch("game_edit.lab.api_key", return_value="fixture"),
              patch("game_edit.lab.edit_image", return_value=png("red")) as edit,
              patch("game_edit.lab.review_edit", side_effect=GeminiError("offline fixture"))):
            case = self.request("/api/edits/gemini", request)["case"]
            self.assertEqual(case["review_status"], "error")
            checked = self.request("/api/reviews/recheck", {"case_id":case["id"], "after_sha256":case["after_sha256"]})["case"]
            self.assertEqual(checked["semantic_recheck"]["status"], "pass")
            self.assertEqual(checked["after_sha256"], case["after_sha256"])
            edit.assert_called_once()

    def test_recheck_is_independent_from_frozen_labels_and_reuses_the_same_pixels(self):
        from game_edit.gemini import GeminiError
        case = self.imported()
        req = {"case_id":case["id"], "after_sha256":case["after_sha256"]}
        self.semantic.side_effect = [GeminiError("fixture"), self.semantic.return_value]
        error = self.request("/api/reviews/recheck", req)["case"]
        self.assertEqual(error["semantic_recheck"]["status"], "error")
        done = self.request("/api/reviews/recheck", req)["case"]
        receipt = done["semantic_recheck"]
        self.assertEqual((receipt["status"], receipt["role"], receipt["provider"]), ("pass", "recheck", "gemini"))
        self.assertEqual(done["objects"], case["objects"])
        self.assertEqual(receipt["after_sha256"], case["after_sha256"])
        self.assertEqual(self.request("/api/reviews/recheck", req)["case"]["semantic_recheck"], receipt)
        self.assertEqual(self.semantic.call_count, 2)
        with self.assertRaises(HTTPError) as stale:
            self.request("/api/reviews/recheck", {**req, "after_sha256":"old"})
        self.assertEqual(stale.exception.code, 409)

    def test_people_detection_exports_the_final_pixels_and_keeps_references_separate(self):
        case = self.imported()
        request = {"case_id": case["id"], "after_sha256": case["after_sha256"], "annotation_revision": None}
        url = "/api/annotations/people/" + case["id"]
        with self.assertRaises(HTTPError) as absent:
            self.request(url)
        self.assertEqual(absent.exception.code, 404)
        boxes = [
            {"category": "people", "bbox_xyxy": [2, 11, 7, 18]},
            {"category": "people", "bbox_xyxy": [16, 3, 23, 14]},
        ]
        with patch("game_edit.people_annotations.detect_people", return_value=boxes) as detect:
            with self.assertRaises(HTTPError) as stale:
                self.request("/api/annotations/people", {**request, "after_sha256": "changed"})
            self.assertEqual(stale.exception.code, 409)
            saved = self.request("/api/annotations/people", request)["case"]
            report = self.request(url)
            self.assertEqual(saved["people_detection"], report)
            self.assertEqual(saved["objects"], [])
            self.assertFalse(saved["has_object_reference"])
            self.assertEqual(report["image_sha256"], case["after_sha256"])
            self.assertEqual(report["image_size"], [30, 20])
            self.assertEqual(report["provider"], "gemini")
            self.assertEqual(report["source"], "model_detection")
            self.assertEqual(report["objects"][0], {**boxes[1], "id": "people-1"})
            self.assertEqual(report["objects"][1], {**boxes[0], "id": "people-2"})
            self.assertEqual(self.request("/api/cases")["cases"][0]["people_detection"], report)
            with urlopen(self.base + url + "/preview.png") as stream, Image.open(BytesIO(stream.read())) as img:
                self.assertEqual(img.size, (30, 20))
            self.request("/api/annotations/people", request)
            detect.assert_called_once_with(self.catalog.get(case["id"]).asset("after").read_bytes(), model=report["model"])
        self.assertNotIn("people_detection", self.catalog.get(case["id"]).data)
        self.catalog.get(case["id"]).asset("after").write_bytes(png("blue"))
        with self.assertRaises(HTTPError) as outdated:
            self.request(url)
        self.assertEqual(outdated.exception.code, 404)
        self.assertNotIn("people_detection", self.request("/api/cases")["cases"][0])

    def test_auto_people_runs_after_generation_and_detector_failure_can_retry_on_saved_image(self):
        from game_edit.gemini import GeminiError
        from game_edit.model_policy import vision_model

        payload = {"frame": "upload", "source_image": data_url(png("black")),
                   "instruction": "沿路加入人物", "annotate_people": True}
        with (
            patch.dict("os.environ", {"GEMINI_API_KEY": "unit-test-only"}),
            patch("game_edit.lab.edit_image", return_value=png("red", (40, 32))) as editor,
            patch("game_edit.lab.review_edit", return_value={
                "status": "pass", "source": "vlm_estimate", "reasons": ["ok"], "annotations": [],
            }),
            patch("game_edit.people_annotations.detect_people", side_effect=[GeminiError("服务暂不可用"), []]) as detector,
        ):
            with self.assertRaises(HTTPError) as invalid:
                self.request("/api/edits/gemini", {**payload, "annotate_people": "yes"})
            self.assertEqual(invalid.exception.code, 400)
            editor.assert_not_called()
            saved = self.request("/api/edits/gemini", payload)["case"]
            self.assertIn("服务暂不可用", saved["people_detection_error"])
            after = self.catalog.get(saved["id"]).asset("after").read_bytes()
            detector.assert_called_once_with(after, model=vision_model("review"))
            recovered = self.request("/api/annotations/people", {"case_id": saved["id"]})["case"]
            editor.assert_called_once()
            self.assertEqual(recovered["people_detection"]["objects"], [])
            self.assertEqual(recovered["people_detection"]["image_size"], [40, 32])
