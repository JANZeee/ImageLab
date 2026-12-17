import os
import sys
from pathlib import Path


def select_video_helper():
    """Keep the portable app independent of machine-wide FFmpeg installations."""
    if sys.platform == "win32" and getattr(sys, "frozen", False) and not os.getenv("IMAGEIO_FFMPEG_EXE"):
        os.environ["IMAGEIO_FFMPEG_EXE"] = str(Path(sys._MEIPASS) / "ffmpeg" / "ffmpeg.exe")


def prepare_desktop():
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        # ONNX workers already run in parallel. Avoid reserving a second pool
        # of large BLAS buffers on every launch, including backup subprocesses.
        os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    select_video_helper()


if __name__ == "__main__":
    prepare_desktop()
    from game_edit.desktop import main

    raise SystemExit(main())
