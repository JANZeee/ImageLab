import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit import local_scene as engine


class LocalSceneTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.dict(os.environ, {"RAZERIMAGELAB_SCENE_HOME": temp.name}))
        self.enterContext(patch.object(engine, "_supported", return_value=True))
        data = b"test-weights-123"
        digest = hashlib.sha256(data).hexdigest()
        runtime = self.root / ("sdcpp-" + engine.RUNTIME)
        runtime.mkdir()
        (runtime / "sd-cli.exe").write_bytes(data)
        self.weights = self.root / (engine.MODEL + ".gguf")
        self.weights.write_bytes(data)
        self.enterContext(patch.object(engine, "_runtime_files", return_value={"sd-cli.exe": digest}))
        self.enterContext(patch.object(engine, "MODEL_SHA", digest))

    def test_verified_cache_skips_network_and_rejects_replacement(self):
        self.assertTrue(engine.available())
        with patch.object(engine, "_download") as download:
            engine.prepare()
            download.assert_not_called()
        self.weights.write_bytes(b"corrupt")
        self.assertFalse(engine.available())

    def test_native_command_passes_exact_unicode_prompt_and_seed(self):
        prompt = '土路上的赛车 "paddock"'

        def native(argv, **options):
            self.assertNotIn(prompt, argv)
            self.assertEqual(Path(argv[argv.index("--prompt-file") + 1]).read_text(encoding="utf-8"), prompt)
            self.assertEqual(argv[argv.index("--negative-prompt") + 1], engine._SCENE_NEGATIVE)
            self.assertIn("color blocks", engine._SCENE_NEGATIVE)
            self.assertEqual(argv[argv.index("--steps") + 1], "20")
            self.assertEqual(argv[argv.index("--sampling-method") + 1], engine.SAMPLER)
            self.assertEqual(argv[argv.index("-s") + 1], "412")
            self.assertFalse(options.get("shell"))
            Image.new("RGB", (768, 512), "navy").save(argv[argv.index("-o") + 1])
            return subprocess.CompletedProcess(argv, 0)

        with patch.object(subprocess, "run", side_effect=native):
            output = engine.generate(prompt, seed=412)
        self.assertTrue(output.startswith(b"\x89PNG"))

    def test_deliberately_flat_styles_are_not_negated(self):
        def native(argv, **options):
            negative = argv[argv.index("--negative-prompt") + 1]
            self.assertTrue(negative)
            for term in ("flat", "abstract", "color blocks", "low detail"):
                self.assertNotIn(term, negative)
            Image.new("RGB", (768, 512), "teal").save(argv[argv.index("-o") + 1])
            return subprocess.CompletedProcess(argv, 0)

        with patch.object(subprocess, "run", side_effect=native) as run:
            for prompt in ("Minimalist flat color city", "ABSTRACT puzzle", "像素画风格的复古游戏"):
                engine.generate(prompt, seed=1612)
            self.assertEqual(run.call_count, 3)

    def test_failure_releases_slot_and_invalid_seed_does_not_launch(self):
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("sd-cli", 300)) as run:
            with self.assertRaises(ValueError):
                engine.generate("a race", seed=True)
            run.assert_not_called()
            with self.assertRaises(engine.LocalSceneError):
                engine.generate("a race", seed=2)
        self.assertTrue(engine._slot.acquire(blocking=False))
        engine._slot.release()
