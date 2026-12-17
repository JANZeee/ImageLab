"""Exercise the portable Windows workbench, Gemini configuration and local image tools."""

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import wave
import zipfile
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from queue import Empty, Queue
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen


def verify_scene_docs(app):
    app = app.resolve()
    for document in (app / "batch-production.zh-CN.md", app / "batch-inputs.zh-CN.md",
                     app / "batch-budget.zh-CN.md", app / "README.md", app / "workspace-backup.zh-CN.md",
                     app / "worker-health.zh-CN.md", app / "split-registry.zh-CN.md"):
        for target in re.findall(r"\[[^\]\n]+\]\(([^)\s]+)\)", document.read_text(encoding="utf-8")):
            link = urlsplit(target)
            if link.scheme or not link.path:
                continue
            path = (document.parent / unquote(link.path)).resolve()
            assert path.is_relative_to(app) and path.is_file(), f"Broken link in {document.name}: {target}"
    assert (app / "Try-ImageLab.cmd").is_file()
    print("PASS  desktop guide, backup, health and split registry documentation")


def verify_scene_examples(api, get, config):
    generation = config["scene_generation"]
    providers = generation["providers"]
    assert set(providers) == {"gemini"}
    enabled = config["gemini_available"]
    assert isinstance(enabled, bool) and providers["gemini"]["available"] == enabled
    agents = config["agents"]
    assert agents["provider"] == "gemini"
    assert all(agents[role] == "nano-banana" or agents[role].startswith(("gemini-", "nano-banana-"))
               for role in ("planner", "generation", "edit", "removal", "review", "recheck"))
    assert agents["generation"] == providers["gemini"]["model"]
    assert config["gemini_image_model"] == agents["edit"] and config["gemini_planner_model"] == agents["planner"]
    assert config["gemini_review_model"] == agents["review"] and config["case_recheck_available"] == enabled
    presets = generation["presets"]
    ids = {preset["id"] for preset in presets}
    assert presets and len(ids) == len(presets)
    assert all(preset["title"] and preset["title_en"] and preset["prompt"] for preset in presets)

    packs = {item["id"] for item in config["packs"]}
    assert "base" in packs and packs <= {"base", "public-scenes-01", "generated-scenes-01"}
    base = api("/api/cases")["cases"]
    assert base and all(case["source_kind"] == "procedural_game" for case in base)
    pack = "?pack=generated-scenes-01" if "generated-scenes-01" in packs else "?pack=base"
    assert api("/api/config" + pack)["pack"] == pack.split("=")[1]
    examples = api("/api/cases" + pack)["cases"]
    assert examples
    frame = examples[0]
    if pack != "?pack=base":
        assert api("/api/gameplay-fidelity/" + frame["id"] + pack) == {"report": None}
    if not enabled and pack != "?pack=base":
        try:
            api("/api/gameplay-fidelity" + pack, {"case_id": frame["id"], "after_sha256": frame["after_sha256"],
                                                   "game": "asphalt", "repair": False})
        except HTTPError as error:
            with error:
                assert error.code == 400 and "Gemini" in json.load(error)["error"]
        else:
            raise AssertionError("Expected an unconfigured screenshot audit to stop before search.")
    for case in examples:
        if pack == "?pack=base":
            raw = get(case["after_url"])
            assert raw.startswith(b"\x89PNG\r\n\x1a\n")
            assert hashlib.sha256(raw).hexdigest() == case["after_sha256"]
            continue
        assert case["source_kind"] == "generated_scene" and case["has_object_reference"] is False
        assert case["split"] == "unassigned" and case["objects"] == []
        provenance = case["generation"]
        assert all(provenance[key] for key in ("provider", "model", "prompt"))
        raw = get(case["after_url"])
        assert raw.startswith(b"\x89PNG\r\n\x1a\n") and raw == get(case["before_url"])
        assert hashlib.sha256(raw).hexdigest() == case["after_sha256"]
        width, height = (int.from_bytes(raw[i:i + 4], "big") for i in (16, 20))
        assert (width, height) == (case["width"], case["height"])

    for provider in ("openai", "local"):
        try:
            api("/api/generations" + pack, {"provider": provider, "prompt": presets[0]["prompt"]})
        except HTTPError as error:
            with error:
                assert error.code == 400 and json.load(error)["error"], f"Unexpected {provider} response"
        else:
            raise AssertionError(f"Unsupported generation provider accepted: {provider}")
    assert api("/api/cases" + pack)["cases"] == examples
    print(f"PASS  {len(presets)} scene presets, cloud provider status, "
          f"{len(examples)} example records, original PNG downloads and hashes")


