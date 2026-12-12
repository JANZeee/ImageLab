"""Generation guidance and visual checks for scale-sensitive gameplay details."""

import re

from .gemini import GeminiError


VERSION = "gameplay-detail-v2"
GUIDANCE = {
    "transport_hud": (
        "Build the original isometric map at a single operating zoom: station footprints, track "
        "spacing and connecting roads must share the same projected tile grid. Compose the interface "
        "once, in screen space, after the map. Honor the brief's HUD visibility; a hidden HUD leaves "
        "the frame edges clear. For visible HUD, assign each requested toolbar, window and status "
        "strip one location. Distinct panels may coexist. Keep each control group present only once, "
        "including at opposite ends of the toolbar, unless the brief explicitly calls for repeated, "
        "scrolling or multiple panels. Typeset required short labels verbatim as "
        "complete, legible glyphs with sufficient space. Use simple original icons for optional "
        "controls and omit incidental microtext. Leave the full map at normal play scale."
    ),
    "voxel_crate": (
        "Use the requested camera and crate state, including absence or deliberate suspension. For "
        "an ordinary first-person view keep a readable route beyond the crate. "
        "For a crate resting on a surface, establish that surface's plane and block grid first. "
        "Place the bottom corners directly on it, let the near face occlude the floor seams, and "
        "continue the exposed seams on either side. Use the scene's light direction and texture "
        "resolution for any contact darkening; attach it tightly to the base. Avoid a bright cutout "
        "rim, an air gap or a detached drop shadow. Preserve a consistent in-world selection outline "
        "only when appropriate. Follow any explicit alternative placement or visibility in the brief."
    ),
}
CHECKS = {
    "transport_hud": {
        "hud_layout": "核对用户要求的界面开关。按位置列出实际可见工具条和状态栏，区分两个不同功能面板与同组按钮或窗口重复。隐藏界面时检查四边是否干净。",
        "hud_text": "逐字读取成图可辨的状态、按钮或标题。readings 中 requested 只填用户逐字指定的标签，其他文字填空串；observed 保留实际拼法，无法读清填空串。查找错拼、伪字或截断。用户要求隐藏界面且确实没有文字时此项不适用。",
    },
    "voxel_crate": {
        "crate_contact": "指出箱底与实际支撑面的交线、地面接缝和遮挡关系。查找露出背景的空隙、穿入地面或贴图脱节。区分紧贴表面的规则选中框与明亮的抠图轮廓，单凭描边不能判定悬浮。",
        "crate_shadow": "根据可见光源和接地边界，检查阴影是否贴地、方向和强度是否与附近体素一致。环境光平坦时不强求方向性投影；证据不足填 needs_review。",
    },
}
LABELS = {"hud_layout": "界面布局", "hud_text": "界面文字", "crate_contact": "箱体接地", "crate_shadow": "接触阴影"}
STATES = ("pass", "fail", "needs_review", "not_applicable")
_LITERAL = r"""(?:"[^"\n]{1,80}"|'[^'\n]{1,80}'|“[^”\n]{1,80}”|‘[^’\n]{1,80}’|\*{1,3}[ \t]*[A-Z][A-Z0-9_ -]*?[ \t]*\*{1,3}|[A-Z][A-Z0-9_-]+\b)"""
_LABEL_DECLARATION = re.compile(
    r"(?i:\b(?:labelled|labeled|reading|reads|saying)\b|(?:标签|按钮文字|文字)(?:分别)?(?:为|是|写着))"
    + r"\s*[:：]?\s*(?P<labels>" + _LITERAL
    + r"(?:(?:\s*(?:,|，|、|\band\b|和|及)\s*)+" + _LITERAL + r")*)"
)
_ONCE = re.compile(r"\s*[,，]?\s*(?:each (?:exactly )?once\b|仅各显示一次|各(?:出现|显示)?一次)", re.IGNORECASE)


def expected_labels(prompt):
    """Bind explicit literal labels only; acronyms elsewhere in a brief are not UI text."""
    labels = []
    for match in _LABEL_DECLARATION.finditer(prompt):
        # Look behind the declaration for negation, without splitting quoted labels such as "GO!".
        prefix = re.split(r"[.!?;。！？；\n]", prompt[:match.start()])[-1].casefold()
        if re.search(r"\b(?:no|not|never|omit|hide|remove|avoid|without)\b|不要|隐藏|移除", prefix):
            continue
        for token in re.findall(_LITERAL, match["labels"]):
            label = token[1:-1] if token[0] in "\"'“‘" else token
            if label not in labels:
                labels.append(label)
    return labels


