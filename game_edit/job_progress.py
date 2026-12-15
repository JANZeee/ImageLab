"""Cooperative checkpoints for a single image job and its concurrent branches."""

import threading
from contextlib import contextmanager
from contextvars import ContextVar, copy_context


class Cancelled(Exception):
    """The scheduler requested a stop before the next costly or publishing step."""


# Only a queued image producer installs this context. Synchronous callers,
# CLI edits and model adapters do not need to import the worker or HTTP server.
render_journal = ContextVar("render_journal", default=None)


class MissingModel(ValueError):
    """Failed before creating a provider receipt or submitting a draw."""


_observer = ContextVar("image_job_observer", default=None)


@contextmanager
def observe(callback):
    """The callback may raise Cancelled. All branches then stop at their next checkpoint."""
    lock = threading.Lock()
    current = None
    cancelled = False

    def notify(stage, done, total):
        nonlocal current, cancelled
        with lock:
            if cancelled:
                raise Cancelled()
            if stage is not None:
                current = (stage, done, total)
            if current is not None:
                try:
                    callback(*current)
                except Cancelled:
                    cancelled = True
                    raise

    token = _observer.set(notify)
    try:
        yield
    finally:
        _observer.reset(token)


def checkpoint(stage=None, done=None, total=None):
    """Without a new stage, just recheck cancellation at the last known progress."""
    notify = _observer.get()
    if notify is not None:
        notify(stage, done, total)


class Branches:
    """Count actual completions in a fan-out stage, reserving one step for publication."""

    def __init__(self, total):
        self.total = total
        self.done = 0
        self.active = []
        self.lock = threading.Lock()

    def run(self, stage, compute, *args):
        with self.lock:
            self.active.append(stage)
            checkpoint(stage, self.done, self.total)
        result = compute(*args)
        with self.lock:
            self.done += 1
            self.active.remove(stage)
            checkpoint(self.active[-1] if self.active else stage, self.done, self.total)
        return result

    def submit(self, pool, stage, compute, *args):
        return pool.submit(copy_context().run, self.run, stage, compute, *args)
