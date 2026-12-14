"""Frame-bound CS2 feedback labels, append-only versions and training receipts."""
from collections import Counter
from copy import deepcopy
from datetime import UTC, datetime
from io import BytesIO
import re

from PIL import Image

from . import cs2_page_audit as audit, hud_annotations, hud_discovery, hud_reader, human_review
from . import perception, training_export
from .catalog import RevisionConflict, digest
from .layout import _render_lock
from .model_policy import gemini_key, vision_model, provider_for


def read_frame(image_bytes, page_plan, *, model=None):
    """Discover HUD fields afresh on these exact output pixels."""
    model = model or vision_model("review")
    reading = hud_reader.read_hud(image_bytes, model=model, api_key=gemini_key(),
                                  include_screen=True, page=page_plan)
    with Image.open(BytesIO(image_bytes)) as image:
        size = list(image.size)
    return {**reading, "schema_version": 1, "frame": "after", "image_sha256": digest(image_bytes),
            "image_size": size, "reader_revision": hud_reader.HUD_READER_REVISION,
            "localization_revision": hud_reader.HUD_LOCALIZATION_REVISION, "provider": provider_for(model),
            "model": model, "model_role": "review", "agent": "hud_reader", "source": "model_reading",
            "created_at": datetime.now(UTC).isoformat()}


def _assert_frame(image_bytes, readings):
    with Image.open(BytesIO(image_bytes)) as image:
        size = list(image.size)
    if (readings.get("image_sha256") != digest(image_bytes) or readings.get("image_size") != size
            or not isinstance(readings.get("fields"), list)):
        raise RevisionConflict("HUD 标签与提供的图像像素或尺寸不一致。")
    return size


def _owner_tokens(owner):
    return {t for t in re.findall(r"[^\W_]+", str(owner or "").casefold())
            if not t.isnumeric() and t not in {
                "item", "items", "weapon", "weapons", "card", "row", "column", "grid", "list",
                "ui", "label", "price", "cost", "shop", "panel", "region", "button", "unknown", "header", "footer",
                "none", "unclear", "unreadable", "unidentified", "not", "applicable", "n", "a",
                "player", "number", "value", "the", "of", "in", "on", "for", "alt", "left", "right", "center",
                "top", "bottom", "upper", "lower", "page", "display", "table",
                "未知", "无法确认", "不确定", "商品", "价格", "物品", "区域", "金额"}}


def _specific_owner(field, check):
    witness = check.get("visible_owner", "")
    if not isinstance(witness, str) or not _owner_tokens(witness):
        return False
    proposal = " ".join(str(field.get(k) or "") for k in ("key", "label", "owner"))
    owner = field.get("owner") or ""
    if re.search(r"(?:row|column|list|grid|region|panel|slot|player|header|footer)[ _#-]*\d+$", owner, re.I):
        return False
    if re.search(r"(?:price|cost|价格|售价)", proposal, re.I):
        # Item names can be encoded by a dynamic key (frag_price), an explicit
        # owner, or a visible caption. A bare item_price claim is insufficient.
        expected = _owner_tokens(owner or proposal)
        observed = _owner_tokens(witness)
        # SMOKE / SMOKE GRENADE is a specific match. HE GRENADE / SMOKE GRENADE
        # and ARMOR / HELMET + ARMOR share a word but describe different cards.
        common_classes = {"grenade", "rifle", "pistol", "equipment"}
        return bool(expected and (expected == observed or
                    (expected - common_classes and expected - common_classes == observed - common_classes)))
    return True


_MONEY = re.compile(r"wallet|balance|money|currency|cash|credits|资金|余额|金钱|金币", re.I)


def _wallet_scope(field, check):
    """A named account or displayed team/player scope; screen location is not an account."""
    visible = check["visible_owner"]
    common = {"wallet", "balance", "money", "currency", "cash", "credits", "current", "local",
              "team", "self", "hud", "remaining", "total", "funds", "账户", "余额", "金钱", "金币"}
    names = (_owner_tokens(field.get("owner")) & _owner_tokens(visible)) - common
    if names:
        return tuple(sorted(names))
    assigned = " ".join(str(field.get(k) or "") for k in ("key", "label", "owner")).replace("_", " ")
    for name, pattern in (("team", r"\bteam\b|队伍"), ("player", r"\bplayer\b|\bself\b|\blocal\b|玩家")):
        if re.search(pattern, assigned, re.I) and re.search(pattern, visible, re.I):
            return (name,)
    return None