@contextmanager
def running_server(command, root, env, log):
    server = subprocess.Popen([*command, "--port", "0"], cwd=root, env=env, stdout=subprocess.PIPE, stderr=log)
    lines = Queue(maxsize=1)
    reader = threading.Thread(target=lambda: lines.put(server.stdout.readline()), daemon=True)
    reader.start()
    try:
        line = lines.get(timeout=45).decode().strip()
        started = re.search(r"http://127\.0\.0\.1:(\d+)/", line)
        if not started:
            raise RuntimeError("Workbench failed to start: " + (root / "server.log").read_text(errors="replace"))
        yield started[0].rstrip("/"), started[1]
    except Empty as exc:
        raise RuntimeError("Workbench startup timed out") from exc
    finally:
        if server.poll() is None:
            server.terminate()
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=5)
        reader.join(timeout=2)
        server.stdout.close()


def verify_quickstart(app):
    page = (app / "START-HERE.html").read_text(encoding="utf-8")
    images = set(re.findall(r'<img src="([^"]+)"', page))
    assert 'href="#zh"' in page and 'href="#en"' in page
    # Older portable builds have only the five core views. Require a translated
    # counterpart for every additional view, without pinning the image count.
    views = {path.removesuffix("-en.png") for path in images if path.endswith("-en.png")}
    for name in ("home", "compare", "export", "settings", "generate"):
        assert f"images/quickstart/{name}" in views, name
    assert images == {f"{view}-{lang}.png" for view in views for lang in ("en", "zh")}
    for image in images:
        path = (app / image).resolve()
        assert path.is_relative_to(app.resolve()) and path.is_file()
    print(f"PASS  offline English and Chinese guides and all {len(images)} screenshots")


