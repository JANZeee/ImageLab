# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.65.3"]
# ///
"""Exercise a trusted Windows release ZIP in Edge, with a throwaway profile.

uv run --script scripts/smoke_windows_setup.py RELEASE.zip --screenshots screenshots
Add --download-models to install all four models in a disposable cache.
The API probe always runs against a local test server, including after restart.
"""

import argparse
import hashlib
import json
import os
import tempfile
import threading
import zipfile
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urljoin

from playwright.sync_api import expect, sync_playwright

from verify_windows import running_server


def system_env():
    # Edge needs the OS paths for its sandbox. Playwright creates a temporary browser profile.
    names = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE", "PROCESSOR_ARCHITECTURE",
             "NUMBER_OF_PROCESSORS", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "PROGRAMDATA",
             "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "PATH")
    return {name: os.environ[name] for name in names if name in os.environ}


def clean_env(root):
    # SETTINGS_DIR also disables fallback to the user's Windows Credential Manager.
    env = system_env()
    for key, folder in {"USERPROFILE": "user", "APPDATA": "user/roaming", "LOCALAPPDATA": "user/local",
                        "TEMP": "temp", "TMP": "temp", "RAZERIMAGELAB_DATA_DIR": "workspace",
                        "RAZERIMAGELAB_SETTINGS_DIR": "settings"}.items():
        (root / folder).mkdir(parents=True, exist_ok=True)
        env[key] = str(root / folder)
    env.update(PATH=str(Path(env["SYSTEMROOT"]) / "System32"), NO_PROXY="127.0.0.1,localhost")
    return env


