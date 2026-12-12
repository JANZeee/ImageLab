# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26,<3", "pillow>=10.1", "playwright==1.65.3"]
# ///
"""Exercise the real offline PC workbench with an isolated server and desktop browser.

Run from the repository root with: uv run --script scripts/desktop_smoke.py
Use --browser msedge for installed Edge, or --browser chromium after installing Playwright's Chromium.
"""

import argparse
import base64
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import zipfile
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import patch

from PIL import Image, ImageDraw
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_edit import gemini
from game_edit.catalog import Catalog
from game_edit.lab import LabServer


@contextmanager
def isolated_server(folder):
    dataset = folder / "dataset"
    dataset.mkdir()
    (dataset / "pairs.json").write_text('{"version":1,"cases":[]}', encoding="utf-8")
    library = ROOT / "datasets/reference-library/pubg"
    if (library / "catalog.json").is_file():
        shutil.copytree(library, dataset / "reference-library/pubg")
    env = {
        "RAZERIMAGELAB_SETTINGS_DIR": str(folder / "settings"),
        "GEMINI_API_KEY": "offline-browser-fixture",
        "GOOGLE_API_KEY": "",
        "OPENAI_API_KEY": "",
    }
    calls = {"image": 0, "review": 0, "hud": 0}

    def fixture_response(url, body, key, **headers):
        if url.endswith(":generateContent"):
            calls["image"] += 1
            if calls["image"] == 1:
                raise gemini.GeminiError("Offline test failure")
            assert calls["image"] == 2, "Retry drew a second candidate for the same saved edit"
            reference = next(
                p["inlineData"]["data"] for p in body["contents"][0]["parts"] if "inlineData" in p
            )
            with Image.open(BytesIO(base64.b64decode(reference))) as source:
                edited = source.convert("RGB")
                ImageDraw.Draw(edited).rectangle((20, 16, 79, 63), fill="#44d62c")
                edited.save(folder / "expected-edit.png")
            data = base64.b64encode((folder / "expected-edit.png").read_bytes()).decode("ascii")
            return {
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": data}}]},
                    }
                ]
            }
        assert url == gemini.INTERACTIONS_URL, url
        fields = body["response_format"]["schema"]["properties"]
        if "screen_type" in fields and "regions" in fields:
            calls["hud"] += 1
            result = {"screen_type": "unknown", "regions": []}
        else:
            assert "checks" in fields, list(fields)
            calls["review"] += 1
            result = {
                "checks": {"intent_match": "pass", "scene_preserved": "pass"},
                "reasons": ["The fixture rectangle is visible."],
                "annotations": [],
            }
        return {
            "status": "completed",
            "steps": [{"type": "model_output", "content": [{"type": "text", "text": json.dumps(result)}]}],
        }

    with patch.dict(os.environ, env), patch.object(gemini, "_post", side_effect=fixture_response):
        with LabServer(0, Catalog(dataset, folder / "runs")) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                yield f"http://127.0.0.1:{server.server_port}", calls
            finally:
                server.shutdown()
                worker.join(timeout=5)


def desktop_geometry(page):
    no_overflow = page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    assert no_overflow, "Desktop has horizontal page overflow"
    brand = page.locator(".sidebar-brand .brand")
    expect(brand).to_be_visible()
    raster = Image.open(BytesIO(brand.screenshot(scale="css", animations="disabled"))).convert("RGB")
    green = []
    white = []
    for x in range(raster.width):
        for y in range(raster.height):
            r, g, b = raster.getpixel((x, y))
            if g > 125 and g > 2 * r and g > 2 * b:
                green.append((x, y))
            elif min(r, g, b) > 150 and max(r, g, b) - min(r, g, b) < 42:
                white.append((x, y))
    assert green and white, "Brand glyphs missing from the rasterized lockup"
    # Use the middle of the green word (exclude the snake at left and TM at right).
    gx, gr = min(x for x, _ in green), max(x for x, _ in green)
    green_y = [y for x, y in green if gx + (gr - gx) * 0.49 <= x <= gx + (gr - gx) * 0.78]
    # Compare the white initial capital I, avoiding the descender of the lowercase g.
    first_white = min(x for x, _ in white)
    white_y = [y for x, y in white if x == first_white or x == first_white + 1]
    bounds = [[min(s), max(s)] for s in (green_y, white_y)]
    assert max(abs(a - b) for a, b in zip(*bounds)) <= 2, f"Misaligned brand cap edges: {bounds}"
    return {"razer_cap_y": bounds[0], "imagelab_cap_y": bounds[1]}


