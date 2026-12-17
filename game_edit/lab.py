"""HTTP interface for the workspace-local experiment lab."""

import errno
import json
import logging
import mimetypes
import os
import re
import shutil
import socket
import sys
import threading
from functools import partial
from contextlib import ExitStack
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from . import (
    PRODUCT_NAME,
    __version__,
    agent_settings,
    hud_annotations,
    hud_reader,
    human_review,
    layout,
    render_jobs,
    scene_generation,
    tasks,
    video_generation,
    windows_setup,
    workspace_id,
)
from .case_review import check_case, public_reviews
from .catalog import Catalog, RevisionConflict, clean_text, digest
from .challenge import latest_challenge, run_challenge
from .experiment import get_experiment, list_experiments, run_experiment
from .gameplay_sources import supported_games
from .gemini import GeminiError, edit_image
from .grounding import STRATEGIES
from .images import as_png, compare_pixels, publish_bytes
from .job_progress import Cancelled, MissingModel, render_journal
from .workspace_lock import workspace_lock
from .model_policy import (
    agent_models,
    image_key,
    image_model,
    model_profile,
    provider_for,
    vision_model,
)
from .model_policy import gemini_key as api_key
from .people_annotations import annotate_people, detection_bundle, public_with_people
from .review import review_edit
from .workflow import EditTools, RunError, run_edit

STATIC = Path(__file__).with_name("static")
MAX_REQUEST = 23 * 1024 * 1024
MAX_SETTINGS_REQUEST = 16 * 1024
SETTINGS_WRITES = {"/api/settings/smoke", "/api/settings/models", "/api/settings/annotations",
                   "/api/settings/local-models", "/api/setup"}


def _reject_json_constant(value):
    raise ValueError(f"无效的 JSON 数值：{value}")


def fidelity_options(options):
    from .gameplay_sources import canonical_game

    if (not isinstance(options, dict) or "game" not in options
            or options.keys() - {"game", "repair"} or not isinstance(options["game"], str)
            or type(options.get("repair", True)) is not bool):
        raise ValueError("请选择用于实机校对的游戏和修正模式。")
    return {"game": canonical_game(options["game"]), "repair": options.get("repair", True)}


def benchmark(catalog: Catalog, strategy: str, split: str, **options) -> dict:
    with catalog.snapshot() as snapshot:
        return run_experiment(snapshot, catalog.runs, strategy, split, **options)


class EditAttemptClosed(RevisionConflict):
    """The prior attempt is no longer running and no image is available to recover."""


