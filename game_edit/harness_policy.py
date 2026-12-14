"""Process-level rollback to the pre-checklist harness, without changing saved tasks."""
import os


def enabled():
    return os.getenv("IMAGELAB_HARNESS", "enhanced").strip().lower() not in {
        "legacy", "0", "off", "false"
    }