def landing_matrix(page, base, output):
    matrix = []
    for width, height in ((1280, 720), (1440, 900)):
        for lang in ("zh-CN", "en"):
            page.set_viewport_size({"width": width, "height": height})
            page.goto(base + "/?lang=" + lang)
            expect(page.locator("html")).to_have_attribute("lang", lang)
            expect(page.locator("#new-task")).to_have_text("新建任务" if lang == "zh-CN" else "New task")
            expect(page.locator("#task-welcome-title")).to_be_visible()
            geo = desktop_geometry(page)
            for selector in (
                "#new-task",
                "[data-act=task-upload]",
                "[data-act=task-generate]",
                "[data-act=api-settings]",
            ):
                expect(page.locator(selector)).to_be_in_viewport(ratio=0.99)
            button_size = page.locator("#new-task").evaluate("e=>parseFloat(getComputedStyle(e).fontSize)")
            assert button_size >= 14, f"Primary desktop action is only {button_size}px"
            page.screenshot(path=output / f"home-{width}-{lang}.png", animations="disabled")
            opener = page.locator("[data-act=api-settings]")
            reduced = page.locator("#new-task").evaluate("""e => {
                const style = getComputedStyle(e);
                return matchMedia('(prefers-reduced-motion: reduce)').matches &&
                    style.transitionDuration.split(',').every(t => parseFloat(t) === 0) &&
                    style.animationName === 'none';
            }""")
            assert reduced, "Reduced-motion preference must suppress button animation and transitions"
            opener.focus()
            page.keyboard.press("Enter")
            dialog = page.locator("#modal[open]")
            expect(dialog.locator("#api-key-entry")).to_be_visible()
            expect(dialog).to_be_in_viewport(ratio=0.98)
            assert dialog.evaluate("e => e.scrollWidth <= e.clientWidth + 1")
            page.keyboard.press("Tab")
            assert dialog.evaluate("e=>e.contains(document.activeElement)"), (
                "Keyboard focus escaped open settings"
            )
            page.keyboard.press("Escape")
            expect(dialog).to_have_count(0)
            matrix.append(
                {
                    "viewport": [width, height],
                    "language": lang,
                    "new_task_font_px": button_size,
                    "reduced_motion": reduced,
                    **geo,
                }
            )
    return matrix


def upload_task(page, path, title):
    page.locator("#new-task").click()
    page.locator("[data-act=task-upload]").click()
    form = page.locator("#screenshot-importer")
    form.locator("[type=file]").set_input_files(path)
    expect(form.locator(".source-drop img")).to_be_visible()
    form.locator("[name=title]").fill(title)
    form.locator("[type=submit]").click()
    expect(page.locator("#modal[open]")).to_have_count(0)
    composer = page.locator("#task-composer")
    expect(composer).to_be_visible()
    expect(page.locator(".task-link.is-current .task-link-copy")).to_have_text(title)
    return composer.get_attribute("data-task-id"), composer.get_attribute("data-case-id")


def check_reference_preview(page, output, has_library):
    page.locator("[data-act=task-generate]").click()
    form = page.locator("#scene-generator")
    field = form.locator("[name=prompt]")
    text_mode = form.locator("[name=reference_mode][value=text]")
    image_mode = form.locator("[name=reference_mode][value=image]")
    source = form.locator("[name=reference_frame]")
    lookup = form.locator("#library-reference")
    button = lookup.get_by_role("button")
    preview = form.locator("#scene-input-preview")
    expect(text_mode).to_be_checked()
    expect(source).to_be_hidden()
    expect(lookup).to_be_hidden()
    expect(preview).to_be_hidden()
    field.fill("PUBG PC，第三人称步行，在树木密集的林地斜坡观察前方。")
    expect(text_mode).to_be_checked()
    expect(source).to_be_hidden()
    image_mode.check()
    source.select_option("auto")
    field.fill("")
    expect(button).to_be_disabled()
    result = {}
    if has_library:
        field.fill("PUBG PC，第三人称步行，在树木密集的林地斜坡观察前方。")
        with page.expect_response(lambda r: "/api/generations/reference-preview" in r.url) as request:
            button.click()
        selected = request.value.json()["selection"]
        assert selected["status"] == "selected" and selected["selected_id"] == "woods", selected
        expect(preview).to_be_visible()
        expect(lookup.get_by_role("status")).to_contain_text("林地")
        page.screenshot(path=output / "pubg-reference-preview.png", animations="disabled")
        language = page.locator("#modal [data-ui-language]")
        language.select_option("en")
        expect(lookup.get_by_role("status")).to_contain_text(selected["reason_en"])
        language.select_option("zh-CN")
        result = {"selected_id": selected["selected_id"], "sha256": selected["sha256"]}
    field.fill("赛车游戏中的雨天赛道")
    expect(preview).to_be_hidden()
    button.click()
    expect(lookup.get_by_role("status")).to_contain_text("纯文字生成")
    source.select_option("upload")
    expect(lookup).to_be_hidden()
    expect(form.locator("[name=reference_image]")).to_be_visible()
    text_mode.check()
    expect(source).to_be_hidden()
    expect(form.locator("[name=reference_image]")).to_be_hidden()
    expect(form.locator("[name=reference_image]")).to_be_disabled()
    expect(preview).to_be_hidden()
    page.once("dialog", lambda confirmation: confirmation.accept())
    form.locator("[data-act=dismiss]").click()
    expect(page.locator("#modal[open]")).to_have_count(0)
    return {**result, "unsupported_game": "text_fallback", "provider_calls": 0}


