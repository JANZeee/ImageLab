"""Select a registered real gameplay image before a workbench draw."""

import hashlib
import json
import random
import re
import unicodedata
from io import BytesIO
from pathlib import Path

from PIL import Image

from . import page_plan


def manifest_path(dataset: Path) -> Path:
    root = Path(dataset)
    if root.parent.name == "packs":
        root = root.parent.parent
    return root / "reference-library/pubg/catalog.json"


def available(dataset: Path) -> bool:
    return manifest_path(dataset).is_file() or _page_manifest(dataset).is_file() or cs2_manifest_path(dataset).is_file()


def cs2_manifest_path(dataset):
    return manifest_path(dataset).parent.parent / "cs2" / "catalog.json"


def _page_manifest(dataset):
    return manifest_path(dataset).parent.parent / "pages" / "catalog.json"


def intent_plan(dataset, prompt, *, override=None):
    path = _page_manifest(dataset)
    if not path.is_file():
        return page_plan.classify(prompt, override=override)
    index = json.loads(path.read_bytes())
    aliases = {frame["game"]:index.get("game_aliases", {}).get(frame["game"], []) for frame in index["frames"]}
    return page_plan.classify(prompt, registered_games=aliases, override=override)


def _registered_png(path, frame):
    image_path = (path.parent / frame["file"]).resolve()
    if not image_path.is_relative_to((path.parent / "frames").resolve()):
        raise ValueError("参考图文件位置无效。")
    try:
        with image_path.open("rb") as source:
            raw = source.read(8 * 1024**2 + 1)
    except OSError as exc:
        raise ValueError("索引中登记的参考图无法读取。") from exc
    if len(raw) > 8 * 1024**2:
        raise ValueError("参考图超过 8 MiB。")
    if hashlib.sha256(raw).hexdigest() != frame["sha256"]:
        raise ValueError("实机参考图与索引摘要不一致。")
    try:
        with Image.open(BytesIO(raw)) as image:
            if (image.format != "PNG" or image.mode not in ("RGB","RGBA") or list(image.size) != frame["size"]
                    or image.width * image.height > 16_000_000):
                raise ValueError("参考图像素格式或尺寸无效。")
            image.verify()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("参考图不是有效的 PNG 文件。") from exc
    return raw


def _page_reference(dataset, text, plan, receipt, seed):
    path = _page_manifest(dataset)
    index = json.loads(path.read_bytes()) if path.is_file() else {}
    game, page = plan["game"], plan["page_type"]
    receipt.update(game=game, page_type=page, library_version=index.get("library_version"))
    matches = [f for f in index.get("frames", []) if game and page != "unknown" and
               f["game"] == game and f["page_type"] == page]
    if not matches:
        return None, {**receipt, "reason":"图库中没有匹配游戏和页面类型的截图。",
                      "reason_en":"No registered screenshot matches this game and page type."}
    ranks = []
    for f in matches:
        tags = [tag for tag in f.get("tags", []) if _terms(text, tag.casefold(), ignore_negated=True)]
        ranks.append({"id": f["id"], "matched_tags": tags, "score": len(tags)})
    ranks.sort(key=lambda row: (-row["score"], row["id"]))
    by_id = {f["id"]: f for f in matches}
    if len(by_id) != len(matches):
        raise ValueError("参考页型索引含重复样本编号。")
    if receipt["policy"] == "random":
        chosen_id = random.Random(seed or text).choice(sorted(by_id))
        basis = "random_same_page"
    else:
        chosen_id = ranks[0]["id"]
        basis = "matching_game_page"
    chosen = by_id[chosen_id]
    raw = _registered_png(path, chosen)
    return raw, {**receipt, "status":"selected", "selected_id":chosen_id, "selection_basis":basis,
                 "pool":sorted(by_id), "ranking":ranks,
                 **{k:chosen[k] for k in ("title","source_url","license","attribution","sha256")},
                 "reason":f"在 {len(matches)} 张 {game} 同类页面中选取「{chosen['title']}」。",
                 "reason_en":f"Selected {chosen['title']} from {len(matches)} {game} {page} reference(s)."}


