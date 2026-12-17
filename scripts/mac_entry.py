"""Run from the portable Python or the checkout's locked environment."""

import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main(argv):
    if (ROOT / "runtime/architecture").is_file():
        # Do not depend on a different system installation or Homebrew FFmpeg.
        binaries = ROOT / "runtime/python/lib/python3.12/site-packages/imageio_ffmpeg/binaries"
        ffmpeg, = binaries.glob("ffmpeg-*")
        os.environ.setdefault("IMAGEIO_FFMPEG_EXE", str(ffmpeg))
    if argv == ["--check"]:
        from scripts.check_mac import check
        return check()
    from game_edit.desktop import main as launch
    return launch(argv)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
