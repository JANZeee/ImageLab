"""Launch the local RAZERImageLab workbench from source or a portable build."""

import argparse
import errno
import http.client
import json
import os
import sys
import tempfile
import webbrowser
from pathlib import Path

from . import PRODUCT_NAME, __version__, workspace_id
from . import harness_policy
from .agent_settings import runtime_snapshot
from .catalog import Catalog, default_dataset
from .hud_reader import HUD_LOCALIZATION_REVISION, HUD_READER_REVISION
from .lab import LabServer
from .model_policy import agent_models, model_profile
from .page_plan import VERSION as PAGE_PLAN_VERSION

DEFAULT_WORKBENCH_PORT = 8795


def user_runs() -> Path:
    override = os.getenv("RAZERIMAGELAB_DATA_DIR")
    if override:
        return Path(override).expanduser() / "runs"
    if sys.platform == "darwin":
        from .platform_paths import mac_runs_dir
        return mac_runs_dir()
    if os.name == "nt":
        base = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / PRODUCT_NAME / "runs"


def port_number(value):
    port = int(value)
    if not 0 <= port <= 65535:
        raise argparse.ArgumentTypeError("Choose a port between 0 and 65535.")
    return port


def launch_target(args):
    """Keep a local installation on its existing workspace, even after an upgrade."""
    if not (args.runs_dir or args.dataset or os.getenv("RAZERIMAGELAB_DATA_DIR")
            or os.getenv("RAZERIMAGELAB_SETTINGS_DIR")):
        profile = user_runs().parent / "workbench.json"
        if profile.is_file():
            config = json.loads(profile.read_text(encoding="utf-8-sig"))
            if not isinstance(config, dict) or not all(
                isinstance(config.get(k), str) for k in ("runs_dir", "dataset")
            ):
                raise ValueError(f"Invalid workspace configuration: {profile}")
            runs, dataset = Path(config["runs_dir"]), Path(config["dataset"])
            if not (runs.is_absolute() and dataset.is_absolute() and runs.is_dir()
                    and (dataset / "pairs.json").is_file()):
                raise ValueError(f"Saved workspace unavailable. Check {profile} before opening ImageLab.")
            return dataset, runs, DEFAULT_WORKBENCH_PORT if args.port is None else args.port
    return args.dataset or default_dataset(), args.runs_dir or user_runs(), args.port


def same_workbench(port, identity, dataset_id):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=0.6)
    try:
        connection.request("GET", "/api/health")
        response = connection.getresponse()
        if response.status != 200:
            return False
        body = json.loads(response.read(16385))
        with runtime_snapshot():
            matches = isinstance(body, dict) and all(body.get(key) == value for key, value in {
                "app": PRODUCT_NAME, "version": __version__, "status": "ok", "agent_policy": "multi-provider-v2",
                "model_profile": model_profile(), "agents": agent_models(),
                "workspace_id": identity, "dataset_id": dataset_id, "hud_digit_audit": True,
            }.items())
        if not matches:
            return False
        connection.request("GET", "/api/config")
        response = connection.getresponse()
        if response.status != 200:
            return False
        config = json.loads(response.read(65537))
        return (isinstance(config, dict) and config.get("training_export_available") is True
                and config.get("api_usage_available") is True
                and config.get("target_policy_available") is True
                and config.get("annotation_discovery_available") is True
                and config.get("hud_data_engine_available") is True
                and (config.get("scene_generation") or {}).get("enhanced_harness") is harness_policy.enabled()
                and (config.get("video_generation") or {}).get("annotations") is True
                and (config.get("video_generation") or {}).get("selective_analysis") is True
                and config.get("frame_annotations_available") is True
                and config.get("edit_frame_annotations_available") is True
                and config.get("word_box_verification_available") is True
                and config.get("cs2_page_audit_available") is True
                and config.get("cs2_feedback_available") is True
                and (config.get("scene_generation") or {}).get("plan_preview") is True
                and config.get("hud_reader_revision") == HUD_READER_REVISION
                and config.get("hud_localization_revision") == HUD_LOCALIZATION_REVISION
                and (config.get("scene_generation") or {}).get("page_plan_version") == PAGE_PLAN_VERSION
                and (config.get("scene_generation") or {}).get("people_planning") is True
                and (config.get("scene_generation") or {}).get("hud_planning") is True)
    except (ValueError, OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def open_server(catalog, requested_port):
    identity, dataset = workspace_id(catalog.runs), workspace_id(catalog.dataset)
    marker = catalog.runs / ".workbench-port"
    if requested_port is None:
        try:
            previous = port_number(marker.read_text(encoding="ascii").strip())
            if previous and same_workbench(previous, identity, dataset):
                return None, previous
        except (ValueError, OSError, argparse.ArgumentTypeError):
            pass
    ports = (DEFAULT_WORKBENCH_PORT, *range(8766, 8776)) if requested_port is None else (requested_port,)
    for port in ports:
        try:
            server = LabServer(port, catalog)
        except OSError as exc:
            if exc.errno not in (errno.EADDRINUSE, errno.EACCES):
                raise
            if same_workbench(port, identity, dataset):
                return None, port
            continue
        try:
            with tempfile.NamedTemporaryFile(dir=catalog.runs, mode="w", encoding="ascii", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(str(server.server_port))
            try:
                temporary.replace(marker)
            finally:
                temporary.unlink(missing_ok=True)
        except OSError:
            server.server_close()
            raise
        server.start_workers()
        return server, server.server_port
    raise OSError("Port unavailable. Use --port 0 to select a free local port.")


def main(argv=None):
    if sys.platform == "darwin":
        os.environ.setdefault("RAZERIMAGELAB_DEFAULT_OCR", "ppocr")
        if not os.getenv("SSL_CERT_FILE") and not os.getenv("SSL_CERT_DIR"):
            import ssl
            if not ssl.get_default_verify_paths().cafile:
                import certifi
                os.environ["SSL_CERT_FILE"] = certifi.where()
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["workspace"]:
        from .workspace_backup import main as workspace
        return workspace(argv[1:])
    parser = argparse.ArgumentParser(prog=PRODUCT_NAME, description="Open the local game image workbench.",
                                     epilog="Offline backups: use %(prog)s workspace --help.")
    parser.add_argument("--version", action="version", version=f"{PRODUCT_NAME} {__version__}")
    parser.add_argument("--port", type=port_number, help="Local port (0 for any free port).")
    parser.add_argument("--no-browser", action="store_true", help="Print the address without opening a tab.")
    parser.add_argument("--runs-dir", type=Path, help="Directory for edits, labels and work history.")
    parser.add_argument("--dataset", type=Path, help="Directory containing pairs.json.")
    parser.add_argument("--configure-gemini", action="store_true",
                        help="Store a Gemini key in macOS Keychain or Windows Credential Manager.")
    args = parser.parse_args(argv)
    if args.configure_gemini:
        from .gemini_credential import main as configure_gemini

        return configure_gemini()
    try:
        dataset, runs, requested_port = launch_target(args)
        catalog = Catalog(dataset, runs)
        catalog.entries()
        catalog.runs.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=catalog.runs):
            pass
        server, port = open_server(catalog, requested_port)
        url = f"http://127.0.0.1:{port}/"
        print(f"{PRODUCT_NAME} {__version__}  {url}", flush=True)
        try:
            if not args.no_browser:
                webbrowser.open(url)
            if server:
                print("Press Ctrl+C in this window to stop.", flush=True)
                server.serve_forever()
        finally:
            if server:
                server.server_close()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        print(f"{PRODUCT_NAME}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
