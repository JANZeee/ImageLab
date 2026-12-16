# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26,<3", "pillow>=10.1", "playwright==1.65.3"]
# ///
"""Offline end-to-end checks of image queueing, recovery, and exported data.

Run with the project Python or use uv run --offline --script scripts/smoke_image_pipeline.py
--browser msedge for an additional real workbench submission. No model weights or keys required.
"""

import argparse
import base64
import json
import multiprocessing
import os
import socket
import sys
import tempfile
import threading
import time
from collections import Counter
from contextlib import ExitStack, contextmanager
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game_edit import (
    frame_annotations,
    gemini,
    hud_digit_audit,
    lab,
    perception,
    resource_scheduler,
    scene_generation,
)
from game_edit.catalog import Catalog, digest

SIZE = (144, 96)
TARGET = [72, 12, 104, 70]
WORD = {"text": "LAB", "line": 0, "bbox_xyxy": [8, 10, 28, 18]}
SCORE = {"text": "35", "line": 1, "bbox_xyxy": [8, 32, 21, 40]}
PAUSED = {"action": "pause", "lane": "render"}
RESUME = {"action": "resume", "lane": "render"}


def fixture(seed):
    # Visible identity, text and foreground with known pixel coordinates.
    image = Image.new("RGB", SIZE, (seed, 32, 64))
    draw = ImageDraw.Draw(image)
    draw.text((8, 8), "LAB", fill="white")
    if seed:
        draw.text((8, 30), "35", fill="white")
    l, t, r, b = TARGET
    draw.rectangle((l, t, r-1, b-1), fill="#44d62c")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def poll(probe, timeout=90):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if result := probe():
            return result
        time.sleep(.12)
    raise AssertionError("Local workbench did not reach the expected state in time")


class Client:
    def __init__(self, port):
        self.port = port
        self.url = f"http://127.0.0.1:{port}"

    def request(self, path, data=None, *, queued=False, expected=(200, 201)):
        client = HTTPConnection("127.0.0.1", self.port, timeout=12)
        headers = {"Origin": self.url, "Content-Type": "application/json"}
        if queued:
            headers["X-ImageLab-Queue"] = "1"
        try:
            body = json.dumps(data).encode() if data is not None else None
            client.request("POST" if body else "GET", "/api/" + path, body, headers)
            resp = client.getresponse()
            raw = resp.read()
            assert resp.status in expected, (path, resp.status, raw[:120])
            return raw if resp.getheader("Content-Type").startswith("application/zip") else json.loads(raw)
        finally:
            client.close()

    def create(self, name):
        return self.request("tasks", {"request_id": name, "title": name})["task"]["id"]

    def enqueue(self, route, payload):
        result = self.request(route, payload, queued=True, expected=(202,))
        assert result["job_id"].startswith("render:")
        return result["job_id"]

    def status(self, job):
        return self.request("jobs/images/" + job.split(":")[1])

    def action(self, action, job):
        return self.request("jobs/control", {"action": action, "id": job})

    def rows(self):
        return self.request("jobs")["jobs"]

    def result(self, job):
        def finished():
            row = self.status(job)
            if row["state"] in ("queued", "running", "cancelling"):
                return None
            assert row["state"] in ("ready", "needs_review"), (job, row.get("reason"), row.get("error"))
            return row["result"]["case"]
        return poll(finished)


def isolated(folder):
    return patch.dict(os.environ, {
        "RAZERIMAGELAB_SETTINGS_DIR": str(folder / "settings"), "RAZERIMAGELAB_OCR_MODELS": "",
        "GEMINI_API_KEY": "offline-fixture", "GOOGLE_API_KEY": "", "OPENAI_API_KEY": "",
        "DEEPSEEK_API_KEY": "", "IMAGELAB_API_KEY": "", "IMAGELAB_BASE_URL": "",
    })