def _duplicate_wallets(fields, checks):
    accounts = {}
    for check in checks:
        i = check["index"]
        field = fields[i]
        role = " ".join(str(field.get(k) or "") for k in ("key", "label"))
        if (check.get("status") == "supported" and check.get("literal_match")
                and check.get("observed_literal") == field.get("raw_text") and _MONEY.search(role)
                and not re.search(r"price|cost|价格|售价", role, re.I)):
            accounts.setdefault(str(field.get("value")), []).append((i, _wallet_scope(field, check)))
    veto = set()
    for group in accounts.values():
        if len(group) < 2:
            continue
        occurrences = Counter(scope for _, scope in group)
        if None in occurrences:
            veto.update(i for i, _ in group)
        else:
            veto.update(i for i, scope in group if occurrences[scope] > 1)
    return veto


def _candidate(old, suggestion, size):
    if not isinstance(suggestion, dict):
        raise ValueError("缺少标签建议。")
    if (old.get("status") != "observed" or old.get("evidence_type") != "text"
            or suggestion.get("raw_text") != old.get("raw_text")
            or old.get("field_type") not in hud_reader.ADAPTIVE_FIELD_TYPES):
        raise ValueError("归属修复需要保留当前可读的原文。")
    row = {**old, **{k: suggestion.get(k) for k in ("key", "label", "owner", "bbox_xyxy")}}
    if not isinstance(row["owner"], str) or not row["owner"].strip():
        raise ValueError("建议缺少可识别的控件归属。")
    if not training_export._box_ok(row["bbox_xyxy"], size):
        raise ValueError("建议坐标超出图像或无效。")
    for key in ("label_zh", "bbox_evidence", "context_bbox_xyxy", "model_bbox_xyxy",
                "binding_id", "binding_status", "binding_cue", "bbox_source"):
        row.pop(key, None)
    row["region"] = hud_discovery.coarse_region(row["bbox_xyxy"], size)
    row["value"] = hud_reader.adaptive_value(row["field_type"], row["key"], row["raw_text"], row.get("unit"))
    human_review._check_hud(row, size)
    return row


def repair_labels(image_bytes, readings, subtype, findings, *, model=None):
    """Apply proposals only after an independent literal-and-owner crop check."""
    size = _assert_frame(image_bytes, readings)
    model = model or vision_model("recheck")
    result = deepcopy(readings)
    fields = result["fields"]
    requested = [f for f in findings if f.get("action") == "label"]
    counts = Counter(f.get("field_index") for f in requested if type(f.get("field_index")) is int)
    transitions, proposals = [], []
    for finding in requested:
        i = finding.get("field_index")
        change = {"field_index": i, "status": "rejected"}
        transitions.append(change)
        if type(i) is not int or not 0 <= i < len(fields) or counts[i] != 1:
            change["reason"] = "无效或冲突的字段索引。"
            continue
        old = fields[i]
        change["before"] = audit.claim(old)
        if not finding.get("evidence") or finding.get("source_bbox") != old.get("bbox_xyxy"):
            change["reason"] = "来源证据或当前字段框不匹配。"
            continue
        try:
            corrected = _candidate(old, finding.get("proposal"), size)
        except (TypeError, ValueError) as exc:
            change["reason"] = str(exc)
            continue
        if any(j != i and r.get("bbox_xyxy") == corrected["bbox_xyxy"] and r.get("status") == "observed"
               for j, r in enumerate(fields)):
            change["reason"] = "目标像素已有可见标签。"
            continue
        change["candidate"] = audit.claim(corrected)
        proposals.append((change, corrected))
    if proposals:
        with Image.open(BytesIO(image_bytes)) as image:
            checks = audit.verify_claims(image, [r for _, r in proposals], subtype, model, gemini_key())
        by_index = {c["index"]: c for c in checks}
        boxes = Counter(tuple(r["bbox_xyxy"]) for _, r in proposals)
        for n, (change, row) in enumerate(proposals):
            check = by_index.get(n, {})
            change["independent_check"] = check
            if (boxes[tuple(row["bbox_xyxy"])] != 1 or check.get("claim") != audit.claim(row)
                    or check.get("status") != "supported" or not check.get("literal_match")
                    or check.get("observed_literal") != row["raw_text"] or not check.get("evidence", "").strip()
                    or not _specific_owner(row, check)):
                change["reason"] = "独立裁切未同时确认完整字形、位置和归属。"
                continue
            row.update(binding_status="supported", binding_cue=check["evidence"], bbox_source="cs2_feedback_crop")
            fields[change["field_index"]] = row
            change["status"] = "applied"
            change["after"] = audit.claim(row)
    trace = {"image_sha256": digest(image_bytes), "model": model, "changes": transitions,
             "fields_before_sha256": audit.reading_signature(readings["fields"]),
             "fields_after_sha256": audit.reading_signature(fields), "draw_calls": 0}
    return result, trace


