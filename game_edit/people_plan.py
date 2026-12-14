"""Pre-draw world-space people targets. These are instructions, never observed labels."""
import json
import re
import unicodedata

from .experiment import IOU_THRESHOLD, _assignment, _iou, score_boxes

CATEGORIES = ("player", "pedestrian", "person")
LIMIT = 8
_NUMBERS = dict(zip("one two three four five six seven eight".split(), range(1, LIMIT+1)))
_NUMBERS.update(dict(zip("一二三四五六七八", range(1, LIMIT+1))))
_NUMBERS.update({"两": 2, "a": 1, "an": 1})
# Only explicit small headcounts. HUD totals, squad sizes and generic "first person"
# are not instructions to put visible bodies in the world.
_COUNT = re.compile(
    r"(?<![\w/.-])(?P<en>[1-8]|one|two|three|four|five|six|seven|eight|a|an)\s+"
    r"(?:(?:clearly|fully|visible|distinct|separate|different|standing|walking|running|distant|nearby|"
    r"other|human|adult|full[ -]body|enemy|opposing|friendly|active|additional|in[ -]world|on[ -]screen)\s+){0,5}"
    r"(?P<name>players?|teammates?|opponents?|pedestrians?|civilians?|passersby|people|persons?|characters?|npcs?)\b"
    r"|(?<![0-9十百零一二三四五六七八九])(?P<cn>[1-8一二三四五六七八两])\s*(?:位|个|名)?\s*"
    r"(?:(?:清晰可见|完整可见|可见|不同|独立|远处|附近|全身|正在行走|正在奔跑|站立|敌方|友方|真人|普通|路过|的)\s*){0,5}"
    r"(?P<zh>玩家|队友|对手|行人|路人|市民|人物|角色|npc|人(?![称数队组对局次模式]))"
)
_IGNORE = re.compile(r"remaining\b|alive\b|left\b(?!\s+(?:of|side))|online\b|in the lobby|icons?\b|portraits?\b|"
                     r"names?\b|slots?\b|avatars? on (?:the )?hud|排行榜|头像|图标|存活|剩余|名称|名字|计数|在线|模式")
_BEFORE = re.compile(r"(?:no|not|without|under|at least|up to|at most|remaining|alive|out of|or|to|of)\s+$"
                     r"|(?:剩余|还剩|存活|在线|不超过|至多|至少|不要|没有|最多|少于|超过|[0-9]比)\s*$")


def _category(name):
    if name.startswith(("pedestrian", "civilian", "passer", "路人", "行人", "市民")):
        return "pedestrian"
    if name.startswith(("player", "teammate", "opponent", "玩家", "队友", "对手")):
        return "player"
    return "person"


def _intent(prompt):
    text = unicodedata.normalize("NFKC", prompt).lower()
    roles = []
    for match in _COUNT.finditer(text):
        before, after = text[:match.start()], text[match.end():].strip()
        if _IGNORE.match(after) or _BEFORE.search(before) or re.search(r"\d\s*(?:-|~|至|到|或)\s*$", before):
            continue
        word = match["en"] or match["cn"]
        n = int(word) if word.isdigit() else _NUMBERS[word]
        role = _category(match["name"] or match["zh"])
        # Descriptions like "four pedestrians, including one pedestrian..." refer to a subset.
        if roles and re.search(r"(?:including|其中|包括|包含)\s*$", before):
            continue
        if roles and re.search(r"(?:exactly|total of|共|总计|总共)\s*$", before) and len(roles) == n:
            continue
        roles.extend([role] * n)
        if len(roles) > LIMIT:
            return []
    return roles