# Weights reflect specificity: a named prop or surface discriminates between
# two interiors more strongly than the shared evidence that both are indoors.
_TERMS = {
    "interior": (2, "室内|屋内|房内|房间|屋里|室中|interior|indoors|indoor|room|inside"),
    "outdoors": (2, "户外|室外|野外|露天|outdoor|outdoors|outside"),
    "threshold": (6, "门内向外|从门口|门槛|门框|threshold|through the doorway|looking out|from a doorway"),
    "training": (6, "训练场|训练模式|靶场|training|practice range|firing range"),
    "door": (3, "门口|门洞|门廊|门边|门内|door|doorway|doorstep"),
    "window": (4, "窗|window|windows"),
    "sofa": (5, "沙发|客厅|起居室|sofa|couch|parlor|living room"),
    "green_room": (5, "绿墙|绿色墙|green-walled|green walls|green room"),
    "rug": (4, "地毯|rug|carpet"),
    "timber": (5, "木屋|木板|木地板|木墙|timber|wooden floor|wooden interior|wood-paneled|wood-panelled|cabin"),
    "loot": (4, "物资|拾取|搜刮|战利品|loot|supplies"),
    "field": (4, "草场|草原|田野|草地|开阔地|原野|旷野|field|fields|meadow|grassland|open grass|grassy"),
    "shack": (6, "岗亭|哨所|警卫室|小屋岗哨|guardhouse|shack|guard post|guard hut|sentry hut"),
    "distant_hills": (2, "远山|丘陵|distant hills|rolling hills"),
    "woods": (5, "林地|树林|森林|林间|丛林|林中|林区|woodland|woods|wooded|forest|jungle"),
    "slope": (3, "斜坡|山坡|坡地|山腰|slope|hillside|sloping"),
    "undergrowth": (3, "树丛|灌木|植被|underbrush|undergrowth|ferns|foliage"),
    "trailer": (5, "拖车|挂车|trailer|caravan"),
    "warehouse": (5, "仓库|库房|warehouse|hangar"),
    "apron": (3, "硬化地面|水泥场地|训练场地|apron|paved yard|concrete yard"),
}
_PUBG = "吃鸡|绝地求生|絕地求生|绝地大逃杀|pubg|playerunknown's battlegrounds|playerunknowns battlegrounds"
_UNSUPPORTED = {
    "platform": "手游|手机版|移动版|手机端|和平精英|mobile|console|playstation|xbox",
    "camera": "第一人称|第一人稱|一人称|第一视角|开镜|瞄准镜视角|车内视角|驾驶舱|俯视|鸟瞰|观战|fpp|first-person|first person|firstperson|through a scope|aim down sights|aiming down sights|scoped view|cockpit|top-down|spectator camera",
    "state": "游戏大厅|主菜单|结算|背包界面|背包页面|全屏地图|载入界面|开车|驾车|跳伞|lobby|main menu|match results|results screen|inventory screen|full-screen map|parachuting|driving a vehicle",
}
_HIDE_HUD = "无hud|无 hud|无ui|无 ui|没有hud|没有 hud|关闭hud|关闭 hud|隐藏hud|隐藏 hud|无界面|屏蔽界面|hud-free|no hud|without hud|without a hud|hide the hud|hud hidden|hud off|no ui"
_PREFERRED = ["field", "room", "woods", "doorstep", "timber", "parlor", "yard"]


def _terms(text, vocabulary, *, ignore_negated=False):
    for term in vocabulary.split("|"):
        pattern = r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])" if term.isascii() else re.escape(term)
        for match in re.finditer(pattern, text):
            if ignore_negated and re.search(r"(?:不(?:是|要|用)|排除|避免|\b(?:not|no|avoid|without)\s+(?:a\s+)?)\s*$", text[:match.start()]):
                continue
            return term
    return None


