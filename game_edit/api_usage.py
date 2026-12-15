"""Local metering of inference responses. No prompts, keys, URLs or response bodies."""
import hashlib
import logging
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from . import batch_meter, settings_store

AS_OF = "2026-12-14"
SOURCES = {
    "gemini": "https://ai.google.dev/gemini-api/docs/pricing",
    "openai": "https://developers.openai.com/api/docs/pricing",
    "deepseek": "https://api-docs.deepseek.com/quick_start/pricing/",
}
# USD per million tokens: input, output (incl. thinking), cache read, media output, image input.
GOOGLE = {
    "gemini-4-carbon": (4, 20, .2),
    "gemini-4-argon": (4, 20, .2),
    "gemini-3.6-flash": (.75, 3.75, .075),
    "gemini-3-flash-preview": (.50, 3, .05),
    "gemini-3.1-pro-preview": (2, 12, .20),
    "gemini-3.5-flash-lite": (.30, 2.5, .03),
    "gemini-3.1-flash-lite": (.25, 1.50, .025),
    "gemini-nano-banana-3": (1.50, 7.50, None, 30),
    "gemini-nano-banana-2.1": (1.50, 7.50, None, 30),
    "gemini-3.1-flash-image": (.50, 3, None, 60),
    "gemini-3.1-flash-lite-image": (.25, 1.50, None, 30),
    "gemini-3-pro-image": (2, 12, None, 120),
    "gemini-2.5-flash-image": (.30, 2.50, None, 30),
    "gemini-omni-1.2-flash": (1.50, 9, None, 12),
}
OPENAI = {
    "gpt-4.1": (2, 8, .5), "gpt-4.1-mini": (.40, 1.60, .10),
    "gpt-4o": (2.50, 10, 1.25), "gpt-4o-mini": (.15, .60, .075),
    "gpt-4.1-nano": (.10, .40, .025), "gpt-5": (1.25, 10, .125),
    "gpt-5-mini": (.25, 2, .025), "gpt-5-nano": (.05, .40, .005),
    "gpt-5.1": (1.25, 10, .125), "gpt-5.2": (1.75, 14, .175),
    "gpt-5.4": (2.50, 15, .25), "gpt-5.4-mini": (.75, 4.50, .075),
    "gpt-5.4-nano": (.20, 1.25, .02), "gpt-5.5": (5, 30, .50),
    **dict.fromkeys(("gpt-image-2", "gpt-image-2.5-sunburst", "gpt-image-2.5-flare",
                     "gpt-image-2.6-sunburst", "gpt-image-2.6-flare"), (5, None, 1.25, 30, 8)),
}
DEEPSEEK = dict.fromkeys(("deepseek-flash", "deepseek-v4-flash", "deepseek-v4-flash-vision-exp"),
                         (.15, .60, .003))
DEEPSEEK["deepseek-v4-pro"] = (.66, 1.98, .022)
RATES = {"gemini": GOOGLE, "openai": OPENAI, "deepseek": DEEPSEEK}
_FIELDS = ("input", "output", "cached", "media", "image_input")


def rate(provider, model, when, tokens=0):
    name = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model) if provider == "openai" else model
    prices = RATES.get(provider, {}).get(name)
    if prices is None:
        return {}
    values = dict(zip(_FIELDS, prices))
    if provider == "gemini" and name == "gemini-3.6-flash" and when.astimezone(timezone.utc).year >= 2027:
        values = {k: v*2 for k, v in values.items()}
    if provider == "gemini" and name == "gemini-3.1-pro-preview" and tokens > 200000:
        values.update(input=4, output=18, cached=.4)
    if provider == "deepseek":
        utc = when.astimezone(timezone.utc)
        if utc.weekday() < 5 and utc.hour in (1, 2, 3, 6, 7, 8, 9):
            values = {k: v*2 for k, v in values.items()}
    if provider == "openai" and name in ("gpt-5.4", "gpt-5.5") and tokens >= 272000:
        values["input"] *= 2
        values["cached"] *= 2
        values["output"] *= 1.5
    return values


def _int(value):
    return value if type(value) is int and 0 <= value <= 10**10 else None


