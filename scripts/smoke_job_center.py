# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26,<3", "pillow>=10.1", "playwright==1.65.3"]
# ///
"""Local browser regression for the job center. No API calls or user workspaces."""

import argparse
import os
import sys
import tempfile
import threading
from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game_edit import frame_annotations as labels
from game_edit import job_progress, perception, tasks
from game_edit.catalog import Catalog
from game_edit.lab import LabServer


def exercise(browser, url, folder, release, calls):
    page = browser.new_page(viewport={"width": 1440, "height": 930}, device_scale_factor=1)
    failures = []
    page.on("pageerror", lambda error: failures.append(str(error)))
    page.on("dialog", lambda prompt: prompt.accept())
    page.set_default_timeout(10000)
    page.goto(url)
    page.locator('a[href="#jobs"]').click()
    expect(page.locator("#page-heading")).to_have_text("任务中心")
    expect(page.locator(".jc-item")).to_have_count(3)
    expect(page.locator('.jc-step[data-state=running] progress')).to_have_attribute("value", "2")
    expect(page.locator(".jc-list")).to_contain_text("队列已暂停")
    if folder:
        folder.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=folder / "task-center.zh-CN.png")
    page.locator("#ui-language").select_option("en")
    expect(page.locator(".jc-tools")).to_contain_text("Active")
    page.get_by_placeholder("Search tasks").fill("Alpine")
    expect(page.locator(".jc-item")).to_have_count(1)
    page.get_by_placeholder("Search tasks").fill("")
    page.locator('[data-jc=mode][data-value=eco]').click()
    expect(page.locator('[data-jc=mode][data-value=eco]')).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".jc-slots small")).to_have_text("/ 1")
    page.locator(".jc-resource-card summary").click()
    expect(page.locator('[data-jc=resume]')).to_have_count(1)
    if folder:
        page.locator("#toast.show").wait_for(state="detached")
        page.screenshot(path=folder / "task-center.en.png")
    page.locator(".jc-item").filter(has_text="Alpine").locator('[data-jc=stop-group]').click()
    expect(page.locator(".jc-list")).to_contain_text("Cancelling")
    release.set()
    page.locator('[data-jc-refresh]').click()
    expect(page.locator('[data-jc=filter][data-value=cancelled] small')).to_have_text("1", timeout=12000)
    page.locator('[data-jc=filter][data-value=attention]').click()
    page.locator('.jc-step[data-state=failed] [data-jc=retry]').click()
    expect(page.locator('[data-jc=filter][data-value=done] small')).to_have_text("2", timeout=12000)
    page.locator('[data-jc=filter][data-value=cancelled]').click()
    page.locator(".jc-disclose").click()
    expect(page.locator('.jc-step[data-state=cancelled]')).to_have_count(2)
    page.reload()
    expect(page.locator('[data-jc=mode][data-value=eco]')).to_have_attribute("aria-pressed", "true")
    page.locator(".jc-resource-card summary").click()
    page.locator('[data-jc=resume]').click()
    expect(page.locator('[data-jc=pause]')).to_have_count(4)
    page.locator('[data-jc=mode][data-value=auto]').click()
    expect(page.locator('[data-jc=mode][data-value=auto]')).to_have_attribute("aria-pressed", "true")
    page.locator('.jc-item').filter(has_text="Alpine").locator(".jc-open").click()
    expect(page.locator("#page-heading")).to_contain_text("Alpine")
    assert calls == {"failed": 2, "cancelled": 1, "completed": 1}, calls
    assert not failures, failures
    print("PASS: progress, search, EN/ZH, persistent eco mode, pause/resume, cancellation, retry and open version")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path)
    parser.add_argument("--browser", choices=["msedge", "chrome", "chromium"], default="msedge")
    args = parser.parse_args()
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.dict(os.environ, {"RAZERIMAGELAB_SETTINGS_DIR": str(folder / "settings"),
                            "GEMINI_API_KEY": "", "OPENAI_API_KEY": "", "GOOGLE_API_KEY": ""}))
        (folder / "pairs.json").write_text('{"version":1,"cases":[]}')
        catalog = Catalog(folder, folder / "runs")
        stream = BytesIO()
        Image.new("RGB", (192, 108), "gray").save(stream, "PNG")
        samples, calls = {}, {"failed": 0, "cancelled": 0, "completed": 0}
        catalog.job_queue.pause("perception")
        for key, title in (("completed", "Aerial Drift · City Circuit"), ("failed", "Night Market · Store"),
                           ("cancelled", "Alpine Rally · Summit Pass")):
            task = tasks.create(catalog, {"title": title, "request_id": key})
            cid = "local-" + task["id"][5:]
            c = catalog.save(stream.getvalue(), stream.getvalue(), {"objects": [], "source_kind": "screenshot"},
                             case_id=cid)
            samples[cid] = key
            labels.enqueue(catalog, cid, c["after_sha256"])
            if key == "cancelled":
                perception.enqueue(catalog, cid, c["after_sha256"])
        real = labels.process
        release = threading.Event()

        def process(root, cid, sha):
            key = samples[cid]
            calls[key] += 1
            if key == "cancelled":
                job_progress.checkpoint("people", 2, 4)
                release.wait(60)
                job_progress.checkpoint("labels", 3, 4)
                raise AssertionError("Cancelled inference reached publication")
            if key == "failed" and calls[key] == 1:
                raise ValueError("offline failure")
            with patch.object(perception, "enqueue"):
                real(root, cid, sha)
        stack.enter_context(patch.object(labels, "process", side_effect=process))
        stack.enter_context(patch.object(labels, "_ocr", return_value={"words": [], "numeric_checks": []}))
        stack.enter_context(patch.object(labels, "_gemini_words", return_value={"words": []}))
        stack.enter_context(patch.object(labels, "_players", return_value={"objects": [], "coverage": "supported"}))
        server = stack.enter_context(LabServer(0, catalog))
        server.start_workers()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        stack.callback(server.shutdown)
        stack.callback(release.set)
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(channel=None if args.browser == "chromium" else args.browser)
        stack.callback(browser.close)
        exercise(browser, f"http://127.0.0.1:{server.server_port}/", args.out, release, calls)


if __name__ == "__main__":
    main()