@contextmanager
def offline(folder, *, crash=None, hold=None, fail_once=False):
    """Replace only inference, hardware telemetry and external I/O. Keep disk and scheduler real."""
    (folder / "pairs.json").write_text('{"version":1,"cases":[]}', encoding="utf-8")
    calls = Counter()
    connect = socket.socket.connect

    def guard(sock, address):
        if isinstance(address, tuple) and address[0] not in {"127.0.0.1", "::1"}:
            calls["external_attempts"] += 1
            raise AssertionError("External connection attempted in offline test")
        return connect(sock, address)

    def generation(*args, **kwargs):
        calls["draw"] += 1
        if crash == "drawing":
            os._exit(42)  # Simulate process loss after provider dispatch, before a response.
        if hold:
            assert hold.wait(45)
        return fixture(220), {"provider": "fixture"}

    def review(catalog, case, role, **kwargs):
        if crash == "checking":
            assert catalog.get(case["id"]).asset("after").is_file()
            os._exit(43)  # Persisted pixels, review and downstream jobs still unfinished.
        return {**case, "review_status": "pass"}

    def players(catalog, pair, image):
        calls["players"] += 1
        if fail_once and calls["players"] == 1:
            raise RuntimeError("injected player failure")
        return {"coverage": "supported", "objects": [
            {"id": "p1", "category": "player", "status": "supported", "bbox_xyxy": TARGET}]}

    def segment(image):
        calls["segment"] += 1
        inst = np.zeros(SIZE[::-1], np.uint16)
        l, t, r, b = TARGET
        inst[t:b, l:r] = 1
        return np.where(inst, 1, 2).astype(np.uint16), inst, {1: (1, .99)}, {1: "person", 2: "road"}

    def words(image, model):
        calls["words"] += 1
        return {"words": [WORD, SCORE] if image.getpixel((0, 0))[0] else [WORD]}

    def read_hud(catalog, pair, image, **kwargs):
        field = {"raw_text": "35", "key": "score", "status": "observed", "bbox_xyxy": SCORE["bbox_xyxy"],
                 "value": 35, "field_type": "number", "visible_owner": "Score"}
        return {"numeric_checks": [], "verified_hud_numbers": [field] if image.getpixel((0, 0))[0] else []}

    with ExitStack() as stack:
        stack.enter_context(isolated(folder))
        stack.enter_context(patch.object(socket.socket, "connect", guard))
        def replace(module, name, value):
            stack.enter_context(patch.object(module, name, value))

        replace(lab.LabHandler, "log_request", lambda *args: None)
        replace(resource_scheduler, "_sensors", lambda: {
            "cpu_percent": 13, "cpu_count": 8, "memory_total_mb": 16384, "memory_available_mb": 8192,
            "gpu_total_mb": None, "gpu_available_mb": None})
        replace(gemini, "generate_image_with_details", generation)
        replace(scene_generation.hud_plan, "prepare", lambda *a, **kw: {"mode": "visual_only", "model": "fixture", "fields": []})
        replace(lab, "check_case", review)
        replace(lab, "edit_image", lambda *a, **kw: fixture(221))
        replace(lab, "review_edit", lambda *a, **kw: {"status": "pass", "source": "unlabeled", "reasons": [], "annotations": []})
        replace(lab.hud_annotations, "read_visible", lambda catalog, case: case)
        replace(hud_digit_audit, "_locate", lambda *args: ("generic", [], False))
        replace(perception.pixel_labels, "anchored", lambda *a, **kw: None)
        replace(perception.pixel_labels, "report", lambda cat, cid, sha: {
            "case_id": cid, "image_sha256": sha, "image_size": list(SIZE), "rows": []})
        replace(frame_annotations, "_ocr", read_hud)
        replace(frame_annotations, "_gemini_words", words)
        replace(frame_annotations, "_ground_words", lambda image, proposals, model: {"words": proposals})
        replace(frame_annotations, "_players", players)
        replace(frame_annotations.annotation_targets.people_detector, "target_evidence",
                lambda *a: [{"status": "supported", "views": 2, "score": .99}])
        replace(perception.perception_pages, "effective_plan", lambda *a: None)
        replace(perception.models, "depth", lambda image: np.arange(144*96, dtype=np.float32).reshape(SIZE[::-1]))
        replace(perception.models, "panoptic", segment)
        replace(perception.perception_review, "review", lambda *a: {"status": "reviewed", "rows": [
            {"id": 1, "status": "supported", "evidence": "visible"}]})
        try:
            yield calls
        finally:
            if hold:
                hold.set()
            assert not calls["external_attempts"], calls


@contextmanager
def server(folder):
    with lab.LabServer(0, Catalog(folder, folder / "runs")) as srv:
        srv.start_workers()
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            yield Client(srv.server_port)
        finally:
            srv.shutdown()
            thread.join(timeout=3)


