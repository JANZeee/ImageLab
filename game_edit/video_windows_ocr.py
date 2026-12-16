"""A private, short-lived Windows OCR process for one video, including retries."""
import os
import queue
import subprocess
import tempfile
import threading
from contextlib import suppress
from pathlib import Path

from PIL import Image

from . import hud_ocr


def _receive(stream, responses):
    try:
        for line in stream:
            responses.put(line)
    finally:
        responses.put(b"")


class Reader:
    """The producer waits for each reply before replacing the lossless frame."""

    def __init__(self):
        self.process = None
        self.tmp = None
        self.disabled = os.environ.get("IMAGELAB_OCR_WORKER") == "0"
        self.responses = queue.Queue()

    def _start(self):
        shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        script = Path(hud_ocr.__file__).with_name("hud_ocr_words.ps1")
        self.process = subprocess.Popen(
            [str(shell), "-NoProfile", "-NonInteractive", "-File", str(script),
             "-ImagePath", str(self.frame), "-IncludeAngle", "-StreamFrames"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.reader = threading.Thread(target=_receive, args=(self.process.stdout, self.responses), daemon=True)
        self.reader.start()

    def read(self, image):
        if self.disabled:
            return hud_ocr._words(image, original_coords=True)
        try:
            if self.tmp is None:
                self.tmp = tempfile.TemporaryDirectory(prefix="imagelab-video-ocr-")
                self.frame = Path(self.tmp.name) / "input.bmp"
            scale = min(2., 3000 / max(image.size))
            size = tuple(max(1, round(n * scale)) for n in image.size)
            image.resize(size, Image.Resampling.LANCZOS).convert("RGB").save(self.frame)
            if self.process is None:
                self._start()
            self.process.stdin.write(b"read\n")
            self.process.stdin.flush()
            reply = self.responses.get(timeout=12)
            if not reply:
                raise OSError("Local OCR process stopped")
            return hud_ocr._project_words(reply, image, size, True)
        except (queue.Empty, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            # Retire the pipe first. A late result can never be used for the next frame.
            self.disabled = True
            self.close()
            return hud_ocr._words(image, original_coords=True)

    def close(self):
        if self.process is not None:
            process, self.process = self.process, None
            with suppress(OSError):
                process.stdin.close()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            self.reader.join(timeout=1)
            process.stdout.close()
        if self.tmp is not None:
            self.tmp.cleanup()
            self.tmp = None