def _auto(prompt, ratio):
    roles = _intent(prompt)
    count = len(roles)
    if not count:
        return []
    # Consistent eye line, varied distance, central safe zone. Width accounts for aspect.
    w, h = map(int, ratio.split(":"))
    spread = min(720, (count-1)*260)
    centers = [round(500-spread/2 + i*spread/max(1,count-1)) for i in range(count)]
    if count == 1:
        if re.search(r"\b(?:on the left|left side|left third)\b|左侧|左边", prompt, re.I):
            centers = [280]
        elif re.search(r"\b(?:on the right|right side|right third)\b|右侧|右边", prompt, re.I):
            centers = [720]
    rows = []
    for i, (center, role) in enumerate(zip(centers, roles)):
        height = (360, 240, 295, 390)[i % 4]
        top = 435 - round(height*.1)
        width = round(height * .45 * h / w)
        rows.append({"category": role, "bbox_xyxy": [center-width//2, top, center+(width+1)//2, top+height]})
    return rows


def _overlaps(a, b):
    def area(box):
        return (box[2]-box[0])*(box[3]-box[1])
    intersection = max(0, min(a[2], b[2])-max(a[0], b[0])) * max(0, min(a[3], b[3])-max(a[1], b[1]))
    return intersection >= .6 * min(area(a), area(b))


def prepare(prompt, page, ratio, manual=None):
    if ratio not in ("3:2", "16:9"):
        raise ValueError("支持的场景比例为 3:2 或 16:9。")
    if not page or page.get("page_type") not in ("gameplay", "unknown"):
        if manual:
            raise ValueError("仅在游玩场景中规划人物框。")
        return None
    rows = _auto(prompt, ratio) if manual is None else manual
    if not isinstance(rows, list) or len(rows) > LIMIT:
        raise ValueError("人物布局最多支持 8 个框。")
    targets = []
    for i, row in enumerate(rows, 1):
        if (not isinstance(row, dict) or set(row) != {"category", "bbox_xyxy"}
                or row["category"] not in CATEGORIES):
            raise ValueError("请检查人物框的类别。")
        box = row["bbox_xyxy"]
        if (not isinstance(box, list) or len(box) != 4 or not all(type(v) is int and 0 <= v <= 1000 for v in box)
                or box[2]-box[0] < 24 or box[3]-box[1] < 55):
            raise ValueError("人物框越界或过小，请调整后重试。")
        if any(_overlaps(box, prev["bbox_xyxy"]) for prev in targets):
            raise ValueError("人物框重叠过多，请调整后重试。")
        targets.append({"id": f"person-{i}", "category": row["category"], "bbox_xyxy": box.copy()})
    if targets:
        return {"version": 1, "source": "manual" if manual is not None else "auto",
                "coordinates": "normalized_xyxy_0_1000", "targets": targets}


def guidance(plan):
    lines = []
    for target in plan["targets"]:
        l, t, r, b = target["bbox_xyxy"]
        lines.append(f'{target["id"]} {target["category"]}: head at ({(l+r)/20:g}%, {t/10:g}%), '
                     f'feet at ({(l+r)/20:g}%, {b/10:g}%), horizontal extent {l/10:g}% to {r/10:g}%.')
    correction = ("The manually specified number, categories and placements override the brief. "
                  if plan["source"] == "manual" else "")
    return ("\n\n" + correction + "Compose these world characters during the single full-frame render. They ARE the people "
            "requested in the brief, never additional copies. Place one distinct visible body in each "
            "target, matching its extent closely. Coordinates are x from left, y from top of the complete "
            "screen. Keep natural poses, scene scale, ground contact, lighting, shadows and unobstructed "
            "silhouettes. Preserve native HUD. Never draw the planning boxes, identifiers, guides or "
            "coordinates. First-person hands, portraits, posters and reflections do not count.\n"
            + "\n".join(lines) + "\nTargets in [left,top,right,bottom] on a 0..1000 grid: "
            + json.dumps(plan["targets"], separators=(",", ":")))


def silhouette_guide(plan, ratio):
    """Synthetic conditioning input, independent of the RGB output and of any reference."""
    from io import BytesIO
    from PIL import Image, ImageDraw

    canvas = Image.new("RGB", (1344, 756) if ratio == "16:9" else (1152, 768), "#535353")
    draw = ImageDraw.Draw(canvas)
    for i, target in enumerate(pixel_targets(plan, canvas.size)):
        l, t, r, b = target["bbox_xyxy"]
        w, h = r-l-1, b-t-1
        def point(x, y):
            return l + round((1-x if i % 2 else x)*w), t + round(y*h)
        def shape(*pts):
            draw.polygon([point(*pt) for pt in pts], fill="#f5f5f5")
        p, q = point(.34,0), point(.66,.146)
        draw.ellipse((min(p[0],q[0]),p[1],max(p[0],q[0]),q[1]), fill="#f5f5f5")
        shape((.41,.12),(.59,.12),(.61,.15),(.82,.18),(.73,.42),(.78,.54),(.25,.54),(.27,.41),(.19,.18),(.39,.15))
        shape((.19,.18),(.34,.2),(.24,.35),(.15,.45),(.12,.58),(.04,.59),(0,.54),(.06,.36))
        shape((.68,.19),(.82,.18),(.94,.33),(1,.52),(.95,.57),(.89,.55),(.86,.45),(.76,.36))
        shape((.25,.49),(.53,.5),(.43,.7),(.31,.96),(.32,1),(.08,1),(.13,.96),(.22,.71))
        shape((.46,.5),(.78,.5),(.78,.72),(.84,.91),(.93,.95),(.7,.96),(.59,.75))
    output = BytesIO()
    canvas.save(output, format="PNG")
    return output.getvalue()


def pixel_targets(plan, size):
    w, h = size
    result = []
    for target in plan["targets"]:
        l, t, r, b = target["bbox_xyxy"]
        result.append({"id":target["id"], "category":target["category"],
                       "bbox_xyxy":[l*w//1000, t*h//1000, (r*w+999)//1000, (b*h+999)//1000]})
    return result


def compare(plan, size, objects):
    """Pair actual verified bodies to planned targets once. Never promote a planned box."""
    targets = pixel_targets(plan, size)
    visible = [row for row in objects if row.get("status") == "supported" and row["category"] in CATEGORIES]
    matches = score_boxes([tuple(r["bbox_xyxy"]) for r in visible], [tuple(t["bbox_xyxy"]) for t in targets])
    index = {m["reference_index"]: m for m in matches["matches"]}
    # Keep the strict benchmark intact. Remaining overlaps are only diagnostic
    # candidates for a shifted placement, never counted as an IoU pass.
    refs = [i for i in range(len(targets)) if i not in index]
    used_indices = {m["prediction_index"] for m in index.values()}
    preds = [j for j in range(len(visible)) if j not in used_indices]
    if refs and preds:
        def overlap(i, j):
            return _iou(targets[refs[i]]["bbox_xyxy"], visible[preds[j]]["bbox_xyxy"])
        def cost(i, j):
            value = overlap(i, j) if j < len(preds) else 0
            return -value if value >= .2 else 0
        for i, j in _assignment(len(refs), len(preds)+len(refs), cost):
            if j < len(preds) and overlap(i,j) >= .2:
                index[refs[i]] = {"prediction_index":preds[j], "iou":overlap(i,j)}
    rows = []
    for i, t in enumerate(targets):
        row = {"id": t["id"], "expected_category": t["category"], "planned_xyxy": t["bbox_xyxy"],
               "status": "unconfirmed"}
        if i in index:
            match = index[i]
            obj = visible[match["prediction_index"]]
            same = t["category"] in ("person", obj["category"])
            row.update(observed_id=obj["id"], observed_xyxy=obj["bbox_xyxy"], iou=round(match["iou"],4),
                       category=obj["category"], status=("wrong_category" if not same else
                       "matched" if match["iou"] >= IOU_THRESHOLD else "offset"))
        rows.append(row)
    used = {r["observed_id"] for r in rows if "observed_id" in r}
    return {"plan":plan, "checks":rows, "matched":sum(r["status"] == "matched" for r in rows),
            "unmatched_ids":[r["id"] for r in visible if r["id"] not in used], "iou_threshold":IOU_THRESHOLD}
