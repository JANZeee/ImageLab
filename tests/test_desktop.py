import errno
import json
import os
from argparse import Namespace
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from game_edit.catalog import Catalog
from game_edit.desktop import DEFAULT_WORKBENCH_PORT, launch_target, main, open_server, same_workbench, user_runs
from game_edit import workspace_id


class DesktopLaunchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.enterContext(patch.dict(os.environ, {"RAZERIMAGELAB_SETTINGS_DIR": str(self.path / "settings")}))
        self.catalog = Catalog(self.path, self.path / "runs")
        self.catalog.runs.mkdir()

    def test_deep_asset_paths_share_the_original_workspace_identity(self):
        from game_edit.images import publish_bytes

        self.assertEqual(workspace_id(self.catalog.runs), workspace_id(self.path / "runs"))
        folder = self.catalog.runs / ("a" * 80) / ("b" * 80) / ("c" * 70)
        folder.mkdir(parents=True)
        asset = folder / ("d" * 32 + ".png")
        publish_bytes(b"archived asset", asset)
        self.assertEqual(asset.read_bytes(), b"archived asset")
        # On Windows the temp root itself is not in extended-path form.
        asset.unlink()
        folder.rmdir()
        folder.parent.rmdir()
        folder.parent.parent.rmdir()

    def test_reopen_active_instance_using_validated_directory_identities(self):
        server, port = open_server(self.catalog, 0)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.assertEqual(open_server(self.catalog, None), (None, port))
        self.assertEqual(open_server(self.catalog, port), (None, port))
        self.assertFalse(same_workbench(port, "different", workspace_id(self.path)))
        # The launcher normally runs in a separate process with its own environment.
        with patch("game_edit.desktop.agent_models", return_value={"edit": "gemini-other-desktop-editor"}):
            self.assertFalse(same_workbench(port, workspace_id(self.catalog.runs), workspace_id(self.path)))
        other = Catalog(self.path / "other-dataset", self.catalog.runs)
        with self.assertRaisesRegex(OSError, "--port"):
            open_server(other, port)

    def test_default_port_precedes_historical_fallback_and_explicit_port_is_respected(self):
        busy = OSError(errno.EADDRINUSE, "occupied")
        chosen = Mock(server_port=8766)
        with (patch("game_edit.desktop.LabServer", side_effect=[busy, chosen]) as bind,
              patch("game_edit.desktop.same_workbench", return_value=False)):
            self.assertEqual(open_server(self.catalog, None), (chosen, 8766))
            self.assertEqual(bind.call_args_list, [call(DEFAULT_WORKBENCH_PORT, self.catalog), call(8766, self.catalog)])
        with patch("game_edit.desktop.LabServer", return_value=Mock(server_port=55441)) as bind:
            self.assertEqual(open_server(self.catalog, 55441)[1], 55441)
            bind.assert_called_once_with(55441, self.catalog)

    def test_user_data_override(self):
        with patch.dict(os.environ, {"RAZERIMAGELAB_DATA_DIR": str(self.path)}):
            self.assertEqual(user_runs(), self.path / "runs")

    def test_saved_workspace_is_shared_but_explicit_paths_and_test_runs_are_isolated(self):
        workspace = self.path / "primary"
        workspace.mkdir()
        (self.path / "pairs.json").write_text("{}")
        profile = self.path / "workbench.json"
        profile.write_text(json.dumps({"runs_dir": str(workspace), "dataset": str(self.path)}))
        args = Namespace(runs_dir=None, dataset=None, port=None)
        with (patch.dict(os.environ, {"RAZERIMAGELAB_DATA_DIR": "", "RAZERIMAGELAB_SETTINGS_DIR": ""}),
              patch("game_edit.desktop.user_runs", return_value=self.path / "runs")):
            self.assertEqual(launch_target(args), (self.path, workspace, DEFAULT_WORKBENCH_PORT))
            args.port = 0
            self.assertEqual(launch_target(args)[2], 0)
            workspace.rmdir()
            with self.assertRaisesRegex(ValueError, "Saved workspace unavailable"):
                launch_target(args)
            with patch.dict(os.environ, {"RAZERIMAGELAB_SETTINGS_DIR": str(self.path / "isolated")}):
                self.assertEqual(launch_target(args)[1], self.path / "runs")
            args.runs_dir = self.path / "other"
            self.assertEqual(launch_target(args)[1], args.runs_dir)

    def test_terminal_credential_setup_returns_without_launching_a_server(self):
        for code in (0, 1):
            with (self.subTest(code=code), patch("game_edit.gemini_credential.main", return_value=code) as setup,
                  patch("game_edit.desktop.open_server") as server):
                self.assertEqual(main(["--configure-gemini"]), code)
                setup.assert_called_once_with()
                server.assert_not_called()