def verify_ffmpeg(app, root):
    """Exercise the exact video preview / frame-reader pipeline on the unpacked binary."""
    import imageio_ffmpeg as ff

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from game_edit import video_preview
    from scripts.build_windows import FFMPEG_SOURCES

    binary = app / "_internal/ffmpeg/ffmpeg.exe"
    assert list(app.rglob("ffmpeg*.exe")) == [binary]
    store = app / "licenses/ffmpeg"
    assert hashlib.sha256(binary.read_bytes()).hexdigest() in (store / "README.txt").read_text(encoding="utf-8")
    for name in ("build_ffmpeg_windows.sh", "mingw-w64.txt", "gcc-runtime.txt"):
        assert (store / name).stat().st_size > 0
    for license_name in ("COPYING", "COPYING.GPLv2"):
        assert b"GNU GENERAL PUBLIC LICENSE" in (store / license_name).read_bytes()
    for name, expected in FFMPEG_SOURCES.items():
        assert hashlib.sha256((store / "source" / name).read_bytes()).hexdigest() == expected
    source, target = root / "sample audio.wav", root / "sample video.mp4"
    with wave.open(str(source), "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        output.writeframes(bytes(32000))
    with patch.dict(os.environ, IMAGEIO_FFMPEG_EXE=str(binary), PATH=""):
        size = (64, 48)
        pixels = size[0] * size[1] * 3
        with video_preview.encoder(source, target, 4, size) as stream:
            for value in (0, 80, 160, 255):
                stream.write(bytes([value]) * pixels)
        assert ff.count_frames_and_secs(target)[0] == 4
        meta, *frames = ff.read_frames(str(target), pix_fmt="rgb24")
        assert meta["size"] == size and meta["codec"] == "h264" and meta["audio_codec"] == "aac", meta
        assert len(frames) == 4 and max(frames[0]) < 16 and min(frames[-1]) > 239
        with video_preview.decode(target, size) as raw:
            assert list(raw) == frames
        # FFmpeg 9 uses fd: for imageio's "-i -", unlike the preview's explicit pipe:0.
        copied = root / "imageio video.mp4"
        writer = ff.write_frames(str(copied), size, fps=4, codec="libx264")
        try:
            next(writer)
            for frame in frames:
                writer.send(frame)
        finally:
            writer.close()
        assert ff.count_frames_and_secs(copied)[0] == 4
    print("PASS  bundled FFmpeg sources, H.264 + AAC, frame count, imageio and preview round trips")


def verify(archive):
    checksum, filename = archive.with_suffix(".sha256").read_text(encoding="ascii").split()
    with archive.open("rb") as source:
        assert filename == archive.name and hashlib.file_digest(source, "sha256").hexdigest() == checksum
    with tempfile.TemporaryDirectory(prefix="razerimagelab-check-") as temp:
        root = Path(temp)
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(root)
        exe = root / "RAZERImageLab" / "RAZERImageLab.exe"
        verify_scene_docs(exe.parent)
        verify_quickstart(exe.parent)
        verify_ffmpeg(exe.parent, root)
        product, version = subprocess.check_output([str(exe), "--version"], cwd=root, timeout=20).decode().split()
        assert archive.name == f"{product}-{version}-windows-x64.zip"
        print(f"PASS  archive checksum and executable version {version}")
        setup = subprocess.run([str(exe), "--help"], cwd=root, capture_output=True, check=True, timeout=30)
        assert b"--configure-gemini" in setup.stdout
        assert b"--install-models" not in setup.stdout and b"--install-scene-model" not in setup.stdout
        runs = root / "user data" / "runs"
        command = [str(exe), "--no-browser", "--runs-dir", str(runs)]
        offline_env = os.environ.copy()
        offline_env.pop("IMAGEIO_FFMPEG_EXE", None)
        offline_env["PATH"] = str(Path(os.environ["SYSTEMROOT"]) / "System32")
        offline_env["RAZERIMAGELAB_SETTINGS_DIR"] = str(root / "settings")
        for key in ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "DEEPSEEK_API_KEY", "IMAGELAB_API_KEY"):
            offline_env.pop(key, None)
        with (root / "server.log").open("wb") as log:
            with running_server(command, root, offline_env, log) as (url, port):

                def get(path, payload=None, *, timeout=120):
                    body = json.dumps(payload).encode() if payload is not None else None
                    req = Request(url + path, data=body, headers={"Content-Type": "application/json", "Origin": url})
                    with urlopen(req, timeout=timeout) as response:
                        return response.read()

                def api(path, payload=None, *, timeout=120):
                    return json.loads(get(path, payload, timeout=timeout))

                health = api("/api/health")
                assert health["version"] == version
                assert health["app"] == "RAZERImageLab" and health["agent_policy"] == "multi-provider-v2"
                checks = api("/api/setup/check")["checks"]
                video = next(item for item in checks if item["id"] == "ffmpeg")
                assert video["ok"] and video["bundled"] and video["detail"] == "roundtrip_ok", video
                print("PASS  frozen Windows app selected its own FFmpeg and round-tripped two frames")
                config = api("/api/config")
                assert config["portable_build"] and config["screenshot_import_available"]
                assert api("/api/batches") == {"batches": []}
                template = (exe.parent / "examples/image-batch.csv").read_bytes()
                preview = api("/api/batches/preview", {"source": {
                    "filename":"image-batch.csv", "content_base64":base64.b64encode(template).decode("ascii")}})
                assert len(preview["items"]) == 3 and preview["planned_draws"] == 6
                assert not preview["can_start"] and api("/api/batches") == {"batches":[]}
                print("PASS  batch CSV preview, missing-key guard and no automatic submission")
                assert api("/api/jobs")["jobs"] == []
                assert config["video_generation"]["annotations"] is True
                assert config["pubg_validation_available"] == config["gemini_available"]
                shell = get("/")
                assert b"RAZERImageLab" in shell and b'id="task-list"' in shell
                settings = api("/api/settings")
                assert settings["provider"] == "gemini" and not settings["configured"] and not settings["verified"]
                assert settings["roles"] == {role: model for role, model in config["agents"].items() if role != "provider"}
                assert settings["revision"] and "api_key" not in settings
                assert config["hud_readings_model"] == settings["roles"]["review"]
                assert config["hud_readings_available"] is False
                assert config["gameplay_fidelity_available"] is False
                probe = Request(url + "/api/settings/models", method="POST", data=b"{}",
                                headers={"Origin": "https://example.invalid", "Content-Type": "application/json"})
                try:
                    urlopen(probe, timeout=5).close()
                except HTTPError as error:
                    with error:
                        assert error.code == 403
                else:
                    raise AssertionError("The settings endpoint accepted a cross-origin write")
                print("PASS  isolated API settings, six agent roles and same-origin access control")
                verify_scene_examples(api, get, config)
                reused = subprocess.run([*command, "--port", port], cwd=root, env=offline_env, capture_output=True, timeout=12)
                assert reused.returncode == 0 and url.encode() in reused.stdout, "Launcher failed to reuse its service"
                packs = {item["id"] for item in config["packs"]}
                pack = "?pack=public-scenes-01" if "public-scenes-01" in packs else "?pack=base"
                sample_id = "game-apex-01" if pack == "?pack=base" else "room-players"
                room = next(row for row in api("/api/cases" + pack)["cases"] if row["id"] == sample_id)
                original = get(room["after_url"])
                task = api("/api/tasks" + pack, {"request_id": "4274bfb6-2cba-4979-843a-04fff5927303"})["task"]
                assert task["status"] == "draft"
                screenshot = api("/api/screenshots" + pack, {
                    "task_id": task["id"],
                    "title": "Windows release check", "source_image": "data:image/png;base64," + base64.b64encode(original).decode(),
                })["case"]
                hud = api("/api/edits/hud" + pack, {
                    "case_id": screenshot["id"], "frame": "after", "x": 32, "y": 40, "width": 100, "hp": 70,
                })["case"]
                assert hud["objects"] and hud["parent_case_id"] == screenshot["id"]
                assert hashlib.sha256(get(hud["after_url"])).hexdigest() == hud["after_sha256"]
                assert get(screenshot["after_url"]) == get(hud["before_url"])
                reopened = api("/api/tasks/" + task["id"] + pack)["task"]
                assert reopened["status"] == "active" and reopened["root_case_id"] == screenshot["id"]
                assert reopened["latest_case_id"] == hud["id"] and reopened["case_ids"] == [screenshot["id"], hud["id"]]
                if pack != "?pack=base":
                    assert api("/api/tasks")["tasks"] == []
                scenes_pack = "?pack=generated-scenes-01" if "generated-scenes-01" in packs else pack
                generated = api("/api/cases" + scenes_pack)["cases"][0] if scenes_pack != pack else screenshot
                inserted = api("/api/edits/hud" + scenes_pack, {
                    "case_id": generated["id"], "frame": "after", "x": 10, "y": 12, "width": 80, "hp": 65,
                })["case"]
                removed = api("/api/edits/remove" + scenes_pack, {
                    "provider": "restore_source", "case_id": inserted["id"], "frame": "after",
                    "after_sha256": inserted["after_sha256"], "annotation_revision": None,
                    "target_id": inserted["restore_target_id"],
                })["case"]
                if scenes_pack != pack:
                    assert removed["generation_origin"]["case_id"] == generated["id"]
                assert removed["parent_case_id"] == inserted["id"] and removed["removal"]["inference_calls"] == 0
                assert removed["pixel_checks"]["source_restored_exactly"] and removed["objects"] == []
                if scenes_pack == pack:
                    reopened = api("/api/tasks/" + task["id"] + pack)["task"]
                review_route = "/api/human-review/" + hud["id"] + pack
                review = api(review_route)["review"]
                assert review["status"] == "pending" and review["revision"] == 0 and review["labels"]
                approved = api("/api/human-review" + pack, {
                    "case_id": hud["id"], "after_sha256": review["after_sha256"], "source_digest": review["source_digest"],
                    "base_revision": 0, "status": "approved", "labels": [{"id": r["id"], "action": "keep"} for r in review["labels"]],
                })["review"]
                print("PASS  launch, task draft, screenshot, linked edits, restore and downloads")
            with running_server(command, root, offline_env, log) as (url, port):
                assert api("/api/health")["workspace_id"] == health["workspace_id"]
                restored = api("/api/tasks/" + task["id"] + pack)["task"]
                assert restored["case_ids"] == reopened["case_ids"] and restored["latest_case_id"] == reopened["latest_case_id"]
                saved = next(c for c in api("/api/cases" + pack)["cases"] if c["id"] == hud["id"])
                assert saved["objects"] == hud["objects"] and saved["parent_case_id"] == screenshot["id"]
                assert hashlib.sha256(get(saved["after_url"])).hexdigest() == hud["after_sha256"]
                assert api(review_route)["review"] == approved
                validation_path = "/api/pubg-validation/" + hud["id"] + pack
                assert api(validation_path) == {"report": None}
                offline = api("/api/pubg-validation" + pack, {"case_id": hud["id"], "after_sha256": hud["after_sha256"]})["report"]
                assert offline["status"] == "unavailable" and offline["calls"] == 0
                assert offline["fidelity"]["status"] == "uncertain" and api(validation_path)["report"] == offline
                with zipfile.ZipFile(BytesIO(get("/api/human-review/export.zip" + pack + "&scope=pack&format=yolo"))) as dataset:
                    manifest = json.loads(dataset.read("manifest.json"))
                    assert [s["case_id"] for s in manifest["samples"]] == [hud["id"]]
                    sample = manifest["samples"][0]
                    assert hashlib.sha256(dataset.read(sample["image"])).hexdigest() == hud["after_sha256"]
                    assert json.loads(dataset.read(sample["annotations"]))["objects"] == hud["objects"]
                print("PASS  approved-only dataset export after restarting the portable workbench")
                print("PASS  fresh process restored task versions, final image bytes and object labels")
                assert api("/api/jobs")["worker_health"]["status"] == "ok"
                selection = {"case_ids": [hud["id"]], "purpose": "detection"}
                plan = api("/api/training/preflight" + pack, selection)
                assert plan["accepted"] == 1 and len(plan["volumes"]) == 1, plan["rows"]
                state = api("/api/training/jobs" + pack, {**selection, "preflight_id": plan["preflight_id"]})
                route = "/api/training/jobs/" + state["id"]
                deadline = time.monotonic() + 25
                while state["state"] in ("running", "queued") and time.monotonic() < deadline:
                    time.sleep(0.3)
                    state = api(route + pack)
                assert state["state"] == "ready", state
                volume = get(route + "/1.zip" + pack)
                assert hashlib.sha256(volume).hexdigest() == state["parts"][0]["sha256"]
                with zipfile.ZipFile(BytesIO(volume)) as z:
                    assert json.loads(z.read("manifest.json"))["samples"][0]["image_sha256"] == hud["after_sha256"]
                print("PASS  worker health, reviewed detection split, background ZIP and SHA-256")

            def workspace(*args):
                output = subprocess.check_output([str(exe), "workspace", *args], cwd=root, env=offline_env, timeout=90)
                return json.loads(output)

            archive_dir, copy_dir = root / "snapshot", root / "restored"
            source = ["--runs", runs, "--dataset", exe.parent / "_internal" / "datasets", archive_dir]
            assert workspace("plan", *source)["fits"] and not archive_dir.exists()
            receipt = workspace("backup", *source)
            checksum = receipt["manifest_sha256"]
            assert workspace("verify", archive_dir, "--expected-sha256", checksum)["files"] == receipt["files"]
            workspace("restore", archive_dir, copy_dir, "--expected-sha256", checksum)
            restored_command = [str(exe), "--no-browser", "--runs-dir", str(copy_dir / "runs"),
                                "--dataset", str(copy_dir / "datasets")]
            with running_server(restored_command, root, offline_env, log) as (url, port):
                assert api("/api/health")["workspace_id"] != health["workspace_id"]
                assert api("/api/training/releases" + pack)["history"][0]["revision"] == 1
                assert get(route + "/1.zip" + pack) == volume
                assert api("/api/tasks/" + task["id"] + pack)["task"]["case_ids"] == reopened["case_ids"]
                assert api("/api/training/preflight" + pack, selection)["registry"]["frozen"] == 1
                print("PASS  offline backup, checksum verification, restore, task lineage and frozen split readback")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    verify(args.archive)