def select_reference(dataset: Path, prompt: str, policy: str, selection_seed: str = "", *, plan=None):
    """Retrieve a registered frame; explicit CS2 auto lookup may verify an online candidate on a miss."""
    if policy not in {"none", "random", "auto"} or not isinstance(prompt, str):
        raise ValueError("无效的知识库选图请求。")
    text = unicodedata.normalize("NFKC", prompt).casefold().replace("’", "'").strip()
    receipt = {"policy": policy, "library_version": None, "status": "no_match", "selected_id": None}

    def no_match(zh, en):
        return None, {**receipt, "reason": zh, "reason_en": en}

    if policy == "none":
        return no_match("已选择纯文本生成。", "Text-only generation was selected.")
    corrected_game = plan is not None
    plan = plan or intent_plan(dataset, prompt)
    if plan["game"] == "cs2":
        from . import cs2_references
        return cs2_references.select(cs2_manifest_path(dataset), plan, receipt, selection_seed, text)
    # Keep the original hold-out aware PUBG on-foot matching rules.
    if (plan["game"] != "pubg" or plan["page_type"] != "gameplay"
            or not (corrected_game or _terms(text, _PUBG, ignore_negated=True))):
        return _page_reference(dataset, text, plan, receipt, selection_seed)
    disallowed = next(((key, term) for key, options in _UNSUPPORTED.items()
                       if (term := _terms(text, options, ignore_negated=True))), None)
    if disallowed:
        receipt["unsupported"] = {disallowed[0]: disallowed[1]}
        return no_match("图库仅覆盖 PUBG PC 徒步第三人称实机画面，此指令超出覆盖范围。",
                        "The library covers PUBG PC on-foot third-person gameplay; this view is outside its coverage.")
    path = manifest_path(dataset)
    if not path.is_file():
        return no_match("此工作区未安装 PUBG 实机截图库。", "The PUBG screenshot library is not installed for this workspace.")
    catalog = json.loads(path.read_bytes())
    receipt["library_version"] = catalog["library_version"]
    frames = catalog["frames"]
    blocked = set(catalog["excluded_recordings"])
    ids = [f["id"] for f in frames]
    if (catalog["game"] != "pubg" or not frames or len(ids) != len(set(ids)) or
            any(f["recording_id"] in blocked or f["platform"] != "PC" or f["camera"] != "tpp_on_foot" for f in frames)):
        raise ValueError("PUBG 参考图库的游戏、视角或来源索引无效。")
    matches = {tag: term for tag, (_, vocab) in _TERMS.items() if (term := _terms(text, vocab, ignore_negated=True))}
    hud_requested = not _terms(text, _HIDE_HUD)
    mode = "training" if "training" in matches else "match"
    receipt.update(game="pubg", camera="tpp_on_foot", mode=mode, hud_guidance=hud_requested, matched_terms=matches)
    if policy == "random":
        pool = sorted(frames, key=lambda f: f["id"])
        seed = str(selection_seed or hashlib.sha256(text.encode()).hexdigest())
        chosen = random.Random(seed).choice(pool)
        receipt.update(selection_seed=seed, pool=[f["id"] for f in pool])
        reason = f"从 {len(pool)} 张 PUBG 实机截图中固定种子等概率抽取「{chosen['title']}」。"
        reason_en = f"Uniform seeded selection from {len(pool)} PUBG gameplay frames: {chosen['title_en']}."
    else:
        pool = [f for f in frames if f["mode"] == mode]
        if not pool:
            return no_match("图库中没有对应游戏模式的截图。", "No screenshot matches the requested game mode.")
        ranking = []
        for f in pool:
            tags = [t for t in f["tags"] if t in matches]
            ranking.append({"id": f["id"], "score": sum(_TERMS[tag][0] for tag in tags), "matched_tags": tags})
        ranking.sort(key=lambda row: (-row["score"], _PREFERRED.index(row["id"]) if row["id"] in _PREFERRED else len(_PREFERRED), row["id"]))
        best = ranking[0]
        chosen = next(f for f in pool if f["id"] == best["id"])
        evidence = ", ".join(matches[t] for t in best["matched_tags"])
        reason = f"选择「{chosen['title']}」作为 PUBG PC 徒步第三人称参考。"
        reason_en = f"Selected {chosen['title_en']} for PUBG PC on-foot third-person gameplay."
        if evidence:
            reason += f"画面与指令中的「{evidence}」匹配。"
            reason_en += f" Matching brief terms: {evidence}."
        else:
            reason += "场景没有进一步匹配，采用该模式的默认机位样本。"
            reason_en += " No finer scene match; using this mode's default camera example."
        receipt.update(ranking=ranking, selection_basis="matched_scene" if evidence else "camera_default")
    if not hud_requested:
        reason += "指令要求隐藏 HUD，仅参考镜头与渲染。"
        reason_en += " The brief hides HUD; use only camera and rendering cues."
    raw = _registered_png(path, chosen)
    return raw, {**receipt, "status": "selected", "selected_id": chosen["id"], "reason": reason, "reason_en": reason_en,
                 "sha256": chosen["sha256"], "source_url": chosen["source_url"], "recording_id": chosen["recording_id"],
                 "title": chosen["title"], "title_en": chosen["title_en"], "client_version": chosen["build"],
                 "source_mode": chosen["mode"], "source_hud": chosen["hud"], "hud_layout": chosen["hud_layout"],
                 "attribution": catalog["attribution"], "license": catalog["license"]}
