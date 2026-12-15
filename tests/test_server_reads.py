import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection, HTTPResponse, RemoteDisconnected
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit import PRODUCT_NAME, __version__, workspace_id
from game_edit.catalog import Catalog, digest, visible_image_key
from game_edit.lab import LabServer
from game_edit.model_policy import agent_models, model_profile


def fixture_png(color, orientation=1):
    image = Image.new("RGB", (20, 12), color)
    exif = image.getexif()
    exif[274] = orientation
    output = BytesIO()
    image.save(output, format="PNG", compress_level=0, exif=exif)
    return output.getvalue()


class ServerReadTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.enterContext(patch.dict(os.environ, {"RAZERIMAGELAB_SETTINGS_DIR": str(self.root / "settings")}))
        self.image = fixture_png("red")
        (self.root / "a.png").write_bytes(self.image)
        (self.root / "b.png").write_bytes(fixture_png("blue"))
        self.row = {
            "id": "sample", "before": "a.png", "after": "b.png",
            "width": 20, "height": 12, "objects": [],
        }
        self.manifest = self.root / "pairs.json"
        self.manifest.write_text(json.dumps({"version": 1, "cases": [self.row]}), encoding="utf-8")
        self.catalog = Catalog(self.root, self.root / "runs")
        self.server = LabServer(0, self.catalog)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def request(self, route, headers=None, payload=None):
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as conn:
            if payload is None:
                conn.request("GET", route, headers=headers or {})
            else:
                conn.request("POST", route, json.dumps(payload).encode(), {"Content-Type": "application/json"})
            with conn.getresponse() as response:
                return response.status, response.headers, response.read()

    def replace_preserving_times(self, path, contents):
        original = path.stat()
        self.assertEqual(original.st_size, len(contents))
        path.write_bytes(contents)
        os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))

    def test_media_revalidates_actual_bytes_without_enumerating_cases_or_labels(self):
        url = "/media/sample/before"
        with (
            patch.object(self.catalog, "entries", side_effect=AssertionError("unrelated catalog read")),
            patch.object(self.catalog, "_apply_label", side_effect=AssertionError("label read")),
        ):
            status, headers, raw = self.request(url)
            self.assertEqual((status, raw), (200, self.image))
            self.assertEqual(headers["Cache-Control"], "private, no-cache")
            tag = headers["ETag"]
            self.assertEqual(tag, f'"{digest(raw)}"')
            status, headers, raw = self.request(url, {"If-None-Match": f'"old", W/{tag}'})
            self.assertEqual((status, raw, headers["ETag"]), (304, b"", tag))
            replacement = fixture_png("green")
            self.replace_preserving_times(self.root / "a.png", replacement)
            status, headers, raw = self.request(url, {"If-None-Match": tag})
            self.assertEqual((status, raw), (200, replacement))
            self.assertNotEqual(headers["ETag"], tag)
            changed = json.dumps({"version": 1, "cases": [dict(self.row, before="b.png")]})
            self.replace_preserving_times(self.manifest, changed.encode())
            self.assertEqual(self.request(url)[2], (self.root / "b.png").read_bytes())

    def test_external_image_and_label_edits_refresh_metadata(self):
        def listed():
            status, headers, raw = self.request("/api/cases", {"If-None-Match": "*"})
            self.assertEqual(status, 200)
            self.assertEqual(headers["Cache-Control"], "no-store")
            return json.loads(raw)["cases"][0]

        path = self.root / "a.png"
        original_key = visible_image_key(path)
        self.assertEqual(listed()["before_width"], 20)
        self.replace_preserving_times(path, fixture_png("navy", orientation=6))
        self.assertEqual((listed()["before_width"], listed()["before_height"]), (12, 20))
        self.assertNotEqual(visible_image_key(path), original_key)
        label = self.catalog.labels / "sample" / "v000000000001.json"
        label.parent.mkdir(parents=True)
        data = {"after_sha256": digest((self.root / "b.png").read_bytes()), "objects": [{"id": "cat"}]}
        label.write_bytes(json.dumps(data).encode())
        self.assertEqual(listed()["objects"], [{"id": "cat"}])
        data["objects"] = [{"id": "dog"}]
        self.replace_preserving_times(label, json.dumps(data).encode())
        self.assertEqual(listed()["objects"], [{"id": "dog"}])
        self.replace_preserving_times(self.root / "b.png", fixture_png("gray"))
        self.assertEqual(listed()["objects"], [])

    def test_named_local_media_is_available_immediately_after_import_and_metadata_changes(self):
        saved = self.catalog.save(self.image, self.image, {"objects": []})
        folder = self.catalog.imports / saved["id"]
        route = saved["after_url"]
        with patch.object(self.catalog, "entries", side_effect=AssertionError("full scan")):
            self.assertEqual(self.request(route)[2], self.image)
            alt = fixture_png("cyan")
            (folder / "other.png").write_bytes(alt)
            metadata = folder / "case.json"
            self.replace_preserving_times(metadata, metadata.read_bytes().replace(b'"after.png"', b'"other.png"'))
            self.assertEqual(self.request(route)[2], alt)

    def test_competing_label_writes_publish_exactly_one_revision(self):
        barrier = threading.Barrier(2)

        def save():
            barrier.wait(timeout=5)
            result = self.request("/api/annotations", payload={
                "case_id": "sample", "objects": [], "annotation_revision": None,
            })
            return result[0]

        with ThreadPoolExecutor(2) as workers:
            futures = [workers.submit(save) for _ in range(2)]
            self.assertEqual(sorted(f.result(timeout=5) for f in futures), [201, 409])
        revisions = list((self.catalog.labels / "sample").glob("*.json"))
        self.assertEqual(len(revisions), 1)
        self.assertEqual(json.loads(revisions[0].read_bytes())["objects"], [])

    def test_local_health_reports_matching_workspace_without_catalog_or_models(self):
        with patch.object(self.catalog, "select_pack", side_effect=AssertionError("enumeration")):
            status, headers, raw = self.request("/api/health")
        self.assertEqual((status, headers["Cache-Control"]), (200, "no-store"))
        body = json.loads(raw)
        workers = body.pop("worker_health")
        self.assertEqual(set(workers["lanes"]), {"annotations", "render", "digits", "perception"})
        self.assertIn("disk_reserve_mb", workers)
        self.assertEqual(body, {
            "app": PRODUCT_NAME, "version": __version__, "status": "ok", "agent_policy": "multi-provider-v2",
            "model_profile": model_profile(), "agents": agent_models(),
            "hud_digit_audit": True,
            "workspace_id": workspace_id(self.catalog.runs), "dataset_id": workspace_id(self.root),
        })
        self.assertEqual(self.request("/api/health", {"Origin": "https://other.example"})[0], 403)

    def test_second_server_cannot_take_over_an_active_port(self):
        with self.assertRaises(OSError):
            with LabServer(self.server.server_port, self.catalog):
                pass
        self.assertEqual(self.request("/api/health")[0], 200)

    def test_local_tab_can_verify_only_public_workbench_identity_without_credentials(self):
        route = "/api/workbench-identity"
        local_origin = "http://127.0.0.1:8793"
        with patch("game_edit.gemini_credential._read_saved_key", side_effect=AssertionError("credential read")):
            for origin in (local_origin, "http://localhost:8766", None):
                status, headers, raw = self.request(route, {"Origin": origin} if origin else {})
                self.assertEqual(status, 200)
                self.assertEqual(headers.get("Access-Control-Allow-Origin"), origin)
                self.assertIsNone(headers.get("Access-Control-Allow-Credentials"))
                self.assertEqual(headers["Cache-Control"], "no-store")
                self.assertEqual(json.loads(raw), {
                    "app": PRODUCT_NAME, "workspace_id": workspace_id(self.catalog.runs),
                    "dataset_id": workspace_id(self.catalog.dataset), "capabilities": ["api-settings"],
                })
        for request_headers in (
            {"Host": "other.invalid", "Origin": local_origin}, {"Origin": "null"},
            {"Origin": "http://localhost.other.invalid:8766"}, {"Origin": "http://localhost:65536"},
            {"Origin": local_origin, "Cookie": "session=example"},
            {"Origin": local_origin, "Authorization": "Bearer sample"},
        ):
            with self.subTest(request_headers=request_headers):
                status, headers, _ = self.request(route, request_headers)
                self.assertEqual(status, 403)
                self.assertIsNone(headers.get("Access-Control-Allow-Origin"))
        for protected in ("/api/settings", "/api/config", "/api/health", route + "?port=123"):
            status, headers, _ = self.request(protected, {"Origin": local_origin})
            self.assertEqual(status, 403)
            self.assertIsNone(headers.get("Access-Control-Allow-Origin"))

    def test_model_configuration_exposes_current_gemini_roles_and_key_availability(self):
        with (
            patch("game_edit.lab.api_key", return_value=""),
            patch("game_edit.gemini_credential._read_saved_key", return_value=""),
            patch.dict(os.environ, {"GEMINI_PLANNER_MODEL": "gemini-plan-test",
                                    "GEMINI_REVIEW_MODEL": "gemini-review-test"}),
            patch.object(sys, "frozen", True, create=True),
        ):
            config = json.loads(self.request("/api/config")[2])
        self.assertTrue(config["portable_build"])
        self.assertEqual(config["point_removal_model"], "gemini-plan-test")
        self.assertEqual(config["people_detection_model"], "gemini-review-test")
        self.assertFalse(config["point_removal_available"])
        self.assertFalse(config["gemini_removal_available"])
        self.assertNotIn("point_removal_cached", config)
        self.assertNotIn("local_inpaint_available", config)

    def test_malformed_and_incomplete_requests_receive_json_errors(self):
        cases = [
            ("", b"", 411),
            ("Content-Length: -1\r\n", b"", 400),
            ("Content-Length: 2\r\nContent-Length: 2\r\n", b"{}", 400),
            ("Transfer-Encoding: chunked\r\n", b"", 400),
            ("Content-Length: 4\r\n", b"{}", 400),
            ("Content-Length: 9\r\n", b'{"x":NaN}', 400),
            ("Content-Length: 50000000\r\n", b"", 413),
        ]
        for framing, body, expected in cases:
            with self.subTest(framing=framing), socket.create_connection(self.server.server_address, timeout=5) as sock:
                head = (
                    "POST /api/annotations HTTP/1.0\r\n"
                    f"Host: 127.0.0.1:{self.server.server_port}\r\n"
                    "Content-Type: application/json\r\n" + framing + "\r\n"
                )
                sock.sendall(head.encode("ascii") + body)
                sock.shutdown(socket.SHUT_WR)
                with HTTPResponse(sock) as response:
                    response.begin()
                    self.assertEqual(response.status, expected)
                    self.assertIn("error", json.load(response))
        self.assertFalse(self.catalog.labels.exists())
        self.assertEqual(self.request("/api/health")[0], 200)

    def test_dropped_client_during_headers_does_not_trigger_worker_exception(self):
        with (
            patch("socketserver._SocketWriter.write", side_effect=BrokenPipeError()),
            patch.object(self.server, "handle_error") as unhandled,
        ):
            with self.assertRaises(RemoteDisconnected):
                self.request("/media/sample/after")
            unhandled.assert_not_called()
        self.assertEqual(self.request("/api/health")[0], 200)