@contextmanager
def provider():
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if (self.path != "/v1/chat/completions" or req.get("model") != "setup-vision"
                    or "data:image/" not in json.dumps(req["messages"])):
                self.send_error(400)
                return
            ok = self.headers.get("Authorization") == "Bearer local-test-only"
            calls.append(ok)
            if not ok:
                self.send_error(401)
                return
            payload = json.dumps({"choices": [{"message": {"content": '{"color":"red"}'},
                                               "finish_reason": "stop"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", calls
        finally:
            server.shutdown()
            worker.join()


@contextmanager
def workbench(browser, command, root, lang, expected):
    env = clean_env(root)
    with (root / "server.log").open("wb") as log, running_server(command, root, env, log) as (url, _):
        ctx = browser.new_context(viewport={"width": 1440, "height": 960}, service_workers="block")
        ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith(url + "/") else r.abort())
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(20000)
        try:
            if expected == "new":
                with page.expect_response(url + "/api/setup") as event:
                    page.goto(f"{url}/?lang={lang}")
                status = event.value.json()
            else:
                # Connected users can bypass the status request entirely at boot.
                page.goto(f"{url}/?lang={lang}")
                status = read(page, "setup")
            assert status["state"] == expected and status["auto_show"] == (expected == "new"), status
            expect(page.locator(".task-welcome")).to_be_visible()
            if expected == "new":
                expect(page.locator("#windows-setup")).to_be_visible()
            else:
                expect(page.locator("#windows-setup")).to_have_count(0)
            yield page
            assert not errors, errors
        finally:
            ctx.close()


def read(page, path):
    response = page.request.get(urljoin(page.url, "/api/" + path))
    assert response.ok, (path, response.status)
    return response.json()


def screen(page, folder, name):
    if folder:
        if page.locator("#api-key-entry").is_visible():
            expect(page.locator("#api-key-entry")).to_have_value("")
        page.screenshot(path=folder / f"{name}.png", animations="disabled")


def guide(page, lang, screenshots, download, installed=False):
    checks = page.locator('#setup-checks .setup-value[data-ok="true"]')
    expect(checks).to_have_count(4, timeout=30000)
    expect(checks.nth(1)).to_have_text("Bundled FFmpeg" if lang == "en" else "内置 FFmpeg")
    screen(page, screenshots, lang + "-1-system")
    page.locator("#setup-next").click()
    models = page.locator("#api-models")
    ready = models.locator('.setup-value[data-ok="true"]')
    expect(models.locator(".setup-row")).to_have_count(4)
    expect(ready).to_have_count(4 if installed else 0)
    if download:
        print("Installing models in temporary storage...", flush=True)
        models.locator('[data-model-action="install"]').click()
        models.locator('.setup-model-actions strong, .api-feedback[data-type="error"]').first.wait_for(
            timeout=30 * 60 * 1000)
        if models.locator('[data-type="error"]').count():
            raise RuntimeError(models.locator(".api-feedback").inner_text())
    if installed or download:
        expect(ready).to_have_count(4)
        rows = read(page, "settings/local-models")["models"]
        assert {row["id"] for row in rows if row["status"] == "ready"} == {
            "people", "ocr", "depth", "segmentation"}
    screen(page, screenshots, lang + "-2-models")
    page.locator("#setup-next").click()
    expect(page.locator("#api-key-entry")).to_have_value("")
    screen(page, screenshots, lang + "-3-api")
    message = "4 models ready" if installed or download else "deferred model install"
    print(f"PASS {lang} system, bundled FFmpeg, {message}", flush=True)


def probe(page, ok):
    page.locator("#api-smoke").click()
    state = "success" if ok else "error"
    expect(page.locator(f'#api-feedback[data-type="{state}"]')).to_be_visible()
    expect(page.locator("#setup-connection")).to_have_attribute("aria-busy", "false")
    connection = read(page, "settings")["connections"]["compatible"]
    assert connection["verified"] == connection["configured"] == ok
    if ok:
        expect(page.locator("#api-key-entry")).to_have_value("")
        assert connection["source"] == "workbench" and connection["probe_model"] == "setup-vision"


def finish(page, screenshots, lang, installed, connected=True):
    page.locator("#setup-next").click()
    rows = page.locator("#setup-body .setup-value")
    expect(rows).to_have_count(3)
    expect(rows.nth(1)).to_have_text("4 / 4" if installed else "0 / 4")
    expect(rows.last).to_have_attribute("data-ok", "true" if connected else "false")
    screen(page, screenshots, lang + "-4-summary")
    page.locator("#setup-next").click()
    expect(page.locator("#windows-setup")).to_be_hidden()
    assert read(page, "setup")["state"] == "completed"


def run(command, root, download, screenshots):
    with provider() as (base, calls), sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True, env=system_env(), timeout=20000)
        profile = root / "onboarding"
        with workbench(browser, command, profile, "en", "new") as page:
            assert not any(p["configured"] for p in read(page, "settings")["connections"].values())
            guide(page, "en", screenshots, download)
            page.select_option("#api-provider", "compatible")
            page.fill("#api-base", base)
            page.fill("#api-vision", "setup-vision")
            page.fill("#api-key-entry", "invalid-test-only")
            probe(page, False)
            assert calls == [False]
            page.fill("#api-key-entry", "local-test-only")
            probe(page, True)
            assert calls == [False, True]
            finish(page, screenshots, "en", download)
            print("PASS rejected key not saved, successful probe saved, setup completed", flush=True)

        with workbench(browser, command, profile, "zh-CN", "completed") as page:
            page.locator('.sidebar-settings[data-act="api-settings"]').click()
            expect(page.locator("#api-provider")).to_have_value("compatible")
            page.locator("#open-setup").click()
            guide(page, "zh", screenshots, False, installed=download)
            expect(page.locator("#api-base")).to_have_value(base)
            expect(page.locator("#api-vision")).to_have_value("setup-vision")
            probe(page, True)  # No re-entry. Reuse only the saved test credential.
            assert calls == [False, True, True]
            finish(page, screenshots, "zh", download)
            print("PASS restart, manual setup, saved connection reused", flush=True)

        with workbench(browser, command, root / "deferred", "en", "new") as page:
            expect(page.locator("#setup-next")).to_be_enabled(timeout=30000)
            page.locator("#setup-skip").click()
            expect(page.locator("#windows-setup")).to_be_hidden()
            assert read(page, "setup")["state"] == "skipped"
            with page.expect_response("**/api/setup") as event:
                page.reload()
            assert event.value.json()["auto_show"] is False
            expect(page.locator("#windows-setup")).to_have_count(0)
            page.locator('.sidebar-settings[data-act="api-settings"]').click()
            page.locator("#open-setup").click()
            guide(page, "en", None, False)
            finish(page, None, "en", False, connected=False)
            assert not any(p["configured"] for p in read(page, "settings")["connections"].values())
            assert calls == [False, True, True]
            print("PASS skipped wizard, manual offline setup without API or provider calls")
        browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Windows ZIP with adjacent .sha256 checksum")
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--download-models", action="store_true", help="Install models from the network")
    opts = parser.parse_args()
    archive = opts.archive.resolve()
    expected = archive.with_suffix(".sha256").read_text(encoding="utf-8-sig").split()[0]
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected.lower():
            raise ValueError("Windows ZIP checksum mismatch")
    if opts.screenshots:
        opts.screenshots.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ImageLab wizard ") as work:
        root = Path(work)
        with zipfile.ZipFile(archive) as release:
            release.extractall(root)
        exe = root / "RAZERImageLab/RAZERImageLab.exe"
        run([str(exe), "--no-browser"], root, opts.download_models, opts.screenshots)


if __name__ == "__main__":
    main()