def generate(task):
    return {"task_id": task, "prompt": "Offline demo", "reference_policy": "none",
            "request_id": "generate-once", "use_game_memory": False}


def check_archive(client, case, parent=None):
    cid, sha = case["id"], case["after_sha256"]
    raw = client.request(f"frame-annotations/export.zip?case_id={cid}&after_sha256={sha}")
    with ZipFile(BytesIO(raw)) as archive:
        assert archive.testzip() is None
        image = archive.read("image.png")
        assert digest(image) == sha
        for name in ("manifest.json", "targets.json"):
            label = json.loads(archive.read(name))
            assert (label["case_id"], label["image_sha256"]) == (cid, sha)
        assert label["objects"][0]["bbox_xyxy"] == TARGET
        if parent:
            assert label["parent_case_id"] == parent["id"]
            assert label["parent_image_sha256"] == parent["after_sha256"]
            assert label["objects"][0]["track_status"] == "matched"
        with Image.open(BytesIO(image)) as pixels:
            has_score = bool(pixels.getpixel((0, 0))[0])
        ocr = json.loads(archive.read("ocr.json"))
        assert ocr["words"] == ([WORD, SCORE] if has_score else [WORD])
        assert [field["raw_text"] for field in ocr["verified_hud_numbers"]] == (["35"] if has_score else [])
        assert archive.read("targets_yolo/labels/image.txt").split()[0] == b"0"
        with ZipFile(BytesIO(archive.read("perception.zip"))) as dense:
            assert dense.testzip() is None
            meta = json.loads(dense.read("manifest.json"))
            assert (meta["case_id"], meta["after_sha256"]) == (cid, sha)
            assert all(digest(dense.read(name)) == checksum for name, checksum in meta["files"].items())
            assert dense.read("rgb.png") == image
            depth = np.load(BytesIO(dense.read("depth.npy")), allow_pickle=False)
            assert depth.shape == SIZE[::-1] and np.isfinite(depth).all() and np.ptp(depth) > 0
            for name in ("instances.png", "semantic.png"):
                with Image.open(BytesIO(dense.read(name))) as mask:
                    assert mask.size == SIZE and mask.getpixel((80, 24)) == 1
                    assert mask.getpixel((8, 24)) != 1
    report = client.request("jobs/integrity/" + cid)
    assert (report["case_id"], report["image_sha256"]) == (cid, sha)
    assert report["status"] == ("passed" if has_score else "review"), report
    assert len(report["checks"]) == 8
    return report["status"]


def batch(folder):
    with offline(folder, fail_once=True) as calls:
        with server(folder) as work:
            work.request("jobs/control", PAUSED)
            data = generate(work.create("Demo"))
            jobs = [work.enqueue("generations", data)]
            assert work.enqueue("generations", data) == jobs[0]
            for i in range(49):
                upload = "data:image/png;base64," + base64.b64encode(fixture(i)).decode()
                jobs.append(work.enqueue("screenshots", {"task_id": work.create(f"Source-{i}"), "source_image": upload}))
            assert len(set(jobs)) == len(work.rows()) == 50
            work.action("cancel", jobs[-1])
            assert work.status(jobs[-1])["state"] == "cancelled"
            assert not calls["draw"]

        with server(folder) as work:
            snapshot = work.request("jobs")
            assert "render" in snapshot["paused"]
            assert Counter(row["state"] for row in snapshot["jobs"]) == {"queued": 49, "cancelled": 1}
            work.action("retry", jobs[-1])
            work.request("jobs/control", RESUME)
            cases = [work.result(job) for job in jobs]
            assert len({case["id"] for case in cases}) == 50
            assert work.enqueue("generations", data) == jobs[0]
            assert calls["draw"] == 1
            failure = poll(lambda: next((row for row in work.rows() if row["state"] == "partial"), None))
            assert failure["lane"] == "annotations" and failure["missing"] == ["people"], failure
            work.action("retry", failure["id"])
            parent, chain = cases[0], []
            for hp in (85, 65, 45, 25, 75):
                job = work.enqueue("edits/hud", {"case_id": parent["id"], "frame": "after", "x": 8, "y": 80,
                                                 "width": 54, "hp": hp})
                child = work.result(job)
                assert child["parent_case_id"] == parent["id"] and child["objects"][0]["attributes"]["hp"] == hp
                chain.append(child)
                parent = child
            family = work.request("tasks/" + data["task_id"])["task"]
            assert family["case_ids"] == [case["id"] for case in [cases[0], *chain]]
            assert len({case["after_sha256"] for case in cases + chain}) == 55

            def settled():
                rows = work.rows()
                expected = 55 * 3 + 1  # render, labels, maps per frame plus digit audit on generation
                if len(rows) < expected or any(row["state"] in ("running", "queued") for row in rows):
                    return None
                assert len(rows) == expected, Counter(row["lane"] for row in rows)
                errors = [row for row in rows if row["state"] not in ("ready", "needs_review")]
                assert not errors, errors[:2]
                return True

            poll(settled)
            assert calls == {"draw": 1, "segment": 55, "players": 56, "words": 55}, calls

            def automatic_results():
                results = {r["case_id"]: r.get("integrity") for r in work.rows()
                           if r["lane"] in ("image_generation", "image_import", "image_edit")}
                return results if len(results) == 55 and all(results.values()) else None

            # Fetch the automatic results before doing any manual integrity reads.
            automatic = poll(automatic_results, timeout=180)
            manual = {case["id"]: check_archive(work, case) for case in cases}
            for case, parent in zip(chain, [cases[0], *chain[:-1]]):
                manual[case["id"]] = check_archive(work, case, parent)
            assert automatic == manual, {k: (v, automatic.get(k)) for k, v in manual.items() if automatic.get(k) != v}
            status = Counter(manual.values())
            return {"tasks": len(cases), "edits": len(chain), "verified_exports": sum(status.values()),
                    "integrity": dict(status), "automatic_integrity": dict(Counter(automatic.values())),
                    "fixture_calls": dict(calls), "external_connections": 0,
                    "queue_after_restart": {"paused": 49, "cancelled_then_resumed": 1}, "retried": "players"}


