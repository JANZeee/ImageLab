# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26,<3", "pillow>=10.1", "playwright==1.65.3"]
# ///
"""Run a complete offline release in a disposable desktop workspace, using real ZIP downloads."""
import argparse
import json
import os
import sys
import tempfile
import threading
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image
from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game_edit import training_export, training_jobs
from game_edit.catalog import Catalog
from game_edit.lab import LabServer
from game_edit.training_release import digest


def test_pack(root):
    cases = []
    for index, name in enumerate(("Alpine", "Desert", "Forest")):
        path = root / f"{name}.png"
        Image.new("RGB", (160, 90), (index * 63, 110, 120)).save(path)
        cases.append({"id": name, "title": name, "source_kind": "screenshot", "before": path.name, "after": path.name,
                      "after_sha256": digest(path.read_bytes()), "width": 160, "height": 90,
                      "objects": [], "has_object_reference": True})
    (root / "pairs.json").write_text(json.dumps({"version": 1, "cases": cases}))
    return Catalog(root, root / "runs")


def fetch(page, link, folder):
    with page.expect_download() as event:
        link.click()
    item = event.value
    path = folder / item.suggested_filename
    item.save_as(path)
    return path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path)
    parser.add_argument("--browser", choices=["msedge", "chrome", "chromium"], default="msedge")
    args = parser.parse_args()
    with ExitStack() as stack:
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.dict(os.environ, {"RAZERIMAGELAB_SETTINGS_DIR": str(root / "settings"),
                           "GEMINI_API_KEY": "", "GOOGLE_API_KEY": "", "OPENAI_API_KEY": ""}))
        catalog = test_pack(root)
        report = training_export.preflight(catalog, {"purpose": "detection", "scope": "pack"})
        limit = max(row["asset_bytes"] for row in report["rows"])
        stack.enter_context(patch.object(training_export, "MAX_EXPORT_BYTES", limit))
        server = stack.enter_context(LabServer(0, catalog))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        stack.callback(server.shutdown)
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(channel=None if args.browser == "chromium" else args.browser)
        stack.callback(browser.close)
        page = browser.new_page(viewport={"width": 1490, "height": 950})
        page.set_default_timeout(10000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        folder = args.out or root / "downloads"
        folder.mkdir(parents=True, exist_ok=True)
        page.goto(f"http://127.0.0.1:{server.server_port}/#library")
        page.locator('[data-act="training-export"]').first.click()
        page.locator("#training-purpose").select_option("detection")
        page.locator("#training-check").click()
        expect(page.locator(".tr-plan")).to_contain_text("分卷 3")
        page.screenshot(path=folder / "preflight.zh-CN.png")
        page.locator("#training-download").click()
        expect(page.locator("#training-current [data-state=queued]")).to_have_count(1)
        page.keyboard.press("Escape")
        page.locator('a[href="#jobs"]').click()
        page.locator(".jc-exports [data-export-action=cancel]").click()
        expect(page.locator(".jc-exports [data-state=cancelled]")).to_have_count(1)
        page.locator(".jc-exports [data-export-action=retry]").click()
        expect(page.locator(".jc-exports [data-state=queued]")).to_have_count(1)
        server.start_workers()
        links = page.locator(".jc-exports .tr-links a")
        expect(links).to_have_count(3, timeout=18000)
        expect(page.locator(".jc-health-line")).to_have_attribute("data-state", "ok")
        page.locator("#ui-language").select_option("en")
        expect(page.locator(".jc-exports summary")).to_contain_text("Recent dataset exports")
        if not links.first.is_visible():
            page.locator(".jc-exports summary").click()
        expect(links.first).to_contain_text("Part 1")
        page.screenshot(path=folder / "export.en.png")
        members = []
        job = training_jobs.recent(catalog)[0]
        for i in range(3):
            path = fetch(page, links.nth(i), folder)
            assert digest(path.read_bytes()) == job["parts"][i]["sha256"]
            training_export.verify_archive(path)
            with ZipFile(path) as archive:
                members.extend(json.loads(archive.read("manifest.json"))["samples"])
        page.goto(f"http://127.0.0.1:{server.server_port}/#library")
        page.locator('[data-act="training-export"]').first.click()
        page.locator(".tr-history summary").click()
        expect(page.locator(".tr-history .tr-links a")).to_have_count(3)
        manifest = fetch(page, page.locator(".tr-history a[href*='releases/']"), folder)
        assert digest(manifest.read_bytes()) == job["release"]["manifest_sha256"]
        assert json.loads(manifest.read_bytes())["samples"] == members
        assert len({m["case_id"] for m in members}) == 3 and not errors, errors
        page.screenshot(path=folder / "history.en.png")
        print("PASS: preflight, close, cancel, retry, worker startup, EN/ZH, health, 3 volume downloads and history readback")


if __name__ == "__main__":
    main()