def check_press_feedback(page):
    page.emulate_media(reduced_motion="no-preference")
    button = page.locator("#new-task")
    button.hover()
    page.mouse.down()
    try:
        page.wait_for_function(
            """() => {
            const style = getComputedStyle(document.querySelector('#new-task'));
            return style.transitionDuration.split(',').some(t => parseFloat(t) > 0) &&
                style.transform !== 'none' && new DOMMatrix(style.transform).m42 >= 0.95;
        }""",
            timeout=3000,
        )
    finally:
        page.mouse.move(0, 0)
        page.mouse.up()
        page.emulate_media(reduced_motion="reduce")


def verify_export(page, case_id, image_path, workspace):
    page.locator("#inspector-tab-labels").click()
    page.locator("[data-act=annotate]").click()
    editor = page.locator("#annotator")
    editor.locator("#category").fill("marker")
    bbox = [20, 16, 80, 64]
    for i, value in enumerate(bbox):
        editor.locator(f"#coord-{i}").fill(str(value))
    editor.locator("[data-act=add-box]").click()
    expect(editor.locator(".draft-row")).to_have_count(1)
    editor.locator("[type=submit]").click()
    expect(page.locator("#modal[open]")).to_have_count(0)
    page.locator("[data-act=export-annotations]").click()
    page.locator("#export-format").select_option("yolo")
    with page.expect_download() as event:
        page.locator("#export-download").click()
    archive = workspace / "verified.zip"
    event.value.save_as(archive)
    with zipfile.ZipFile(archive) as z:
        manifest = json.loads(z.read("manifest.json"))
        assert manifest["case_id"] == case_id and manifest["objects"][0]["bbox_xyxy"] == bbox
        assert z.read("classes.txt").decode().strip() == "marker"
        image_bytes = z.read(manifest["image"]["file_name"])
        assert hashlib.sha256(image_bytes).hexdigest() == manifest["image"]["sha256"]
        with Image.open(BytesIO(image_bytes)) as exported, Image.open(image_path) as uploaded:
            assert (
                exported.size == uploaded.size
                and exported.convert("RGB").tobytes() == uploaded.convert("RGB").tobytes()
            )
            width, height = uploaded.size
        literal = z.read("labels/" + case_id + ".txt").decode().split()
        assert literal[0] == "0" and len(literal) == 5
        expected = [50 / width, 40 / height, 60 / width, 48 / height]
        assert all(abs(float(actual) - want) < 1e-6 for actual, want in zip(literal[1:], expected))
    page.keyboard.press("Escape")
    return {
        "format": "YOLO",
        "image_size": [width, height],
        "class": "marker",
        "bbox_xyxy": bbox,
        "download_image_sha256": manifest["image"]["sha256"],
    }