def cancel_active(folder):
    hold = threading.Event()
    with offline(folder, hold=hold) as calls, server(folder) as work:
        sensors = resource_scheduler._sensors()
        with patch.object(resource_scheduler, "_sensors", lambda: {**sensors, "memory_available_mb": 128}):
            job = work.enqueue("generations", generate(work.create("Cancel-during-draw")))
            poll(lambda: work.status(job)["reason"] == "low_memory")
            assert not calls["draw"]
        poll(lambda: calls["draw"])
        work.action("cancel", job)
        assert work.status(job)["state"] == "cancelling"
        hold.set()
        poll(lambda: work.status(job)["state"] == "cancelled")
        rows = work.rows()
        # A provider may have returned usable pixels. Do not launch the paid digit audit on cancel.
        assert len(rows) == 1 and rows[0]["case_id"] and rows[0]["can_retry"], rows
        assert calls == {"draw": 1}
        work.action("retry", job)
        case = work.result(job)
        assert case["id"] == rows[0]["case_id"]
        poll(lambda: len(work.rows()) >= 4 and all(r["state"] == "ready" for r in work.rows()))
        check_archive(work, case)
        assert calls["draw"] == 1
        return {"memory_deferral": True, "background_steps_before_resume": 0, "draws_including_resume": 1}


def interrupted(folder, crash):
    with offline(folder, crash=crash), server(folder) as work:
        work.enqueue("generations", generate(work.create("Crash")))
        time.sleep(15)
        raise AssertionError("Expected injected crash was not reached")


def recover(folder, crash):
    # Kill an isolated child at a deterministic point. Never interrupt a user's workbench.
    with isolated(folder):
        child = multiprocessing.get_context("spawn").Process(target=interrupted, args=(folder, crash))
        child.start()
        child.join(30)
        if child.is_alive():
            child.terminate()
            child.join(5)
        assert child.exitcode == {"drawing": 42, "checking": 43}[crash], child.exitcode
    with offline(folder) as calls, server(folder) as work:
        def failed():
            return next((r for r in work.rows() if r["lane"] == "image_generation" and r["state"] == "failed"), None)

        row = poll(failed, timeout=15)
        if crash == "checking":
            assert row["reason"] == "checkpoint" and row["can_retry"], row
            work.action("retry", row["id"])
            case = work.result(row["id"])
            assert case["id"] == row["case_id"] and case["after_sha256"] == digest(fixture(220))
            poll(lambda: len(work.rows()) >= 4 and all(r["state"] == "ready" for r in work.rows()))
            check_archive(work, case)
        else:
            assert row["reason"] == "uncertain_result" and not row["can_retry"], row
            work.request("jobs/control", {"action": "retry", "id": row["id"]}, expected=(409,))
        assert not calls["draw"], "A recovery ran the generator again"
        return {"reason": row["reason"], "retry_allowed": row["can_retry"], "extra_draws": calls["draw"]}