def measure(provider, model, kind, raw, when):
    """Normalize native usage. Cached input is a subset, OpenAI reasoning is already included."""
    u = raw if isinstance(raw, dict) else {}
    google = provider == "gemini"
    details = u.get("input_tokens_details") or u.get("prompt_tokens_details") or {}
    if not isinstance(details, dict):
        details = {}
    inp = _int(u.get("promptTokenCount", u.get("total_input_tokens", u.get("input_tokens", u.get("prompt_tokens")))))
    out = _int(u.get("candidatesTokenCount", u.get("total_output_tokens", u.get("output_tokens", u.get("completion_tokens")))))
    cache = _int(u.get("cachedContentTokenCount", u.get("total_cached_tokens",
                 u.get("prompt_cache_hit_tokens", details.get("cached_tokens", 0)))))
    thought = _int(u.get("thoughtsTokenCount", u.get("total_thought_tokens", 0))) if google else 0
    tool = _int(u.get("toolUsePromptTokenCount", u.get("total_tool_use_tokens", 0))) if google else 0
    reported = u.get("totalTokenCount", u.get("total_tokens"))
    total = _int(reported)
    reasoning = u.get("completion_tokens_details") or u.get("output_tokens_details")
    if not google and isinstance(reasoning, dict):
        # Non-Google APIs generally include these in completion_tokens already.
        reasoning = _int(reasoning.get("reasoning_tokens"))
    else:
        reasoning = None
    media = 0
    if kind in ("image", "video"):
        if google:
            parts = u.get("candidatesTokensDetails") or u.get("output_tokens_by_modality") or []
            if not isinstance(parts, list):
                parts = []
            media = sum(_int(x.get("tokenCount", x.get("tokens"))) or 0 for x in parts
                        if isinstance(x, dict) and str(x.get("modality")).lower() == kind)
        elif kind == "image":
            media = out
    image_in = _int(details.get("image_tokens")) if provider == "openai" and kind == "image" else 0
    output = out + thought if None not in (out, thought) else None
    computed = inp + output + tool if None not in (inp, output, tool) else None
    counts = dict(input_tokens=inp, output_tokens=output, cached_tokens=cache if inp is not None else None,
                  total_tokens=total if total is not None else computed, media_tokens=media or None,
                  thinking_tokens=thought or reasoning or None, cost_nano=None)
    if computed is None or cache is None or cache > inp or tool or (reported is not None and total != computed):
        return counts
    rates = rate(provider, model, when, inp)
    if not rates or (cache and rates.get("cached") is None):
        return counts
    if kind in ("image", "video") and (not media or media > out or "media" not in rates):
        return counts
    if kind == "image" and provider == "openai":
        if image_in is None and details.get("text_tokens") == inp:
            image_in = 0
        text_in = details.get("text_tokens")
        if (image_in is None or image_in > inp or (cache and image_in)
                or (text_in is not None and _int(text_in) != inp - image_in)):
            return counts
    if (output-media and not rates.get("output")) or (image_in and not rates.get("image_input")):
        return counts
    # USD / 1M tokens * 1,000 = nanodollars per token. Round once per response.
    counts["cost_nano"] = round(1000 * (
        (inp-cache-image_in)*rates["input"] + cache*(rates.get("cached") or 0)
        + image_in*rates.get("image_input", 0) + (output-media)*(rates.get("output") or 0)
        + media*rates.get("media", 0)))
    return counts