def recover_lost_edit(page, original_id):
    instruction = "Add a green marker in the upper left."
    field = page.locator("#task-instruction")
    field.fill(instruction)
    responses = []

    def lose_first_response(route):
        # Execute the actual HTTP handler, including storage and review. Drop only its delivery to the tab.
        saved = route.fetch()
        assert saved.status == 201, saved.text()
        responses.append(saved.json()["case"]["id"])
        route.abort("connectionreset")

    page.route("**/api/edits/gemini*", lose_first_response, times=1)
    field.press("Control+Enter")
    expect(page.locator("#task-edit-status")).to_be_visible()
    expect(field).to_have_value(instruction)
    page.reload()
    expect(field).to_have_value(instruction)
    field.press("Control+Enter")
    assert len(responses) == 1
    saved_id = responses[0]
    expect(page.locator("#task-composer")).to_have_attribute("data-case-id", saved_id)
    expect(page.locator(".task-version")).to_have_count(2)
    page.locator(f'.task-version[data-case-id="{original_id}"]').click()
    expect(field).to_have_value("")
    page.locator(f'.task-version[data-case-id="{saved_id}"]').click()
    return saved_id


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", choices=("chrome", "msedge", "chromium"), default="chrome")
    parser.add_argument("--output", type=Path, default=ROOT / "runs" / "desktop-smoke")
    options = parser.parse_args()
    output = options.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    sample = ROOT / "datasets" / "packs" / "generated-scenes-01" / "images" / "desert-grid.png"
    with tempfile.TemporaryDirectory(prefix="razer-browser-smoke-") as temp:
        workspace = Path(temp)
        with isolated_server(workspace) as (base, calls), sync_playwright() as pw:
            browser = pw.chromium.launch(channel=None if options.browser == "chromium" else options.browser)
            context = browser.new_context(locale="zh-CN", reduced_motion="reduce", accept_downloads=True)
            context.set_default_timeout(10000)
            # The product can probe a prior local installation at the preferred port.
            # This fixture must never send an API read or write to that other workbench.
            context.route(
                "**/*",
                lambda route: (
                    route.continue_()
                    if urlsplit(route.request.url).netloc == urlsplit(base).netloc
                    else route.abort()
                ),
            )
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            try:
                matrix = landing_matrix(page, base, output)
                check_press_feedback(page)
                page.locator("#ui-language").select_option("zh-CN")
                expect(page.locator("html")).to_have_attribute("lang", "zh-CN")
                reference_preview = check_reference_preview(page, output, (workspace / "dataset/reference-library/pubg/catalog.json").is_file())
                task, case = upload_task(page, sample, "沙漠赛道")
                field = page.locator("#task-instruction")
                draft = "\n  调整路面标记的位置。\n保留远景。 "
                field.fill(draft)
                page.reload()
                expect(field).to_have_value(draft)
                other_task, _ = upload_task(page, sample, "赛道备选")
                expect(field).to_have_value("")
                field.fill("Keep this alternative draft.")
                page.locator(f'.task-link[data-task-id="{task}"]').click()
                expect(field).to_have_value(draft)
                page.locator(f'.task-link[data-task-id="{other_task}"]').click()
                expect(field).to_have_value("Keep this alternative draft.")
                page.locator(f'.task-link[data-task-id="{task}"]').click()
                page.screenshot(path=output / "workbench-draft-1440.png", animations="disabled")
                field.press("Control+Enter")
                expect(page.locator("#task-edit-status")).to_contain_text("Offline test failure")
                expect(field).to_have_value(draft)
                page.reload()
                expect(field).to_have_value(draft)
                saved = recover_lost_edit(page, case)
                exported = verify_export(page, saved, workspace / "expected-edit.png", workspace)
                for width, height in ((1280, 720), (1440, 900)):
                    page.set_viewport_size({"width": width, "height": height})
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
                    expect(page.locator("#new-task")).to_be_in_viewport()
                    assert field.evaluate("e => parseFloat(getComputedStyle(e).fontSize)") >= 14
                    page.evaluate("window.scrollTo(0,0)")
                    page.screenshot(path=output / f"workbench-{width}.png", animations="disabled")
                assert calls == {"image": 2, "review": 1, "hud": 1}, calls
                assert not errors, errors
                report = {
                    "browser": browser.version,
                    "channel": options.browser,
                    "viewports": matrix,
                    "export": exported,
                    "verified": [
                        "button press feedback",
                        "keyboard dialog",
                        "language switch",
                        "upload",
                        "two isolated task drafts",
                        "reload before and after failed edit",
                        "recover committed edit after lost HTTP response",
                        "clear submitted source draft only",
                        "YOLO download pixels and coordinates",
                    ],
                    "simulated_provider_calls": calls,
                    "reference_preview": reference_preview,
                    "provider_network_calls": 0,
                }
                (output / "results.json").write_text(
                    json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
                (output / "failure.png").unlink(missing_ok=True)
                print("Desktop browser checks passed.", output)
            except Exception:
                page.screenshot(path=output / "failure.png", animations="disabled", timeout=5000)
                raise
            finally:
                context.close()
                browser.close()


if __name__ == "__main__":
    main()