def publish_version(catalog, parent_id, expected_sha, image_bytes, readings, *, branch, trace, request_id):
    """Publish RGB and its bound report together as an idempotent task child."""
    size = _assert_frame(image_bytes, readings)
    parent = catalog.get(parent_id)
    old = parent.asset("after").read_bytes()
    if digest(old) != expected_sha or parent.data.get("after_sha256", expected_sha) != expected_sha:
        raise RevisionConflict("父版本图像已更改。")
    if size != [parent.data["width"], parent.data["height"]]:
        raise ValueError("局部修复需要保留输入画布尺寸。")
    if not isinstance(request_id, str) or not request_id.strip() or not isinstance(branch, str) or not branch.strip():
        raise ValueError("修复版本需要请求编号和分支名称。")
    cid = "local-" + audit.fingerprint([parent_id, branch, request_id])[:32]
    identity = audit.fingerprint([expected_sha, digest(image_bytes), readings["fields"], branch, trace])
    lock_dir = catalog.runs / "cs2-feedback-versions"
    lock_dir.mkdir(parents=True, exist_ok=True)
    with _render_lock(lock_dir / (cid + ".lock")):
        if (catalog.imports / cid / "case.json").exists():
            pair = catalog.get(cid)
            if pair.data.get("cs2_feedback", {}).get("signature") != identity:
                raise RevisionConflict("该请求已发布其他修复内容。")
            return pair.public()
        same = old == image_bytes
        source = parent.data
        origin = catalog.generation_origin(parent)
        generation = source.get("generation") or origin
        if generation.get("page_plan", {}).get("game") != "cs2":
            raise ValueError("此反馈版本需要有 CS2 页面来源。")
        meta = {k: deepcopy(source[k]) for k in ("title", "title_source", "group", "split", "scene_group",
                                                  "source_url", "attribution", "license") if k in source}
        meta.update(source="CS2 feedback", source_kind="annotation_revision" if same else "model_edit",
                    instruction=branch, parent_case_id=parent_id, parent_frame="after",
                    generation=deepcopy(generation), generation_origin=origin,
                    cs2_feedback={"branch": branch, "signature": identity, "trace": trace},
                    hud_readings={**deepcopy(readings), "source": "cs2_feedback", "case_id": cid},
                    objects=deepcopy(source.get("objects", [])) if same else [],
                    has_object_reference=bool(same and source.get("has_object_reference")))
        if same and source.get("annotation_source"):
            meta["annotation_source"] = source["annotation_source"]
        attachments = {"reference.png": parent.asset("reference").read_bytes()} if source.get("reference") else {}
        return catalog.save(old, image_bytes, meta, attachments=attachments, case_id=cid)


def register_export_witness(catalog, child_id, audit_report):
    """Persist only positively re-read, current numeric claims as training witnesses."""
    pair = catalog.get(child_id)
    reading = hud_annotations.report_for(catalog, child_id)
    fields = reading["fields"]
    canonical = audit.saved(catalog, pair.data)
    if (not canonical or canonical != audit_report or audit_report.get("case_id") != child_id
            or audit_report.get("image_sha256") != reading.get("image_sha256")
            or audit_report.get("fields_sha256") != audit.reading_signature(fields)):
        raise RevisionConflict("缺少与当前图像、标签完全对应的校对结果。")
    verified = []
    price_owners = []
    veto_wallets = _duplicate_wallets(fields, audit_report["numeric_checks"])
    for item in audit_report["numeric_checks"]:
        i = item["index"]
        if type(i) is not int or not 0 <= i < len(fields):
            raise ValueError("字段索引无效。")
        field = fields[i]
        if (i in veto_wallets or item["status"] != "supported" or not item.get("literal_match") or not item.get("evidence", "").strip()
                or item.get("claim") != audit.claim(field) or item.get("observed_literal") != field.get("raw_text")
                or not _specific_owner(field, item)):
            continue
        verified.append({"field_index": i, "raw_text": item["observed_literal"], "legible": True,
                         "location_correct": True, "owner_correct": True, "primary": True,
                         "visible_owner": item["visible_owner"], "evidence": item["evidence"]})
        key = " ".join((field["key"], field.get("label", "")))
        price_owners.append(" ".join(sorted(_owner_tokens(item["visible_owner"])))
                            if re.search(r"price|cost|价格|售价", key, re.I) else None)
    # If identically named shop cards occur twice, the owner name alone cannot
    # distinguish their prices, even when both transcriptions are legible.
    counts = Counter(x for x in price_owners if x)
    checks = [v for v, owner in zip(verified, price_owners) if not owner or counts[owner] == 1]
    receipt = {"case_id": child_id, "image_sha256": reading["image_sha256"],
               "hud_sha256": perception._hud_signature(reading), "model": audit_report["model"],
               "audit_signature": audit_report["signature"], "ambiguous_wallet_indices": sorted(veto_wallets),
               "checks": checks}
    training_export.persist_evidence(catalog, child_id, judge=receipt)
    return receipt