def _label_matches(wanted, seen):
    if wanted == seen:
        return True
    # Asterisks can frame a status word. Required punctuation is always literal;
    # never strip individual glyphs indiscriminately or accept a substring.
    if not all(c.isalnum() or c == " " for c in wanted):
        return False
    pattern = r"(?P<border>\*{1,3})[ \t]*" + re.escape(wanted) + r"[ \t]*(?P=border)"
    return re.fullmatch(pattern, seen) is not None


def profile_for(prompt):
    text = prompt.casefold()
    if "openttd" in text or (
        re.search(r"isometric|等距|等角", text)
        and re.search(r"transport|railway|railroad|freight|运输|交通经营|铁路", text)
    ):
        return "transport_hud"
    if (re.search(r"luanti|minetest|voxel|体素", text)
            and re.search(r"\b(?:crates?|chests?|wooden (?:storage )?box(?:es)?)\b|木箱|板条箱|储物箱", text)):
        return "voxel_crate"
    return None


def schema_for(profile, base):
    properties = {}
    for name in CHECKS[profile]:
        fields = {"status": {"type": "string", "enum": list(STATES)}, "evidence": {"type": "string"}}
        if name == "hud_text":
            fields["readings"] = {"type": "array", "items": {"type": "object",
                "properties": {"requested": {"type": "string"}, "observed": {"type": "string"}},
                "required": ["requested", "observed"], "additionalProperties": False}}
        properties[name] = {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}
    section = {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}
    return {**base, "properties": {**base["properties"], "scene_checks": section},
            "required": [*base["required"], "scene_checks"]}


def review_prompt(profile, intent):
    instructions = "\n".join(f"{name}: {rule}" for name, rule in CHECKS[profile].items())
    if profile == "transport_hud" and (labels := expected_labels(intent)):
        instructions += "\n用户明确要求以下文字，各给一条 readings，即使无法读出也保留对应行：" + repr(labels)
    return ("\n请直接查看最终成图的像素，独立填写 scene_checks。每项给出位置与可见证据。"
            "检查对象按要求缺席时可填 not_applicable；明确要求出现却缺席应填 fail，"
            "过小、遮挡或读不清应填 needs_review。参考截图仅用于判断可比条件。\n" + instructions)


def validate(profile, checks, intent):
    if not isinstance(checks, dict) or checks.keys() != CHECKS[profile].keys():
        raise GeminiError("场景专项报告缺少已登记的检查项。")
    for name, item in checks.items():
        expected_fields = {"status", "evidence", "readings"} if name == "hud_text" else {"status", "evidence"}
        if (not isinstance(item, dict) or item.keys() != expected_fields or item["status"] not in STATES
                or not isinstance(item["evidence"], str) or not item["evidence"].strip()):
            raise GeminiError("场景专项审查缺少有效判定或像素证据。")
        if name != "hud_text":
            continue
        if not isinstance(item["readings"], list):
            raise GeminiError("界面文字读数无效。")
        requested = expected_labels(intent)
        singletons = set()
        for match in _LABEL_DECLARATION.finditer(intent):
            if _ONCE.match(intent, match.end()):
                singletons.update(expected_labels(match.group()))
        covered = set()
        visual_status, visual_evidence = item["status"], item["evidence"]
        for row in item["readings"]:
            if (not isinstance(row, dict) or row.keys() != {"requested", "observed"}
                    or not all(isinstance(s, str) for s in row.values())):
                raise GeminiError("界面文字读数的格式无效。")
            wanted, seen = row["requested"], row["observed"]
            if wanted not in requested:
                continue
            if wanted in covered and wanted in singletons:
                if item["status"] != "fail":
                    item["status"] = "needs_review"
                item["evidence"] += f" {wanted!r} 应仅出现一次，存在多条读数，需核实画面位置。"
            covered.add(wanted)
            if not _label_matches(wanted, seen):
                if seen:
                    item["status"] = "fail"
                elif item["status"] != "fail":
                    item["status"] = "needs_review"
                item["evidence"] += f" 要求 {wanted!r}，读数 {seen!r}。"
        missing = [label for label in requested if label not in covered]
        if missing:
            if item["status"] != "fail":
                item["status"] = "needs_review"
            item["evidence"] += " 缺少对应读数：" + "、".join(missing) + "。"
        if item["evidence"] != visual_evidence:
            item.update(visual_status=visual_status, visual_evidence=visual_evidence)