def gemini_edit(catalog: Catalog, payload: dict, *, recover_only=False) -> dict:
    key = image_key("edit", api_key)
    if not key and "request_id" not in payload:
        raise MissingModel("请在 API 与模型设置中配置图像和视觉模型。")
    if payload.get("provider", "gemini") not in ("gemini", provider_for(image_model("edit"))):
        raise ValueError("请选择已配置的图像编辑服务。")
    if payload.get("review", True) is not True:
        raise ValueError("Gemini 编辑需要成图审查。")
    model, reviewer = image_model("edit"), vision_model("review")
    tools = EditTools(model, partial(edit_image, api_key=key, model=model),
                      reviewer, partial(review_edit, api_key=key, model=reviewer))
    with_people = payload.get("annotate_people", False)
    if type(with_people) is not bool:
        raise ValueError("自动识别人物选项必须为布尔值。")
    intent = clean_text(payload.get("instruction"), "编辑指令")
    source = catalog.edit_source(payload)
    if "request_id" not in payload:
        if recover_only:
            raise render_jobs.Uncertain()
        return _new_edit(catalog, source, intent, with_people, tools)
    token = payload["request_id"]
    if not isinstance(token, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", token):
        raise ValueError("无效的编辑请求 ID。")
    signature = digest(json.dumps([source.origin.get("parent_case_id"), payload.get("frame", "before"),
                                   digest(source.pixels), intent, with_people], ensure_ascii=False).encode())
    folder = catalog.runs / "edit-requests"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (digest(token.encode()) + ".json")
    with layout._render_lock(path.with_suffix(".lock"), "此编辑正在处理，请稍后查看或重试。"):
        if path.exists():
            record = json.loads(path.read_bytes())
            if record["input_sha256"] != signature:
                raise RevisionConflict("此编辑请求 ID 已用于其他图像或指令。")
            cid = record["case_id"]
            if (catalog.imports / cid / "case.json").is_file():
                pair = catalog.get(cid)
                if digest(pair.asset("after").read_bytes()) != pair.data["after_sha256"]:
                    raise RevisionConflict("已保存的编辑图像与记录不一致。")
                case = public_reviews(catalog, public_with_people(catalog, pair))
                if with_people and "people_detection" not in case:
                    case["people_detection_error"] = "尚无已保存的人物检测结果。"
                return case
            run = catalog.runs / record["run_id"]
            if not (run / "edited.png").is_file():
                raise EditAttemptClosed("上次编辑没有可恢复的成图。再次提交会发起新的模型调用。")
            return _publish_edit(catalog, source, intent, with_people, run, record["model"], record["reviewer"], cid)
        if recover_only:
            raise render_jobs.Uncertain()
        if not key:
            raise MissingModel("请在 API 与模型设置中配置图像和视觉模型。")
        record = {"input_sha256": signature, "case_id": "local-" + uuid4().hex, "run_id": uuid4().hex,
                  "model": model, "reviewer": reviewer}
        publish_bytes(json.dumps(record).encode(), path)
        return _new_edit(catalog, source, intent, with_people, tools, record)


def _new_edit(catalog, source, intent, with_people, tools, record=None):
    from . import edit_guard
    options = {"run_id": record["run_id"]} if record else {}
    if region := edit_guard.saved_region(catalog, source, intent):
        options["protected_edit"] = region
    failure = None
    try:
        run, _ = run_edit(source.pixels, source.mime, intent, tools=tools, runs_dir=catalog.runs, **options)
    except RunError as exc:
        if record and isinstance(exc.__cause__, Cancelled):
            # Keep the paid pixels visible on the cancelled row. A later explicit
            # resume runs only the missing check and downstream annotation steps.
            return _publish_edit(catalog, source, intent, False, exc.run_dir, tools.editor_name,
                                 tools.reviewer_name, record["case_id"], "已取消后续审查。")
        if record and exc.stage == "edit" and not (exc.run_dir / "edited.png").is_file():
            reason = str(exc.__cause__) if isinstance(exc.__cause__, GeminiError) else "编辑中断，未取得可恢复的成图。"
            raise EditAttemptClosed(reason.rstrip("。 ") + "。再次提交会发起新的模型调用。") from exc
        if exc.stage != "review" or not isinstance(exc.__cause__, GeminiError):
            raise
        run, failure = exc.run_dir, str(exc.__cause__)
    return _publish_edit(catalog, source, intent, with_people, run, tools.editor_name, tools.reviewer_name,
                         record["case_id"] if record else None, failure)


def _publish_edit(catalog, source, intent, with_people, run, model, reviewer, case_id, failure=None):
    saved = json.loads((run / "run.json").read_bytes())
    output = (run / "edited.png").read_bytes()
    actual_sha = digest(output)
    if (saved.get("output_sha256", actual_sha) != actual_sha or saved["input_sha256"] != digest(source.pixels)
            or saved["intent"] != intent or saved["editor"] != model or saved["reviewer"] != reviewer):
        raise RevisionConflict("已保存的编辑图像与记录不一致。")
    pixels = saved.get("pixel_checks") or compare_pixels(source.pixels, output)
    if saved["stage"] != "completed":
        status = "error"
        annotations = {"objects": [], "source": "unlabeled"}
        report = {"status": status, "reasons": [failure or "已恢复成图，审查未完成，可在工作台重新核验。"],
                  "image_sha256": actual_sha, "pixel_checks": pixels}
    else:
        annotations = json.loads((run / "annotations.json").read_text(encoding="utf-8"))
        report = json.loads((run / "review.json").read_text(encoding="utf-8"))
        if annotations.get("image_sha256") != actual_sha or report.get("image_sha256") != actual_sha:
            raise RevisionConflict("标注或审查记录与已保存的成图不一致。")
        status = report["status"]
    objects = annotations["objects"]
    owners = {obj["owner_id"] for obj in objects if obj.get("owner_id")}
    case = catalog.save(
        as_png(source.pixels),
        output,
        {
            **source.origin,
            **({"acceptance_plan": saved["acceptance_plan"]} if saved.get("acceptance_plan") else {}),
            "title": intent[:80],
            "instruction": intent,
            "source": model,
            "editor_provider": provider_for(model),
            "source_kind": "model_edit",
            "run_id": run.name,
            "review_status": status,
            "semantic_review": {**report, "model": reviewer, "role": "review", "provider": provider_for(reviewer)},
            "review_reasons": report["reasons"],
            "pixel_checks": report["pixel_checks"],
            "annotation_source": annotations["source"],
            "has_object_reference": False,
            "target_ids": [obj["id"] for obj in objects if obj["id"] not in owners],
            "objects": objects,
        },
        allow_resize=True, case_id=case_id,
    )
    if with_people:
        if journal := render_journal.get():
            journal.progress("checking", case)
        # A detector failure can be retried against the saved image without another paid edit.
        try:
            return annotate_people(catalog, {"case_id": case["id"], "after_sha256": case["after_sha256"]})
        except (GeminiError, OSError, ValueError) as exc:
            case["people_detection_error"] = str(exc)
    return case


class LabServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    def __init__(self, port: int, catalog: Catalog):
        self.catalog = catalog
        self.health = {
            "app": PRODUCT_NAME,
            "agent_policy": "multi-provider-v2",
            "version": __version__,
            "status": "ok",
            "workspace_id": workspace_id(catalog.runs),
            "dataset_id": workspace_id(catalog.dataset),
            "hud_digit_audit": True,
        }
        self.bench_slot = threading.Lock()
        self.smoke_slot = threading.Lock()
        self.setup_slot = threading.Lock()
        self._workers = []
        self._workspace_access = ExitStack()
        try:
            self._workspace_access.enter_context(workspace_lock((catalog.root_catalog or catalog).runs, exclusive=False))
            super().__init__(("127.0.0.1", port), LabHandler)
        except BaseException:
            self._workspace_access.close()
            raise

    def start_workers(self):
        """Start dispatch only after a successful bind, once per server."""
        from . import frame_annotations, hud_digit_audit, perception, training_jobs, video_annotations

        if self._workers:
            return
        try:
            for service in (hud_digit_audit, frame_annotations, perception, video_generation,
                            video_annotations, render_jobs, training_jobs):
                self._workers.append(service.start_worker(self.catalog))
        except BaseException:
            self._stop_workers()
            raise

    start_digit_worker = start_workers  # Older desktop launchers use this name.

    def _stop_workers(self):
        while self._workers:
            self._workers.pop().set()

    def server_close(self):
        try:
            self._stop_workers()
        finally:
            super().server_close()
            self._workspace_access.close()

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class LabHandler(BaseHTTPRequestHandler):
    server: LabServer
    server_version = f"{PRODUCT_NAME}/{__version__}"
    timeout = 30

    def version_string(self):
        return self.server_version

    def log_request(self, code="-", size="-"):
        # Blind-review URLs contain seat tokens. Query strings can also include
        # user-supplied data, so neither belongs in a persistent server log.
        try:
            route = urlsplit(getattr(self, "path", "")).path
        except ValueError:
            route = "<invalid>"
        if route.startswith("/api/blind/"):
            route = "/api/blind/..."
        elif route.startswith("/api/settings/") and route not in SETTINGS_WRITES:
            route = "/api/settings/..."
        self.log_message("%s %s %s %s", getattr(self, "command", ""), route, code, size)

    def internal_error(self, exc):
        self.log_error("Workspace request failed (%s)", type(exc).__name__)
        if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
            return self.json({"error": "工作区存储空间不足。请释放空间后重新打开任务，查看已保存的版本。"}, HTTPStatus.INSUFFICIENT_STORAGE)
        self.json({"error": "工作区处理请求时出现错误。"}, 500)

    def send_bytes(self, body: bytes, kind: str, status: int = 200, *, revalidate=False, allow_origin=None, filename=None):
        tag = f'"{digest(body)}"' if revalidate else None
        if tag:
            for header in self.headers.get_all("If-None-Match", []):
                if any(value.strip().removeprefix("W/") in (tag, "*") for value in header.split(",")):
                    status = HTTPStatus.NOT_MODIFIED
                    break
        try:
            self.send_response(status)
            if status != HTTPStatus.NOT_MODIFIED:
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                if filename:
                    self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "private, no-cache" if tag else "no-store")
            if allow_origin:
                self.send_header("Access-Control-Allow-Origin", allow_origin)
                self.send_header("Vary", "Origin")
            if tag:
                self.send_header("ETag", tag)
            self.end_headers()
            if status != HTTPStatus.NOT_MODIFIED:
                self.wfile.write(body)
        except (ConnectionError, TimeoutError):
            # A closed browser tab has no client left to receive an error.
            self.close_connection = True

    def handle(self):
        try:
            super().handle()
        except (ConnectionError, TimeoutError):
            self.close_connection = True

    def published_frame(self, catalog, response, status=201):
        return self.json(queue_frame(catalog, response), status)

    def prepare_response(self, value, status):
        if (
            status < 300
            and ("case" in value or "cases" in value)
            and not self.path.startswith("/api/blind/")
        ):
            pack = parse_qs(urlsplit(self.path).query).get("pack", ["base"])[0]
            case = value.get("case")
            if isinstance(case, dict) and case.get("id") and not case.get("hud_readings_error"):
                catalog = self.server.catalog.select_pack(pack)
                value["case"] = hud_annotations.with_saved(catalog, case)
            if pack != "base":
                for case in value.get("cases", [value.get("case", {})]):
                    for field in (
                        "before_url",
                        "after_url",
                        "mask_url",
                        "asset_url",
                        "alpha_url",
                        "shadow_url",
                        "reference_url",
                        "selection_url",
                    ):
                        if case.get(field):
                            case[field] += "?pack=" + pack
        return value

    def json(self, value: dict, status: int = 200):
        self.prepare_response(value, status)
        body = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_bytes(body, "application/json; charset=utf-8", status)

    def local_host(self) -> bool:
        hosts = self.headers.get_all("Host", [])
        port = self.server.server_port
        return len(hosts) == 1 and hosts[0] in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def local_request(self) -> bool:
        if not self.local_host():
            return False
        origins = self.headers.get_all("Origin", [])
        return not origins or origins == ["http://" + self.headers["Host"]]

    def workbench_identity(self):
        # An older tab can compare deployment identities before it navigates.
        # Credentials and normal API requests stay on their own origin.
        if not self.local_host() or "Cookie" in self.headers or "Authorization" in self.headers:
            return self.json({"error": "仅支持不含凭据的本机识别请求。"}, 403)
        origins = self.headers.get_all("Origin", [])
        origin = origins[0] if origins else None
        if origins:
            match = re.fullmatch(r"http://(?:127\.0\.0\.1|localhost):([1-9][0-9]{0,4})", origin)
            if len(origins) != 1 or not match or int(match[1]) > 65535:
                return self.json({"error": "工作台只接受本机请求。"}, 403)
        public = {name: self.server.health[name] for name in ("app", "workspace_id", "dataset_id")}
        public["capabilities"] = ["api-settings"]
        self.send_bytes(json.dumps(public).encode(), "application/json; charset=utf-8", allow_origin=origin)

    def local_settings_request(self, *, writing=False):
        # Same-origin fetches on POST carry Origin. Allow local tools to read
        # public configuration, but browser requests from other sites are denied.
        site = self.headers.get_all("Sec-Fetch-Site", [])
        return (
            site in ([], ["same-origin"], ["none"])
            and (not writing or self.headers.get("Origin") is not None)
        )

    def settings(self, route, data=None):
        try:
            if route == "/api/settings":
                result = agent_settings.get_settings()
            elif route == "/api/setup" and data is None:
                result = windows_setup.status(self.server.catalog.runs)
            elif route in ("/api/setup", "/api/setup/check"):
                if not windows_setup.enabled():
                    return self.json({"error": "Windows setup is unavailable."}, 404)
                if route == "/api/setup":
                    result = windows_setup.save(data)
                else:
                    if not self.server.setup_slot.acquire(blocking=False):
                        return self.json({"error": "Environment check already in progress."}, 409)
                    try:
                        result = windows_setup.check(self.server.catalog.runs)
                    finally:
                        self.server.setup_slot.release()
            elif route == "/api/settings/local-models":
                from . import model_manager
                result = model_manager.snapshot() if data is None else model_manager.submit(data)
            elif route == "/api/settings/annotations":
                from . import annotation_policy
                result = annotation_policy.defaults() if data is None else annotation_policy.save_defaults(data)
            elif route == "/api/settings/smoke":
                if not self.server.smoke_slot.acquire(blocking=False):
                    return self.json({"error": "连接测试正在进行，请稍后重试。"}, 409)
                try:
                    result = agent_settings.smoke_settings(data)
                finally:
                    self.server.smoke_slot.release()
            else:
                result = agent_settings.save_models(data)
            return self.json(result)
        except (GeminiError, ValueError) as exc:
            message = str(exc)
            candidate = (data or {}).get("api_key")
            if isinstance(candidate, str) and candidate.strip() and candidate.strip() in message:
                message = "模型服务无法完成连接测试，请核对密钥后重试。"
            status = 400
            if isinstance(exc, agent_settings.SettingsConflict):
                status = 409
            elif isinstance(exc, GeminiError):
                status = HTTPStatus.BAD_GATEWAY
            return self.json({"error": message}, status)
        except OSError as exc:
            self.log_error("Settings storage failed (%s)", type(exc).__name__)
            return self.json({"error": "无法访问本机配置或凭据存储，请检查当前用户的存储权限和可用空间。"}, 500)

    def selected_catalog(self) -> tuple[str, Catalog]:
        query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        keys = query.get("pack", ["base"])
        if len(keys) != 1:
            raise ValueError("每次请选择一个数据包。")
        return keys[0], self.server.catalog.select_pack(keys[0])

    def do_GET(self):
        if self.path == "/api/workbench-identity":
            return self.workbench_identity()
        if not self.local_request():
            return self.json({"error": "工作台只接受本地请求。"}, 403)
        try:
            target = urlsplit(self.path)
            route = target.path
            if route == "/api/settings/usage":
                if not self.local_settings_request():
                    return self.json({"error": "工作台只接受同源本地请求。"}, 403)
                import sqlite3

                from . import api_usage
                params = parse_qs(target.query, keep_blank_values=True)
                if set(params) - {"period"} or len(params.get("period", [])) > 1:
                    return self.json({"error": "无效的统计周期。"}, 400)
                try:
                    return self.json(api_usage.summary(params.get("period", ["all"])[0]))
                except (OSError, sqlite3.Error):
                    return self.json({"error": "无法读取本机用量记录。"}, 500)
            if route in ("/api/settings", "/api/settings/annotations", "/api/settings/local-models",
                         "/api/setup", "/api/setup/check"):
                if not self.local_settings_request():
                    return self.json({"error": "工作台只接受同源本地请求。"}, 403)
                if target.query:
                    return self.json({"error": "请通过 JSON 请求体提交 API 设置。"}, 400)
                return self.settings(route)
            if route == "/api/health":
                from . import worker_health
                with agent_settings.runtime_snapshot():
                    return self.json({**self.server.health, "model_profile": model_profile(), "agents": agent_models(),
                                      "worker_health": worker_health.snapshot(self.server.catalog)})
            pack, catalog = self.selected_catalog()
            if route == "/api/batches" or route.startswith("/api/batches/"):
                if not self.local_settings_request():
                    return self.json({"error": "工作台只接受同源本地请求。"}, 403)
                from . import batch_jobs
                if route == "/api/batches":
                    return self.json({"batches": batch_jobs.list_batches(catalog)})
                if match := re.fullmatch(r"/api/batches/([a-f0-9]{32})", route):
                    return self.json(batch_jobs.detail(catalog, match[1]))
                raise KeyError(route)
            if route.startswith(("/api/training/jobs", "/api/training/releases")):
                if not self.local_settings_request():
                    return self.json({"error": "工作台只接受同源本地请求。"}, 403)
                from . import split_registry, training_jobs
                if route == "/api/training/releases":
                    return self.json(training_jobs.releases(catalog))
                if match := re.fullmatch(r"/api/training/releases/([1-9]\d{0,9})\.json", route):
                    from .training_release import json_bytes
                    data = split_registry.manifest(catalog, int(match[1]))
                    return self.send_bytes(json_bytes(data), "application/json", filename=f"release-{match[1]}.json")
                if match := re.fullmatch(r"/api/training/jobs/([a-f0-9]{64})", route):
                    return self.json(training_jobs.status(catalog, match[1]))
                if match := re.fullmatch(r"/api/training/jobs/([a-f0-9]{64})/([1-9]\d{0,7})\.zip", route):
                    handle, size, name = training_jobs.download(catalog, match[1], int(match[2]))
                    with handle:
                        self.send_response(200)
                        self.send_header("Content-Type", "application/zip")
                        self.send_header("Content-Length", str(size))
                        self.send_header("Content-Disposition", f'attachment; filename="{name}"')
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("X-Content-Type-Options", "nosniff")
                        self.end_headers()
                        try:
                            shutil.copyfileobj(handle, self.wfile, 1024 * 1024)
                        except (ConnectionError, TimeoutError):
                            self.close_connection = True
                        return
            if match := re.fullmatch(r"/api/perception/([\w-]+)/([a-f0-9]{64})(?:/([a-z.-]+))?", route):
                from . import perception
                cid, sha, name = match.groups()
                if not name:
                    return self.json(perception.status(catalog, cid, sha))
                body = perception.artifact(catalog, cid, sha, name)
                if name == "perception.zip":
                    return self.send_bytes(body, "application/zip", filename=cid + "-perception.zip")
                return self.send_bytes(body, "application/json" if name.endswith(".json") else "image/png", revalidate=True)
            if match := re.fullmatch(r"/api/game-memory/([a-z0-9-]+)(?:/([a-f0-9]{64})\.png)?", route):
                from . import game_memory
                game, sha = match.groups()
                if sha:
                    return self.send_bytes(game_memory.reference(catalog,game,sha),"image/png",revalidate=True)
                return self.json(game_memory.profile(catalog,game))
            if match := re.fullmatch(r"/api/videos/(task-[a-f0-9]{32})/(clip[.]mp4|preview[.]mp4|annotations[.]zip)", route):
                return video_generation.stream(self, catalog, match[1], match[2])
            if route == "/api/tasks":
                return self.json({"tasks": tasks.list_tasks(catalog)})
            if route.startswith("/api/jobs/"):
                if not self.local_settings_request():
                    return self.json({"error": "工作台只接受同源本地请求。"}, 403)
                if match := re.fullmatch(r"/api/jobs/images/([a-f0-9]{32})", route):
                    value = render_jobs.status(catalog, match[1])
                    if value.get("result"):
                        self.prepare_response(value["result"], 200)
                    return self.json(value)
                if match := re.fullmatch(r"/api/jobs/integrity/([A-Za-z0-9_-]{1,128})", route):
                    from . import dataset_integrity
                    return self.json(dataset_integrity.inspect_case(catalog, match[1]))
            if route == "/api/jobs":
                if not self.local_settings_request():
                    return self.json({"error": "工作台只接受同源本地请求。"}, 403)
                from . import job_center
                return self.json(job_center.overview(catalog))
            if match := re.fullmatch(r"/api/cs2-page-evidence/([\w-]+)/([a-f0-9]{64})/([a-f0-9]{64})\.png", route):
                from . import cs2_page_audit
                cid, frame, source = match.groups()
                pair = catalog.get(cid)
                receipt = cs2_page_audit.saved(catalog,pair.data)
                if (not receipt or receipt["image_sha256"] != frame
                        or (receipt.get("reference") or {}).get("sha256") != source):
                    raise FileNotFoundError("没有与此成图绑定的独立校对图。")
                raw = (catalog.runs / cs2_page_audit.VERSION / cid / frame / (source+".png")).read_bytes()
                if cs2_page_audit.digest(raw) != source:
                    raise ValueError("校对图摘要不符。")
                return self.send_bytes(raw,"image/png",revalidate=True)
            if match := re.fullmatch(r"/api/training/dense-preview/([\w-]+)/(depth|segmentation)/([a-f0-9]{64})\.png", route):
                from . import training_export
                return self.send_bytes(training_export.dense_preview(catalog, *match.groups()), "image/png", revalidate=True)
            if match := re.fullmatch(r"/api/tasks/(task-[a-f0-9]{32})", route):
                return self.json({"task": tasks.get(catalog, match[1])})
            if route == "/api/config":
                with agent_settings.runtime_snapshot():
                    enabled = bool(api_key())
                    return self.json(
                        {
                            "portable_build": bool(getattr(sys, "frozen", False)),
                            "windows_setup_available": windows_setup.enabled(),
                            "workspace_id": self.server.health["workspace_id"],
                            "dataset_id": self.server.health["dataset_id"],
                            "gemini_available": enabled,
                            "api_usage_available": True,
                            "video_generation": video_generation.config(),
                            "perception_available": True,
                            "model_profile": model_profile(),
                            "agents": agent_models(),
                            "object_diagnostics_available": True,
                            "case_recheck_available": enabled,
                            "pubg_validation_available": enabled,
                            "gameplay_fidelity_available": enabled,
                            "gameplay_fidelity_games": supported_games(),
                            "gemini_removal_available": enabled and bool(image_key("removal", api_key)),
                            "image_edit_available": enabled and bool(image_key("edit", api_key)),
                            "gemini_image_model": image_model("edit"),
                            "gemini_planner_model": vision_model("planner"),
                            "gemini_review_model": vision_model("review"),
                            "hud_readings_available": enabled,
                            "hud_glyphs_available": True,
                            "hud_digit_audit_available": True,
                            "hud_readings_model": vision_model("review"),
                            "hud_reader_revision": hud_reader.HUD_READER_REVISION,
                            "hud_localization_revision": hud_reader.HUD_LOCALIZATION_REVISION,
                            "people_detection_model": vision_model("review"),
                            "point_removal_model": vision_model("planner"),
                            "point_removal_available": enabled,
                            "scene_generation": scene_generation.config(),
                            "max_upload_bytes": 8 * 1024**2,
                            "pack": pack,
                            "screenshot_import_available": True,
                            "dataset_exchange_available": True,
                            "training_export_available": True,
                            "frame_annotations_available": True,
                            "target_policy_available": True,
                            "annotation_discovery_available": True,
                            "hud_data_engine_available": True,
                            "edit_frame_annotations_available": True,
                            "word_box_verification_available": True,
                            "cs2_page_audit_available": True,
                            "cs2_feedback_available": True,
                            "game_memory_available": True,
                            "packs": self.server.catalog.available_packs(),
                            "strategies": list(STRATEGIES),
                        }
                    )
            if route == "/api/cases":
                return self.json(
                    {
                        "version": 1,
                        "cases": [human_review.with_summary(catalog, hud_annotations.with_saved(
                            catalog, public_reviews(catalog, public_with_people(catalog, pair)), pair), pair)
                                  for pair in catalog.entries().values()],
                    }
                )
            if route == "/api/datasets/original.zip":
                from . import dataset_import
                return self.send_bytes(dataset_import.original(catalog),"application/zip", filename=pack+"-original.zip")
            if route in ("/api/frame-annotations", "/api/frame-annotations/export.zip"):
                from . import frame_annotations
                q = parse_qs(target.query)
                cid, sha = q.get("case_id", [""])[0], q.get("after_sha256", [""])[0]
                if route.endswith(".zip"):
                    blob = frame_annotations.export(catalog, cid, sha)
                    return self.send_bytes(blob, "application/zip", filename=cid+"-annotations.zip")
                return self.json(frame_annotations.workspace_report(catalog,cid,sha))
            if route == "/api/pixel-labels/export.zip":
                from . import pixel_labels
                q = parse_qs(target.query)
                cid, sha = q.get("case_id", [""])[0], q.get("after_sha256", [""])[0]
                return self.send_bytes(pixel_labels.export(catalog,cid,sha), "application/zip", filename=cid+"-hud.zip")
            if route == "/api/human-review/export.zip":
                from . import review_export
                query = parse_qs(target.query, keep_blank_values=True)
                if query.keys() - {"pack", "scope", "case_id", "format"} or any(len(items) != 1 for items in query.values()):
                    raise ValueError("审核导出参数无效。")
                params = {k: items[0] for k, items in query.items() if k != "pack"}
                archive, name = review_export.build(catalog, scope=params.get("scope", "case"),
                                                    case_id=params.get("case_id"), format=params.get("format", "yolo"))
                return self.send_bytes(archive, "application/zip", filename=name)
            if match := re.fullmatch(r"/api/human-review/([A-Za-z0-9_-]{1,128})", route):
                return self.json({"review": human_review.get_review(catalog, match[1])})
            if match := re.fullmatch(r"/api/pubg-validation/([A-Za-z0-9_-]{1,128})", route):
                from . import pubg_validation
                with agent_settings.runtime_snapshot():
                    return self.json({"report": pubg_validation.latest(catalog, match[1])})
            if match := re.fullmatch(r"/api/gameplay-fidelity/artifacts/([a-f0-9]{32})/(candidate\.png|source\.png|ref-[1-9]\.png)", route):
                from . import gameplay_fidelity

                return self.send_bytes(gameplay_fidelity.artifact(catalog, *match.groups()), "image/png", revalidate=True)
            if match := re.fullmatch(r"/api/gameplay-fidelity/([\w-]+)", route):
                from . import gameplay_fidelity

                return self.json({"report": gameplay_fidelity.latest(catalog, match[1])})
            if route == "/api/layouts":
                params = parse_qs(urlsplit(self.path).query)
                return self.json({"plans": layout.list_plans(catalog, params.get("case_id", [None])[0])})
            if match := re.fullmatch(r"/api/layouts/([0-9a-f]{32})(?:/(source|preview)\.png)?", route):
                folder, plan = layout.read_plan(catalog, match[1])
                if match[2]:
                    return self.send_bytes((folder / (match[2] + ".png")).read_bytes(), "image/png", revalidate=True)
                return self.json(plan)
            if route == "/api/experiments":
                return self.json({"runs": list_experiments(catalog.runs)})
            if route == "/api/challenges/latest":
                query = parse_qs(urlsplit(self.path).query)
                return self.json(
                    {
                        "challenge": latest_challenge(
                            catalog, query.get("comparison", ["v1-v2"])[0]
                        )
                    }
                )
            if match := re.fullmatch(r"/api/experiments/([\w-]+)", route):
                return self.json(get_experiment(catalog.runs, match[1]))
            if route.startswith("/api/blind/"):
                from . import blind

                return blind.handle(self, catalog, route)
            if match := re.fullmatch(r"/api/hud-plan/([\w-]+)", route):
                from . import pixel_labels
                cid = match[1]
                case = catalog.get(cid).data
                if not (case.get("generation") or case).get("hud_plan"):
                    raise FileNotFoundError
                result = pixel_labels.report(catalog, cid, case["after_sha256"])
                return self.json({"case_id": cid, "image_sha256": result["image_sha256"], "plan": result["hud_plan"]})
            if match := re.fullmatch(r"/api/annotations/hud/([\w-]+)", route):
                return self.json(hud_annotations.report_for(catalog, match[1]))
            if match := re.fullmatch(r"/api/hud-glyphs/inspections/([\w-]+)", route):
                from . import hud_glyph_inspection
                return self.json({"report": hud_glyph_inspection.latest(catalog, match[1])})
            if match := re.fullmatch(r"/api/hud-digits/audit/([\w-]+)", route):
                from . import hud_digit_audit
                return self.json({"report": hud_digit_audit.get(catalog, match[1], prefer_pending=True)})
            if match := re.fullmatch(r"/api/annotations/people/([\w-]+)(/preview\.png)?", route):
                bundle = detection_bundle(catalog, catalog.get(match[1]))
                if match[2]:
                    return self.send_bytes((bundle / "preview.png").read_bytes(), "image/png", revalidate=True)
                return self.json(json.loads((bundle / "annotations.json").read_bytes()))
            if match := re.fullmatch(
                r"/media/([\w-]+)/(before|after|mask|alpha|asset|shadow|reference|selection)", route
            ):
                path = catalog.media_path(match[1], match[2])
            elif route == "/":
                path = STATIC / "index.html"
            elif route == "/blind":
                path = STATIC / "blind.html"
            elif route in {
                "/static/styles.css",
                "/static/task-upload.webp",
                "/static/task-generate.webp",
                "/static/task-video.webp",
                "/static/app.js",
                "/static/favicon.svg",
                "/static/blind.js",
                "/static/blind.css",
                "/static/composite.js",
                "/static/intent.js",
                "/static/layout.js",
            }:
                path = STATIC / route.rsplit("/", 1)[1]
            else:
                return self.json({"error": "找不到资源。"}, 404)
            kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            self.send_bytes(path.read_bytes(), kind, revalidate=True)
        except (KeyError, FileNotFoundError):
            self.json({"error": "找不到资源。"}, 404)
        except RevisionConflict as exc:
            self.json({"error": str(exc)}, 409)
        except ValueError as exc:
            self.json({"error": str(exc)}, 400)
        except Exception as exc:
            self.internal_error(exc)

    def do_POST(self):
        if not self.local_request():
            return self.json({"error": "工作台只接受同源本地请求。"}, 403)
        dataset_zip = urlsplit(self.path).path == "/api/datasets/import"
        content_type = "application/zip" if dataset_zip else "application/json"
        if len(self.headers.get_all("Content-Type", [])) != 1 or self.headers.get_content_type() != content_type:
            return self.json({"error": f"需要 {content_type} 请求。"}, 415)
        try:
            target = urlsplit(self.path)
            route = target.path
            if route in ("/api/frame-annotations/policy", "/api/jobs/control",
                         "/api/batches", "/api/batches/preview", "/api/batches/control",
                         "/api/training/jobs", "/api/training/jobs/control") and not self.local_settings_request(writing=True):
                return self.json({"error": "工作台只接受同源本地请求。"}, 403)
            if route in SETTINGS_WRITES:
                if not self.local_settings_request(writing=True):
                    return self.json({"error": "请从本机工作台打开 API 设置后重试。"}, 403)
                if target.query:
                    return self.json({"error": "请通过 JSON 请求体提交 API 设置。"}, 400)
            if self.headers.get("Transfer-Encoding") is not None:
                return self.json({"error": "需要使用 Content-Length 发送 JSON。"}, 400)
            lengths = self.headers.get_all("Content-Length", [])
            if not lengths:
                return self.json({"error": "请求缺少 Content-Length。"}, 411)
            if len(lengths) != 1 or not re.fullmatch(r"[0-9]+", lengths[0]):
                return self.json({"error": "无效的 Content-Length。"}, 400)
            size = int(lengths[0])
            limit = 68 * 1024**2 if re.fullmatch(r"/api/layouts/[0-9a-f]{32}/render", route) else MAX_REQUEST
            if route in SETTINGS_WRITES:
                limit = MAX_SETTINGS_REQUEST
            if route.startswith("/api/batches"):
                limit = min(limit, 6 * 1024**2)
            if dataset_zip:
                from . import dataset_import
                limit = dataset_import.MAX_ARCHIVE
            if size > limit:
                return self.json({"error": "请求过大。"}, 413)
            if not size:
                return self.json({"error": "请求缺少 JSON 对象。"}, 400)
            try:
                raw = self.rfile.read(size)
            except TimeoutError:
                return self.json({"error": "读取请求超时。"}, 408)
            except ConnectionError:
                self.close_connection = True
                return
            if len(raw) != size:
                return self.json({"error": "请求内容不完整。"}, 400)
            if dataset_zip:
                _, catalog = self.selected_catalog()
                return self.json(dataset_import.load(catalog,raw),201)
            try:
                data = json.loads(raw, parse_constant=_reject_json_constant)
            except RecursionError:
                return self.json({"error": "JSON 嵌套过深。"}, 400)
            if not isinstance(data, dict):
                raise TypeError("需要 JSON 对象。")
            if "X-ImageLab-Queue" in self.headers:
                if not self.local_settings_request(writing=True):
                    return self.json({"error": "工作台只接受同源本地请求。"}, 403)
                if self.headers.get_all("X-ImageLab-Queue") != ["1"] or not render_jobs.supported(route):
                    raise ValueError("该操作不支持排队。")
                _, catalog = self.selected_catalog()
                return self.json(render_jobs.submit(catalog, route, data), 202)
            if route in SETTINGS_WRITES:
                return self.settings(route, data)
            with agent_settings.runtime_snapshot():
                return self.workspace_post(route, data)
        except (KeyError, FileNotFoundError):
            self.json({"error": "找不到案例或文件。"}, 404)
        except EditAttemptClosed as exc:
            self.json({"error": str(exc), "code": "edit_attempt_closed"}, 409)
        except RevisionConflict as exc:
            self.json({"error": str(exc)}, 409)
        except GeminiError as exc:
            self.json({"error": str(exc)}, HTTPStatus.BAD_GATEWAY)
        except (ValueError, TypeError) as exc:
            self.json({"error": str(exc)}, 400)
        except RunError as exc:
            self.json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
        except Exception as exc:
            self.internal_error(exc)

    def workspace_post(self, route, data):
        _, catalog = self.selected_catalog()
        if route in ("/api/batches", "/api/batches/preview", "/api/batches/control"):
            from . import batch_jobs
            if route.endswith("/preview"):
                return self.json(batch_jobs.preview(catalog, data))
            if route.endswith("/control"):
                return self.json(batch_jobs.control(catalog, data))
            return self.json(batch_jobs.create(catalog, data), 202)
        if route == "/api/jobs/control":
            from . import job_center
            return self.json(job_center.control(catalog, data))
        if route == "/api/videos/annotate":
            return self.json({"task": video_generation.annotate(catalog, data)}, 202)
        if route == "/api/videos":
            return self.json({"task": video_generation.submit(catalog, data)}, 202)
        if route == "/api/frame-annotations/policy":
            from . import frame_annotations
            return self.json(frame_annotations.apply_policy(catalog,data),202)
        if route == "/api/frame-annotations/retry":
            from . import frame_annotations, perception
            if set(data) != {"case_id", "after_sha256"}:
                raise ValueError("请提供案例与图像摘要。")
            cid, sha = data["case_id"], data["after_sha256"]
            current = frame_annotations.status(catalog, cid, sha)
            if current["status"] == "partial" and set(current.get("errors", {})) == {"discovery"}:
                # No geometry, HUD or dense inputs changed. Retry just this annotation lane.
                frame_annotations.enqueue(catalog, cid, sha, retry=True, retry_only=True)
                return self.json({"report": frame_annotations.status(catalog, cid, sha)})
            frame_annotations.enqueue(catalog, cid, sha, retry=True)
            reply = {"report": frame_annotations.status(catalog, cid, sha)}
            try:
                reply["perception"] = perception.enqueue(catalog, cid, sha, retry=True)
            except (ValueError, OSError, RuntimeError) as exc:
                self.log_error("Perception retry enqueue unavailable (%s)", type(exc).__name__)
            return self.json(reply)
        if route == "/api/training/dense-review":
            from . import training_export
            return self.json(training_export.save_dense_review(catalog, data))
        if route in ("/api/training/jobs", "/api/training/jobs/control"):
            from . import training_jobs
            if route.endswith("/control"):
                return self.json(training_jobs.control(catalog, data))
            return self.json(training_jobs.submit(catalog, data), 202)
        if route in {"/api/training/preflight", "/api/training/export"}:
            from . import training_export
            if route.endswith("/preflight"):
                return self.json(training_export.preflight(catalog, data))
            archive, name = training_export.build(catalog, data)
            return self.send_bytes(archive, "application/zip", filename=name)
        if route == "/api/perception":
            from . import perception
            return self.json(perception.enqueue(catalog, data.get("case_id"), data.get("after_sha256"), retry=True))
        if route == "/api/game-memory/learn":
            from . import game_memory, gameplay_sources
            if "game" not in data or data.keys() - {"game","case_id"} or ("case_id" in data and not isinstance(data["case_id"],str)):
                raise ValueError("请指定要学习的游戏和可选的来源案例。")
            try:
                return self.json(game_memory.learn(catalog,data["game"],data.get("case_id")))
            except gameplay_sources.GameplaySourceError as exc:
                raise ValueError("未取得可校验的实机参考图，可稍后重试。") from exc
        if route == "/api/game-memory/enable":
            from . import game_memory
            if not {"game","sha256","enabled"} <= data.keys() <= {"game","sha256","enabled","kind"}:
                raise ValueError("请指定游戏、参考图摘要和启用状态。")
            return self.json(game_memory.enable(catalog,data["game"],data["sha256"],data["enabled"],data.get("kind","observation")))
        if route == "/api/game-memory/check":
            from . import game_memory
            if set(data)!={"game","case_id","after_sha256"}:
                raise ValueError("请指定已复读的成图和游戏。")
            return self.json(game_memory.remember_check(catalog,data["game"],data["case_id"],data["after_sha256"]))
        if route == "/api/pixel-labels":
            from . import pixel_labels
            if set(data)!={"case_id","after_sha256"}:
                raise ValueError("需要成图 ID 和摘要。")
            return self.json({"report":pixel_labels.report(catalog,data["case_id"],data["after_sha256"],read_pixels=True)})
        if route == "/api/pubg-validation":
            from . import pubg_validation
            return self.json({"report": pubg_validation.run(catalog, data)})
        if route == "/api/human-review":
            return self.json({"review": human_review.save_review(catalog, data)})
        if route == "/api/hud-glyphs/inspect":
            from . import hud_glyph_inspection
            return self.json({"report": hud_glyph_inspection.inspect(catalog, data)})
        if route == "/api/hud-digits/audit":
            from . import hud_digit_audit, job_scheduler
            if set(data) != {"case_id", "after_sha256"} or not all(isinstance(v, str) for v in data.values()):
                raise ValueError("请指定需要检查的成图及其摘要。")
            result = hud_digit_audit.run(catalog, data["case_id"], data["after_sha256"], retry=True)
            job_scheduler.record_digit_retry(catalog, result)
            return self.json({"report": result})
        if render_jobs.supported(route):
            return self.published_frame(catalog, process_image(catalog, route, data))
        if route == "/api/generations/plan-preview":
            return self.json(scene_generation.plan_preview(catalog, data))
        if route == "/api/generations/reference-preview":
            return self.json(scene_generation.reference_preview(catalog, data))
        if route == "/api/reviews/cs2-page":
            from . import cs2_page_audit
            if set(data) != {"case_id","after_sha256"}:
                raise ValueError("请指定 CS2 案例和图像摘要。")
            report = cs2_page_audit.run(catalog, data["case_id"], data["after_sha256"])
            return self.json({"case":public_reviews(catalog,catalog.get(data["case_id"]).public()),"report":report})
        if route == "/api/reviews/cs2-feedback":
            from . import cs2_feedback
            if set(data) != {"case_id", "after_sha256"}:
                raise ValueError("请指定需要修复的 CS2 案例和成图摘要。")
            result = cs2_feedback.execute(catalog, data["case_id"], data["after_sha256"])
            result["case"] = public_reviews(catalog, result["case"])
            if result["case"]["id"] != data["case_id"]:
                return self.published_frame(catalog, result, 200)
            return self.json(result)
        if route == "/api/tasks":
            return self.json({"task": tasks.create(catalog, data)}, 201)
        if "task_id" in data and route not in {"/api/generations", "/api/screenshots"}:
            raise ValueError("请使用来源案例在任务内继续编辑。")
        if route == "/api/gameplay-fidelity":
            from . import gameplay_fidelity

            if not {"case_id", "after_sha256"} <= data.keys() or data.keys() - {"case_id", "after_sha256", "game", "repair"}:
                raise ValueError("请指定成图、摘要和实机校对选项。")
            options = fidelity_options({k: data[k] for k in ("game", "repair") if k in data})
            result = gameplay_fidelity.run(catalog, {**data, **options})
            chosen = result["case"]
            if chosen["id"] != data["case_id"]:
                chosen = hud_annotations.read_visible(catalog, chosen)
            result["case"] = public_reviews(catalog, chosen)
            if chosen["id"] != data["case_id"]:
                return self.published_frame(catalog, result, 200)
            return self.json(result)
        if route == "/api/reviews/recheck":
            pair = catalog.get(data.get("case_id"))
            case = pair.public()
            if not data.get("after_sha256") or data["after_sha256"] != case.get("after_sha256"):
                raise RevisionConflict("成图已更新，请刷新再复查。")
            checked = check_case(catalog, case, "recheck", retry=True)
            if case.get("generation", {}).get("page_plan", {}).get("page_type") == "results":
                from . import page_image_review
                try:
                    page_image_review.inspect(catalog, case["id"], case["after_sha256"])
                except (GeminiError, ValueError, OSError) as exc:
                    self.log_error("Results-page pixel inspection unavailable (%s)", type(exc).__name__)
                    checked["page_pixel_review_status"] = "unavailable"
                else:
                    checked = public_reviews(catalog, case)
            return self.json({"case": checked})
        if route == "/api/reviews/page-pixels":
            from . import page_image_review

            if (not {"case_id", "after_sha256"} <= data.keys() or data.keys() - {"case_id", "after_sha256", "repair"}
                    or type(data.get("repair", False)) is not bool):
                raise ValueError("请指定需要审查的案例、成图摘要及可选的单次修复开关。")
            report = page_image_review.inspect(catalog, data["case_id"], data["after_sha256"])
            case = catalog.get(data["case_id"]).public()
            if not data.get("repair") or not report["issues"]:
                return self.json({"case":case, "report":report})
            case = page_image_review.repair_once(catalog, data["case_id"], data["after_sha256"], report)
            case = hud_annotations.read_visible(catalog, check_case(catalog, case, "recheck"))
            return self.published_frame(catalog, {"case":case, "report":report}, 200)
        if route in {"/api/objects/diagnose", "/api/objects/repair"}:
            from .object_workbench import run_diagnostics

            result = run_diagnostics(catalog, data, repair=route.endswith("/repair"))
            if result.get("case"):
                checked = check_case(catalog, result["case"], "recheck")
                result["case"] = hud_annotations.read_visible(catalog, checked)
                return self.published_frame(catalog, result)
            return self.json(result)
        if route == "/api/layouts/propose":
            return self.json({"proposal": layout.propose(catalog, data)})
        if route == "/api/layouts":
            return self.json({"plan": layout.freeze(catalog, data)}, 201)
        if route.startswith("/api/blind/"):
            from . import blind

            return blind.handle(self, catalog, route, data)
        if route == "/api/edits/remove/propose":
            from .point_removal import propose

            return self.json({"proposal": propose(catalog, data)})
        if route == "/api/edits/composite/plan":
            from .composite import plan_composite

            return self.json({"plan": plan_composite(data)})
        if route in {"/api/experiments", "/api/challenges"}:
            if not self.server.bench_slot.acquire(blocking=False):
                return self.json({"error": "有实验正在进行，请稍后重试。"}, 409)
            try:
                if route == "/api/challenges":
                    _, result = run_challenge(
                        catalog,
                        data.get("split", "test"),
                        data.get("comparison", "v1-v2"),
                    )
                    return self.json({"challenge": result}, 201)
                result = benchmark(
                    catalog,
                    data.get("strategy", "components"),
                    data.get("split", "dev"),
                    params_override=data.get("params"),
                )
            finally:
                self.server.bench_slot.release()
            return self.json(result, 201)
        handlers = {
            "/api/annotations": catalog.annotate,
            "/api/annotations/hud": partial(hud_annotations.annotate, catalog),
            "/api/annotations/people": partial(annotate_people, catalog),
        }
        if route not in handlers:
            return self.json({"error": "找不到操作。"}, 404)
        response = {"case": handlers[route](data)}
        if route == "/api/annotations/hud":
            return self.published_frame(catalog, response, 200)
        return self.json(response, 201)