def browser_check(folder, channel, out):
    from playwright.sync_api import expect, sync_playwright

    hold = threading.Event()
    with offline(folder, hold=hold) as calls, server(folder) as work, sync_playwright() as pw:
        browser = pw.chromium.launch(channel=None if channel == "chromium" else channel)
        page = browser.new_page(viewport={"width": 1440, "height": 930})
        page.set_default_timeout(12000)
        page.route("**/*", lambda req: req.continue_() if req.request.url.startswith(work.url + "/") else req.abort())
        errors, queued = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("response", lambda response: queued.append(response.url.split("/api/")[-1])
                if response.status == 202 and response.request.method == "POST" else None)
        try:
            page.goto(work.url)
            page.locator('[data-act=task-generate]').click()
            page.locator('#scene-generator [name=title]').fill("Offline pipeline")
            page.locator('#scene-generator [name=prompt]').fill("Offline demo")
            # Exercise the existing detector pipeline. The discovery modes have a separate browser smoke test.
            page.locator('#scene-generator [name=annotation_mode]').select_option("preset")
            page.locator('#scene-generator [type=submit]').click()
            page.locator(".jc-transfer").click()
            expect(page.locator(".jc-step[data-state=running]")).to_have_count(1)
            if out:
                page.screenshot(path=out / "image-queue.png")
            hold.set()
            expect(page.locator('[data-jc=filter][data-value=done] small')).to_have_text("1", timeout=20000)
            page.locator(".jc-open").click()
            page.locator("#task-instruction").fill("Adjust the background tint")
            page.locator('#task-composer [type=submit]').click()
            expect(page.locator(".task-version")).to_have_count(2)
            page.locator("#new-task").click()
            page.locator('[data-act=task-upload]').click()
            page.locator('#screenshot-importer [name=annotation_mode]').select_option("preset")
            page.locator('#screenshot-importer [name=source_image]').set_input_files({
                "name": "fixture.png", "mimeType": "image/png", "buffer": fixture(50)})
            page.locator('#screenshot-importer [type=submit]').click()
            expect(page.locator(".task-version")).to_have_count(1)
            page.locator('a[href="#jobs"]').click()
            expect(page.locator('[data-jc=filter][data-value=done] small')).to_have_text("3", timeout=20000)
            expect(page.locator('[data-jc=integrity][data-check=passed]')).to_have_count(3, timeout=20000)
            if out:
                page.locator("#toast.show").wait_for(state="detached")
                page.screenshot(path=out / "automatic-integrity.png")
            page.locator(".jc-item").filter(has_text="V02").locator("[data-jc=integrity]").click()
            expect(page.locator(".jc-check")).to_have_count(8)
            expect(page.locator(".jc-check[data-status=passed]")).to_have_count(8)
            if out:
                page.locator("#toast.show").wait_for(state="detached")
                page.screenshot(path=out / "edit-integrity.png")
            assert not errors, errors
            assert calls["draw"] == 1 and queued == ["generations", "edits/gemini", "screenshots"], queued
            return {"browser": channel, "queued": queued, "automatic_checks": 3,
                    "edit_checks": 8, "page_errors": len(errors)}
        finally:
            hold.set()
            browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", choices=("msedge", "chrome", "chromium"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run without -O to enable assertions")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    report = {"mode": "isolated HTTP workbench, synthetic fixtures, mock inference"}
    stages = {"batch": batch, "cancel_active": cancel_active, "unknown_result": lambda folder: recover(folder, "drawing"),
              "saved_checkpoint": lambda folder: recover(folder, "checking")}
    if args.browser:
        stages["workbench"] = lambda folder: browser_check(folder, args.browser, args.out)
    for name, exercise in stages.items():
        with tempfile.TemporaryDirectory() as temp:
            report[name] = exercise(Path(temp))
        print(f"PASS {name} {report[name]}", flush=True)
    report["seconds"] = round(time.monotonic() - started, 2)
    if args.out:
        (args.out / "pipeline.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
