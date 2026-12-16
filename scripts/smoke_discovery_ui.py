# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26,<3", "pillow>=10.1", "playwright==1.65.3"]
# ///
"""Offline workbench regression. Run uv run --offline --script scripts/smoke_discovery_ui.py."""

import argparse
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from smoke_image_pipeline import TARGET, WORD, fixture, offline, server

from game_edit import annotation_discovery

CUSTOM = {"mode": "custom", "prompt": "Find vending machines and read shop signs."}
AUTO = {"mode": "auto", "prompt": ""}


def discover(image, request, *, cid, sha, previous=None, resume_path=None):
    label = "vending_machine" if request == CUSTOM else "person"
    return {**request, "case_id": cid, "after_sha256": sha, "image_size": list(image.size),
            "coverage": "supported", "summary": "Offline fixture", "text_scope": "signs",
            "classes": [{"id": label, "label": label}],
            "objects": [{"id": "obj1", "label": label, "status": "supported", "bbox_xyxy": TARGET}],
            "texts": [{"id": "sign1", "status": "supported", **WORD}]}


def exercise(page, url):
    requests, errors = {}, []

    def record(req):
        route = req.url.split("/api/")[-1]
        if req.method == "POST" and route in {"screenshots", "generations", "edits/gemini", "frame-annotations/policy"}:
            requests[route] = req.post_data_json

    page.on("request", record)
    page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url + "/") else route.abort())
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(20_000)
    expect.set_options(timeout=20_000)
    page.goto(url + "/?lang=en")
    page.locator("[data-act=task-generate]").click()
    form = page.locator("#scene-generator")
    mode = form.locator("[name=annotation_mode]")
    expect(mode).to_have_value("auto")
    expect(mode).to_contain_text("Auto-discover")
    mode.select_option("preset")
    expect(form.locator("[data-discovery-note]")).to_be_hidden()
    mode.select_option("custom")
    form.locator("[name=annotation_prompt]").fill(CUSTOM["prompt"])
    form.locator("[name=prompt]").fill("Offline street scene")
    form.locator("[type=submit]").click()
    expect(page.locator(".task-version")).to_have_count(1)
    assert requests["generations"]["annotation_request"] == CUSTOM
    assert requests["generations"]["prompt"] == "Offline street scene"
    page.locator("[data-inspector-tab=labels]").click()
    classes = page.locator(".discovery-classes")
    expect(classes).to_contain_text("vending machine")
    page.locator("[data-scene-text]").click()
    expect(page.locator("[data-scene-box]")).to_have_count(1)
    page.locator("[data-act=ocr-boxes]").click()
    expect(page.locator("[data-ocr-box]")).not_to_have_count(0)
    page.locator("[data-scene-text]").click()
    expect(page.locator("[data-scene-box]")).to_have_count(0)
    expect(page.locator("[data-ocr-box]")).not_to_have_count(0)
    page.locator("#task-instruction").fill("Adjust the background tint")
    page.locator("#task-composer [type=submit]").click()
    expect(page.locator(".task-version")).to_have_count(2)
    assert "annotation_request" not in requests["edits/gemini"]
    expect(classes).to_contain_text("vending machine")
    page.locator("[data-inspector-tab=labels]").click()
    rules = page.locator(".task-label-options")
    rules.locator("summary").click()
    expect(rules.locator("[name=annotation_prompt]")).to_have_value(CUSTOM["prompt"])
    rules.locator("[name=annotation_mode]").select_option("auto")
    rules.locator("[data-apply-label-policy]").click()
    expect(classes).to_contain_text("person")
    assert requests["frame-annotations/policy"]["annotation_request"] == AUTO

    page.locator("#new-task").click()
    page.locator("[data-act=task-upload]").click()
    form = page.locator("#screenshot-importer")
    expect(form.locator("[name=annotation_mode]")).to_have_value("auto")
    form.locator("[name=source_image]").set_input_files({
        "name": "fixture.png", "mimeType": "image/png", "buffer": fixture(50)})
    form.locator("[type=submit]").click()
    expect(page.locator(".task-version")).to_have_count(1)
    expect(classes).to_contain_text("person")
    assert requests["screenshots"]["annotation_request"] == AUTO
    assert not errors, errors
    return {"generated": "custom", "edit": "inherited", "relabel": "auto", "upload": "auto",
            "independent_text_layers": True, "browser_errors": errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", choices=["msedge", "chrome", "chromium"], default="msedge")
    channel = parser.parse_args().browser
    with tempfile.TemporaryDirectory() as tmp, offline(Path(tmp)), patch.object(annotation_discovery, "run", discover):
        with server(Path(tmp)) as client, sync_playwright() as pw:
            browser = pw.chromium.launch(channel=None if channel == "chromium" else channel)
            try:
                print(json.dumps(exercise(browser.new_page(viewport={"width": 1440, "height": 930}), client.url)))
            finally:
                browser.close()


if __name__ == "__main__":
    main()