def _database():
    folder = settings_store.directory()
    folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(folder / "usage.sqlite3", timeout=3)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS usage (
        event TEXT PRIMARY KEY, created INTEGER, provider TEXT, model TEXT, kind TEXT,
        input_tokens INTEGER, output_tokens INTEGER, cached_tokens INTEGER, total_tokens INTEGER,
        media_tokens INTEGER, thinking_tokens INTEGER, cost_nano INTEGER, priced_at TEXT, historical INTEGER)""")
    return db


def _image_only(response):
    """Some generateContent replies omit modality totals. Inspect part types, never the image."""
    candidates = response.get("candidates")
    if not isinstance(candidates, list) or len(candidates) != 1 or not isinstance(candidates[0], dict):
        return False
    content = candidates[0].get("content") or {}
    parts = content.get("parts") if isinstance(content, dict) else None
    return bool(isinstance(parts, list) and parts and all(
        isinstance(part, dict) and isinstance(part.get("inlineData"), dict)
        and str(part["inlineData"].get("mimeType", "")).startswith("image/")
        and not part.get("thought") and not part.get("text") for part in parts))


def public_model(name):
    """Keep endpoint strings or accidental credentials out of usage and estimates."""
    if "://" in name or re.search(r"(?i)(?:^|[/:])(?:sk-|AIza|ghp_|github_pat_|Bearer:|AKIA)", name):
        return "redacted"
    return name


def record(provider, model, kind, payload, *, when=None, history_id=None):
    """Meter once after the terminal HTTP response. Accounting must not interrupt inference."""
    try:
        if provider not in (*RATES, "compatible") or kind not in ("vision", "image", "video"):
            return
        if not isinstance(model, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}", model):
            return
        model = public_model(model)
        when = when or datetime.now(timezone.utc)
        payload = payload if isinstance(payload, dict) else {}
        usage = payload.get("usageMetadata") or payload.get("usage")
        if (provider == "gemini" and kind == "image" and isinstance(usage, dict)
                and not usage.get("candidatesTokensDetails") and not usage.get("output_tokens_by_modality")
                and _int(usage.get("candidatesTokenCount")) and _image_only(payload)):
            usage = {**usage, "candidatesTokensDetails": [
                {"modality": "image", "tokenCount": usage["candidatesTokenCount"]}]}
        counts = measure(provider, model, kind, usage, when)
        event = hashlib.sha256(history_id.encode()).hexdigest() if history_id else uuid4().hex
        row = dict(event=event, created=int(when.timestamp()), provider=provider, model=model, kind=kind,
                   priced_at=AS_OF, historical=int(bool(history_id)), **counts)
        batch_meter.record(event, kind, counts["cost_nano"], counts["total_tokens"], row["created"])
        with closing(_database()) as db, db:
            db.execute("""INSERT OR IGNORE INTO usage VALUES (:event,:created,:provider,:model,:kind,
                :input_tokens,:output_tokens,:cached_tokens,:total_tokens,:media_tokens,:thinking_tokens,
                :cost_nano,:priced_at,:historical)""", row)
    except Exception as exc:
        logging.getLogger(__name__).warning("Usage not recorded (%s)", type(exc).__name__)


def summary(period="all"):
    if period not in ("today", "7", "30", "all"):
        raise ValueError("无效的统计周期。")
    now = datetime.now().astimezone()
    start = 0 if period == "all" else int((now.replace(hour=0, minute=0, second=0, microsecond=0)
                - timedelta(days=0 if period == "today" else int(period)-1)).timestamp())
    columns = """count(*) calls, sum(input_tokens) input_tokens, sum(output_tokens) output_tokens,
        sum(total_tokens) total_tokens, sum(cached_tokens) cached_tokens, sum(media_tokens) media_tokens,
        sum(thinking_tokens) thinking_tokens, sum(cost_nano) cost_nano, count(cost_nano) priced,
        count(total_tokens) reported, sum(historical) historical"""
    with closing(_database()) as db:
        db.execute("BEGIN")
        totals = dict(db.execute(f"SELECT {columns} FROM usage WHERE created>=?", (start,)).fetchone())
        models = [dict(row) for row in db.execute(f"""SELECT provider,model,kind,{columns}
                  FROM usage WHERE created>=? GROUP BY provider,model,kind ORDER BY cost_nano DESC,calls DESC""", (start,))]
        recent = [dict(row) for row in db.execute("""SELECT created,provider,model,kind,total_tokens,cost_nano,
                  input_tokens,output_tokens,media_tokens,thinking_tokens,cached_tokens,historical,priced_at
                  FROM usage WHERE created>=? ORDER BY created DESC,rowid DESC LIMIT 30""", (start,))]
    prices = [dict(provider=p, model=m, **rate(p, m, now)) for p in RATES for m in RATES[p]]
    return dict(period=period, totals=totals, models=models, recent=recent, prices=prices,
                sources=SOURCES, as_of=AS_OF, currency="USD")
