#!/bin/bash
# A Finder double-click and a Terminal launch share the same entry point.
set -euo pipefail
cd -P -- "$(dirname -- "$0")"
if [[ "$(uname -s)" != Darwin ]]; then
    echo "This launcher is for macOS. On other platforms run uv run --extra ocr RAZERImageLab." >&2
    exit 1
fi
if (( $(sw_vers -productVersion | cut -d. -f1) < 14 )); then
    echo "ImageLab requires macOS 14 or later." >&2
    exit 1
fi
if [[ -d runtime ]]; then
    if [[ ! -x runtime/python/bin/python3.12 || ! -r runtime/architecture ]]; then
        echo "Incomplete runtime. Extract the complete ZIP using Archive Utility." >&2
        exit 1
    fi
    chip=x86_64
    if [[ "$(uname -m)" == arm64 || "$(sysctl -n hw.optional.arm64 2>/dev/null || true)" == 1 ]]; then
        chip=arm64
    fi
    if [[ "$(cat runtime/architecture)" != "$chip" ]]; then
        echo "Use the macOS $chip ZIP for this Mac." >&2
        exit 1
    fi
    exec "$PWD/runtime/python/bin/python3.12" -IB "$PWD/scripts/mac_entry.py" "$@"
fi
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
    echo "This is the source edition. Install uv (brew install uv), or use a portable Mac ZIP." >&2
    exit 1
fi
exec uv run --locked --extra ocr --python 3.12 python -IB "$PWD/scripts/mac_entry.py" "$@"