def queue_frame(catalog, response):
    """Queue annotations against the final image selected by a workbench write."""
    from . import frame_annotations, job_scheduler, perception
    case = response["case"]
    if not (case.get("id") and case.get("after_sha256")):
        return response
    request = job_scheduler.remember_selection(catalog, case["id"], case["after_sha256"])
    try:
        frame_annotations.enqueue(catalog, case["id"], case["after_sha256"])
    except (ValueError, OSError, RuntimeError) as exc:
        logging.getLogger(__name__).warning("Automatic annotation enqueue unavailable (%s)", type(exc).__name__)
        case["frame_annotations_error"] = "图像已保存，暂时无法开始自动标注。"
    try:
        response["perception"] = perception.enqueue(catalog, case["id"], case["after_sha256"])
    except (ValueError, OSError, RuntimeError) as exc:
        logging.getLogger(__name__).warning("Automatic perception enqueue unavailable (%s)", type(exc).__name__)
        case["perception_error"] = "图像已保存，暂时无法开始感知标注。"
    if request and not (case.get("frame_annotations_error") or case.get("perception_error")):
        job_scheduler.acknowledge(request)
    return response


def _direct(name, fn, *args, **kwargs):
    return fn(*args, **kwargs)


def process_image(catalog, route, data, step=_direct):
    """One image path for synchronous callers and durable workbench requests."""
    from .annotation_policy import source_request

    request = source_request(route, data)
    if request is not None:
        # Keep detection instructions out of the image prompt and all generation planning.
        data = {key: value for key, value in data.items() if key != "annotation_request"}
    options = {"annotation_request": request} if request and request["mode"] != "preset" else {}
    if "task_id" in data and route not in {"/api/generations", "/api/screenshots"}:
        raise ValueError("请使用来源案例在任务内继续编辑。")
    if route == "/api/edits/hud-glyphs":
        from . import hud_glyph_edit, hud_glyph_inspection
        recheck = data.pop("recheck", False)
        if type(recheck) is not bool:
            raise ValueError("保存后复核需要布尔值。")

        def repair():
            hud_glyph_inspection.validate_binding(catalog, data)
            return hud_glyph_edit.repair(catalog, data)

        child = step("draw", repair)
        result = {"case": step("hud", hud_annotations.read_visible, catalog, child)}
        if recheck:
            try:
                result["report"] = step("glyphs", hud_glyph_inspection.inspect, catalog, {
                    "case_id": child["id"], "after_sha256": child["after_sha256"],
                    "regions": [{"id": r["id"], "bbox_xyxy": r["bbox_xyxy"], "expected_text": r["text"]}
                                for r in child["hud_glyph_edit"]["regions"]]})
            except (GeminiError, ValueError, OSError, RevisionConflict) as exc:
                logging.getLogger(__name__).warning("HUD glyph readback unavailable (%s)", type(exc).__name__)
                result["recheck_error"] = "修正版已保存，字符盲读未完成，可在新版本重新校对。"
        return result
    if match := re.fullmatch(r"/api/layouts/([0-9a-f]{32})/render", route):
        case = step("draw", layout.execute, catalog, match[1], data,
                    api_key=image_key("edit", api_key), model=image_model("edit"))
        if case.get("editor_provider") in ("gemini", "openai", "compatible"):
            case = step("review", check_case, catalog, case, "review")
        return {"case": step("hud", hud_annotations.read_visible, catalog, case)}
    if route == "/api/edits/composite":
        from .composite import compose_asset
        case = step("draw", compose_asset, catalog, data)
        return {"case": step("hud", hud_annotations.read_visible, catalog, case)}
    if route == "/api/edits/remove":
        from .removal import remove_object
        if data.get("reuse_draw") is True or data.get("provider") == "restore_source":
            case = step("draw", remove_object, catalog, data)
        else:
            case = step("draw", remove_object, catalog, data, api_key=image_key("removal", api_key),
                        model=image_model("removal"))
            case = step("review", check_case, catalog, case, "recheck")
        return {"case": step("hud", hud_annotations.read_visible, catalog, case)}
    if route in {"/api/edits/intent", "/api/edits/intent/gemini"}:
        from .gemini_plan import infer_bar_plan
        from .intent import edit_intent
        planner = infer_bar_plan if route.endswith("/gemini") else None
        case = step("draw", edit_intent, catalog, data, planner=planner)
        return {"case": step("hud", hud_annotations.read_visible, catalog, case)}

    handlers = {
        "/api/generations": partial(scene_generation.generate, catalog),
        "/api/screenshots": catalog.import_screenshot,
        "/api/pairs": catalog.import_pair,
        "/api/edits/hud": catalog.hud_edit,
        "/api/edits/gemini": partial(gemini_edit, catalog),
    }
    fidelity = None
    validate_pubg = False
    feedback_enabled = False
    if route == "/api/generations":
        feedback_enabled = data.pop("cs2_feedback", False)
        if type(feedback_enabled) is not bool or (feedback_enabled and data.get("reference_policy") != "auto"):
            raise ValueError("CS2 生成后反馈修复需要选用自动参考。")
        validate_pubg = data.pop("pubg_validation", False)
        if type(validate_pubg) is not bool:
            raise ValueError("PUBG 专项验证开关必须为布尔值。")
    if route == "/api/generations" and "fidelity" in data:
        # Validate before buying the first draw. Review settings are independent
        # of the generation receipt so a retry can use the saved original.
        fidelity = fidelity_options(data.pop("fidelity"))
    if route == "/api/generations":
        data = scene_generation.reference_options(data)
    task_id = data.get("task_id")
    if "task_id" in data:
        data.pop("task_id")
        case = step("draw", tasks.start, catalog, task_id, route, data, handlers[route], **options)
    else:
        case = step("draw", handlers[route], data, **options)
    if route == "/api/generations" and case["generation"]["provider"] in ("gemini", "openai", "compatible"):
        # A receipt identifies the first draw and its first review. Model
        # changes apply to a new request or the explicit recheck route.
        case = public_reviews(catalog, case)
        if not (data.get("request_id") and case.get("semantic_review")):
            case = step("review", check_case, catalog, case, "review")
    if (route == "/api/edits/gemini" and case.get("review_status") == "error"
            and (journal := render_journal.get()) and journal.row["attempts"]):
        case = step("review", check_case, catalog, case, "recheck")
    cs2_auto = (route == "/api/generations" and data.get("reference_policy") == "auto"
                and case.get("generation",{}).get("page_plan",{}).get("game") == "cs2"
                and case["generation"]["page_plan"].get("page_subtype"))
    report = None
    if cs2_auto and fidelity and fidelity.get("game") == "cs2":
        # Interface-aware audit below uses only the matching held-out page and never spends a draw.
        fidelity = None
    if fidelity:
        from . import gameplay_fidelity

        try:
            result = step("fidelity", gameplay_fidelity.run, catalog, {"case_id": case["id"], "after_sha256": case["after_sha256"], **fidelity})
        except (ValueError, OSError, RuntimeError) as exc:
            # The image is already published. An interrupted audit must never
            # send the client back through its paid generation retry path.
            logging.getLogger(__name__).warning("Post-generation gameplay review unavailable (%s)", type(exc).__name__)
            report = {"game": fidelity["game"], "case_id": case["id"], "source_sha256": case["after_sha256"],
                      "selected_case_id": case["id"], "status": "error",
                      "error": "原始成图已保存。请在成图中查看校对状态，或单独运行实机校对。"}
        else:
            report = result["report"]
            if result["case"]["id"] != case["id"]:
                case = result["case"]
    if route in ("/api/generations", "/api/edits/gemini", "/api/edits/hud"):
        case = step("hud", hud_annotations.read_visible, catalog, case)
    if cs2_auto:
        from . import cs2_page_audit
        try:
            case["cs2_page_audit"] = step("page", cs2_page_audit.run, catalog,case["id"],case["after_sha256"])
            if case["cs2_page_audit"]["status"]!="passed" and case.get("review_status")=="pass":
                case["review_status"]="needs_review"
        except (ValueError, RuntimeError, OSError) as exc:
            logging.getLogger(__name__).warning("CS2 page audit unavailable (%s)",type(exc).__name__)
            case["cs2_page_audit_error"]="图像已保存，可在质量复核中重试 CS2 页面校对。"
        if feedback_enabled:
            from . import cs2_feedback
            if case["generation"]["page_plan"]["page_subtype"] in cs2_feedback.PAGES:
                try:
                    feedback = step("feedback", cs2_feedback.execute, catalog, case["id"], case["after_sha256"])
                    case = public_reviews(catalog, feedback["case"])
                except (ValueError, RuntimeError, OSError, FileNotFoundError) as exc:
                    logging.getLogger(__name__).warning("CS2 feedback unavailable (%s)", type(exc).__name__)
                    case["cs2_feedback_error"] = "成图已保存，反馈修复尚未完成。请在质量复核中查看或继续。"
    if route in ("/api/generations","/api/edits/gemini"):
        from . import pixel_labels
        try:
            step("anchors", pixel_labels.anchored, catalog,case,read_pixels=True)
        except (ValueError, OSError, RuntimeError) as exc:
            logging.getLogger(__name__).warning("Anchored HUD reading unavailable (%s)",type(exc).__name__)
            case["pixel_label_status"]="pending"
    response = {"case": case}
    if validate_pubg:
        from . import pubg_validation
        try:
            response["pubg_validation_report"] = step("validation", pubg_validation.run, catalog, {
                "case_id": case["id"], "after_sha256": case["after_sha256"]})
        except (ValueError, OSError, RuntimeError) as exc:
            # Generation has already committed. A failed audit can be retried on the saved frame.
            logging.getLogger(__name__).warning("PUBG validation unavailable (%s)", type(exc).__name__)
            response["pubg_validation_error"] = "成图已保存，可从工作台单独重试 PUBG 专项验证。"
    if report is not None:
        response["report"] = report
    if task_id is not None:
        response["task"] = tasks.get(catalog, task_id)
    return response


def serve(port: int, catalog: Catalog):
    catalog.entries()
    with LabServer(port, catalog) as httpd:
        httpd.start_workers()
        print(f"{PRODUCT_NAME} 已启动：http://127.0.0.1:{httpd.server_port}/", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
