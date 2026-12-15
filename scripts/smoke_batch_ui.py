# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26,<3", "pillow>=10.1", "playwright==1.65.3"]
# ///
"""Offline UI smoke test using an isolated pack and deterministic inference.

Run with uv run --offline --script scripts/smoke_batch_ui.py --browser msedge
"""
import argparse
import json
import tempfile
from pathlib import Path
from zipfile import ZipFile

from playwright.sync_api import sync_playwright

from smoke_image_pipeline import offline, server


def approve(page, index, cid, ident):
    with page.expect_popup() as popup:
        page.locator(".batch-review").nth(index).click()
    review = popup.value
    review.wait_for_function("id => new URL(location.href).searchParams.get('case')===id && location.hash==='#workspace'", arg=cid)
    review.locator("img[src*='" + cid + "']").first.wait_for(state="attached")
    review.click("[data-act=human-review]")
    review.select_option("[name=review-status]", "approved")
    with review.expect_response(lambda r: "/api/human-review" in r.url and r.request.method == "POST") as vote:
        review.click("[data-review-save]")
    assert vote.value.ok
    review.click("[data-back-to-batch]")
    review.locator(".batch-review").first.wait_for()
    assert review.input_value("#batch-switcher") == ident
    review.close()


def run(page, client, calls, out):
    page.goto(client.url + "/#batches")
    page.locator("#batch-preview:enabled").wait_for()
    page.fill("#batch-form [name=title]", "Batch smoke")
    page.fill("#batch-prompt", "A race on a forest track, with score 35")
    page.fill("#batch-form [name=count]", "1")
    page.fill("#batch-form [name=edit_1]", "Change the lighting to sunset")
    page.fill("#batch-form [name=max_draws]", "1")
    page.click("#batch-preview")
    page.locator("#batch-start:enabled").wait_for()
    assert not calls["draw"] and not client.request("batches")["batches"]
    page.screenshot(path=out / "preview.png")
    page.select_option("#ui-language", "en")
    assert "Confirm and start" in page.inner_text("#batch-start")
    assert "The batch will pause" in page.inner_text("#batch-preview-panel")
    page.screenshot(path=out / "preview-en.png")
    page.select_option("#ui-language", "zh-CN")
    # Changing the plan must invalidate an old confirmation.
    page.fill("#batch-form [name=title]", "Race at sunset")
    assert not page.locator("#batch-start").count()
    page.click("#batch-preview")
    page.click("#batch-start")
    page.locator('#batch-status [data-state="budget"]').wait_for(timeout=60000)
    ident = page.input_value("#batch-switcher")
    assert client.request(f"batches/{ident}")["draws"] == 1
    page.screenshot(path=out / "limit.png")
    page.click('[data-batch="limits"]')
    page.fill("#batch-limits [name=max_draws]", "2")
    page.click("#batch-limits button")
    page.locator("#batch-limits").wait_for(state="hidden")
    page.click('[data-batch="resume"]')
    page.locator('#batch-status [data-state="completed"],#batch-status [data-state="attention"]').wait_for(timeout=60000)
    batch = client.request(f"batches/{ident}")
    ids = batch["case_ids"]
    assert batch["draws"] == len(ids) == 2 and batch["failed"] == 0, batch
    assert calls["draw"] == 1
    assert page.locator(".batch-review").count() == 2
    page.wait_for_function("Array.from(document.querySelectorAll('.batch-thumb img')).every(img=>img.naturalWidth)")
    page.screenshot(path=out / "results.png")
    page.check("#batch-approved")
    assert page.locator("[data-batch=export]").is_disabled()
    approve(page, 1, ids[-1], ident)
    page.locator(".batch-included").wait_for()
    page.click("[data-batch=export]")
    page.select_option("#training-purpose", "edit_pairs")
    with page.expect_response(lambda r: "/api/training/preflight" in r.url) as approved:
        page.click("#training-check")
    data = approved.value.request.post_data_json
    assert approved.value.ok and data["require_approved"] and data["case_ids"] == [ids[-1]]
    before = approved.value.json()
    assert not before["accepted"]
    page.click(".training-row summary")
    assert "编辑前图尚未通过人工审核" in page.inner_text("#training-results")
    assert page.locator("#training-download").is_disabled()
    page.screenshot(path=out / "needs-parent-review.png")
    page.keyboard.press("Escape")
    approve(page, 0, ids[0], ident)
    page.locator(".batch-included").nth(1).wait_for()
    page.click("[data-batch=export]")
    assert page.input_value("#training-scope") == "batch"
    assert page.locator("#training-scope").is_disabled()
    page.select_option("#training-purpose", "edit_pairs")
    with page.expect_response(lambda r: "/api/training/preflight" in r.url) as response:
        page.click("#training-check")
    resp = response.value
    after = resp.json()
    assert resp.ok and resp.request.post_data_json["case_ids"] == ids and after["accepted"] == 1
    page.locator(".training-row").first.wait_for()
    page.screenshot(path=out / "preflight.png")
    with page.expect_response(lambda r: "/api/training/jobs" in r.url and r.request.method == "POST") as job:
        page.click("#training-download")
    payload = job.value.request.post_data_json
    assert job.value.ok and payload["case_ids"] == ids and payload["require_approved"]
    assert payload["preflight_id"] == after["preflight_id"]
    page.locator("#training-current .tr-job[data-state=ready]").wait_for(timeout=30000)
    page.screenshot(path=out / "export.png")
    with page.expect_download() as download:
        page.locator("#training-current a[download]").first.click()
    with ZipFile(download.value.path()) as archive:
        assert archive.testzip() is None
        assert any(name.endswith("/annotations.json") for name in archive.namelist())
    page.reload()
    page.locator(".batch-review").first.wait_for()
    assert page.input_value("#batch-switcher") == ident
    page.click("[data-batch=new]")
    page.click("[data-source=existing]")
    page.locator(".batch-option input").first.check()
    page.fill("#batch-form [name=edit_1]", "Brighten the sky")
    page.click("#batch-preview")
    page.locator("#batch-start:enabled").wait_for()
    page.click("[data-source=file]")
    page.set_input_files("[name=upload]", {"name": "demo.csv", "mimeType": "text/csv",
                                            "buffer": b"title,prompt\nDemo,Foggy mountain pass\n"})
    page.click("#batch-preview")
    page.locator("#batch-start:enabled").wait_for()
    assert len(client.request("batches")["batches"]) == 1
    return {"draws": batch["draws"], "cases": ids, "preflight": resp.status,
            "pairs_before_parent_review": before["accepted"], "pairs_after_parent_review": after["accepted"],
            "approved_export": payload["require_approved"], "download_zip": "verified", "fixtures": dict(calls)}


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--browser", default="msedge")
    args.add_argument("--out", type=Path, default=Path("build/release-017/ui"))
    cfg = args.parse_args()
    cfg.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(channel=cfg.browser, headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 940})
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        folder = Path(tmp)
        with offline(folder) as calls, server(folder) as client:
            try:
                report = run(page, client, calls, cfg.out)
                assert not errors, errors
                (cfg.out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
                print(json.dumps(report))
            except Exception:
                page.screenshot(path=cfg.out / "failure.png")
                print(errors, page.locator("body").inner_text()[-1000:])
                raise
            finally:
                browser.close()


if __name__ == "__main__":
    main()
