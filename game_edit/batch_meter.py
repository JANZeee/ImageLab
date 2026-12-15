"""Offline cost projection and per-render provider receipts for image batches."""

import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime

from . import model_policy

LOG = logging.getLogger(__name__)
_target = ContextVar("batch_meter_target", default=None)


def init(db):
    """Called inside the queue's schema transaction, before workers start."""
    db.execute("""CREATE TABLE IF NOT EXISTS batch_usage (
        event TEXT PRIMARY KEY, render_id TEXT NOT NULL, kind TEXT NOT NULL,
        cost_nano INTEGER, total_tokens INTEGER, created INTEGER NOT NULL
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS batch_receipts ON batch_usage(render_id)")


@contextmanager
def track(queue, render_id):
    """Bind one render in the current worker. A nested untracked job must not leak charges."""
    valid = isinstance(render_id, str) and re.fullmatch("[0-9a-f]{32}", render_id)
    token = _target.set((queue, render_id) if valid else None)
    try:
        yield
    finally:
        _target.reset(token)


def record(event, kind, cost_nano, total_tokens, created):
    """Use the global usage event ID, without retaining model inputs or outputs."""
    target = _target.get()
    if target is None:
        return
    queue, render_id = target
    try:
        with queue.connect() as db:
            db.execute("""INSERT INTO batch_usage(event, render_id, kind, cost_nano, total_tokens, created)
                          VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(event) DO NOTHING""",
                       (event, render_id, kind, cost_nano, total_tokens, created))
    except Exception as exc:
        # Recording must never trigger a retry of inference or break the global ledger.
        LOG.warning("Batch usage unavailable (%s)", type(exc).__name__)


def quote(*, when=None):
    """Estimate one generation and one edit independently. All amounts are USD × 1e9.

    The token budgets describe a planning scenario, not an invoice. Both operations
    include a planning pass, two vision reads and one recheck. Use the price table
    selected by the live usage meter. Never infer pricing for a custom endpoint.
    """
    from . import api_usage

    when = when or datetime.now(UTC)
    models = {role: api_usage.public_model(model) for role, model in model_policy.agent_models().items()}
    assumptions = {
        "generation": dict(calls=1, text_input=1024, image_input=0, image_output=1536),
        "edit": dict(calls=1, text_input=1024, image_input=1536, image_output=1536),
        "planner": dict(calls=1, input=1536, output=512),
        "review": dict(calls=2, input=2560, output=768),
        "recheck": dict(calls=1, input=2048, output=512),
    }
    costs = {}
    for role, entry in assumptions.items():
        route = models[role]
        provider = model_policy.provider_for(route)
        model = route.split(":", 1)[-1]
        if "image_output" in entry:
            kind = "image"
            raw = {
                "input_tokens": entry["text_input"] + entry["image_input"],
                "output_tokens": entry["image_output"],
                "input_tokens_details": {"text_tokens": entry["text_input"], "image_tokens": entry["image_input"]},
                "candidatesTokensDetails": [{"modality": "IMAGE", "tokenCount": entry["image_output"]}],
            }
        else:
            kind = "vision"
            raw = {"input_tokens": entry["input"], "output_tokens": entry["output"]}
        unit = api_usage.measure(provider, model, kind, raw, when)["cost_nano"]
        costs[role] = None if unit is None else unit * entry["calls"]

    def estimate(role):
        parts = [costs[k] for k in (role, "planner", "review", "recheck")]
        return None if None in parts else sum(parts)

    return {
        "models": models, "priced_at": api_usage.AS_OF, "assumptions": assumptions,
        "role_nano": costs, "unpriced_roles": [role for role, value in costs.items() if value is None],
        "generate_nano": estimate("generation"), "edit_nano": estimate("edit"),
    }
