"""Plan page-level composition and annotation targets before the draw. No observed values live here."""
import re
import unicodedata
from . import cs2_pages

VERSION = 1


# More specific page cues take priority over elements named inside a page, e.g.
# "main menu with a settings button" describes the menu, not the settings screen.
_CUES = {
    "main_menu": ("main menu", "title menu", "title screen", "start menu", "home screen", "start screen", "主菜单", "开始菜单", "开始界面", "标题画面", "标题页"),
    "results": ("race results", "match results", "battle results", "results page", "results screen", "result screen", "results", "post-race", "post-match", "race standings", "victory screen", "results table", "leaderboard", "debrief", "结算", "赛后", "战后统计", "排行榜"),
    "settings": ("settings page", "settings screen", "settings menu", "settings window", "options dialog", "options window", "difficulty settings", "game options", "settings", "设置页", "设置界面", "设置窗口", "选项菜单", "设置"),
    "shop": ("item shop", "shop window", "shop page", "shop screen", "storefront", "shop", "purchase list", "buy trains", "buy vehicles", "build vehicles", "build trains", "vehicle purchase", "vehicle procurement", "train purchase", "recruit units", "recruit unit", "recruit dialog", "recruitment dialog", "recruitment window", "recruit list", "recruitment", "招募", "采购", "购买列表", "商城", "商店"),
    "selection": ("character selection", "kart selection", "kart selection screen", "track selection", "scenario selection", "campaign selection", "level selection", "character select", "kart select", "choose a kart", "campaign list", "scenario list", "selection screen", "selection menu", "选择页", "关卡选择", "赛道选择", "角色选择", "战役选择", "选车界面"),
    "gameplay": ("gameplay", "game play", "in-game race", "in-race", "mid-race", "race in progress", "active race", "playing", "battlefield", "tactical map", "battle screen", "overworld", "in-game map", "transport network", "transport map", "world view", "city view", "simulation view", "main map", "main game view", "in game exploration", "live match", "in battle", "game world", "heads-up display", "HUD", "实机游玩", "游玩", "战斗", "对战", "战场", "比赛中", "竞速", "战局", "运营地图", "经营画面"),
}
_FIELDS = {
    "main_menu": ("menu_title", "menu_entry", "selected_entry"),
    "results": ("result_heading", "participant", "rank", "score_or_time"),
    "settings": ("option_label", "option_value", "selected_tab"),
    "shop": ("item_name", "item_price", "selected_item", "available_currency"),
    "selection": ("choice_name", "selected_choice", "choice_attribute", "action_button"),
    "gameplay": ("visible_status", "world_object", "native_readout"),
    "unknown": (),
}
_TARGETS = {
    ("supertuxkart", "gameplay"): ("lap", "position", "item_slot", "kart"),
    ("supertuxkart", "results"): ("rank", "racer_name", "finish_time"),
    ("openttd", "shop"): ("vehicle_name", "purchase_cost", "running_cost", "vehicle_speed"),
    ("openttd", "gameplay"): ("date", "company_funds", "vehicle", "station"),
    ("wesnoth", "shop"): ("unit_type", "recruit_cost", "available_gold", "selected_unit"),
    ("wesnoth", "gameplay"): ("turn", "gold", "unit_type", "health", "experience"),
}
_FLAT_WORLD = {"wesnoth", "openttd", "stepmania", "crawl", "mindustry", "freeciv", "supertux", "hedgewars", "thepowdertoy", "endlesssky"}
_WORLD_FIELDS = {"world_object", "kart", "vehicle", "station", "unit_type"}
_HIDDEN_HUD = re.compile(
    r"\b(?:no|without|hide|disable|hidden)\s+(?:(?:any|the|all|visible)\s+)*(?:hud|ui)\b"
    r"|\b(?:hud|ui)(?:[ -]free| (?:is )?(?:hidden|off|disabled))\b"
    r"|(?:无|没有|不要|隐藏|关闭|去掉|不显示)\s*(?:hud|ui|界面)"
)
_EXTRA_NAMES = {
    "lol": ("league of legends", "英雄联盟"),
    "fh5": ("forza horizon 5", "地平线5", "地平线 5", "極限競速 地平線"),
    "Cyberpunk 2077": ("cyberpunk2077", "赛博朋克2077", "赛博朋克 2077", "賽博朋克2077", "賽博朋克 2077"),
    "pubg": ("吃鸡", "絕地求生"),
    "supertuxkart": ("超级企鹅卡丁车", "super tux kart", "stk"),
    "wesnoth": ("韦诺之战", "韦诺之戰"),
}


def _normalized(text):
    return unicodedata.normalize("NFKC", text).casefold().replace("_", " ")


def _match(text, term):
    term = term.casefold()
    pattern = re.escape(term)
    if term.isascii():
        pattern = r"(?<![a-z0-9])" + pattern + r"(?![a-z0-9])"
    for hit in re.finditer(pattern, text):
        before, after = text[:hit.start()], text[hit.end():]
        if re.search(r"(?:without|exclude|excluding|avoid|no|not)(?:\s+(?:a|an|the|any))?\s+$|(?:不显示|不要|排除|不含|没有|隐藏|无)\s*$", before):
            continue
        if re.match(r"\s*(?:button|entry|shortcut|按钮|入口)", after):
            continue
        return hit
    return None


def classify_page(text):
    text = _normalized(text)
    hits = [(m.start(), -len(term), page) for page, terms in _CUES.items()
            for term in terms if (m := _match(text, term))]
    # Specific interface names take precedence over context such as "gameplay screenshot of a shop".
    pages = [h for h in hits if h[2] != "gameplay"]
    if pages:
        return min(pages)[2]
    # Infer unlabelled pages from multiple visible controls. One isolated number,
    # rank or price is common in ordinary gameplay and cannot identify an interface.
    controls = (
        ("results", ("名次|排名|rank|placing|place", "完赛|总用时|总成绩|冲线|finish time|total time|finished race", "车手|选手|玩家|driver|racer|entrant|participant")),
        ("shop", ("购买|采购|可招募|purchase|buy|hire|recruit", "造价|年费|价格|花费|price|cost|annual fee", "选择|选中|列表|挑选|选购|select|highlight|inspect|list")),
        ("main_menu", ("开始游戏|新游戏|新战役|new game|start game|new campaign", "读取存档|载入存档|退出游戏|load game|load saved game|quit game")),
        ("settings", ("分辨率|抗锯齿|画质|resolution|anti-aliasing|graphics quality", "切换|下拉|开关|调节|dropdown|toggle|slider")),
    )
    inferred = [page for page, groups in controls if all(re.search(group, text) for group in groups)]
    if len(inferred) == 1:
        return inferred[0]
    return min(hits)[2] if hits and not inferred else "unknown"


def validate_override(value):
    if not isinstance(value, dict) or not value or value.keys() - {"game", "page_type", "page_subtype"}:
        raise ValueError("生成计划只支持调整游戏和页面类型。")
    override = {}
    if "game" in value:
        game = value["game"]
        if not isinstance(game, str) or not re.fullmatch(r"[\w][\w .:'’&+()·：–-]{0,79}", game.strip()):
            raise ValueError("请输入有效的游戏名称（最多 80 个字符）。")
        override["game"] = game.strip()
    if "page_type" in value:
        if not isinstance(value["page_type"], str) or value["page_type"] not in _FIELDS:
            raise ValueError("请选择有效的页面类型。")
        override["page_type"] = value["page_type"]
    if "page_subtype" in value:
        subtype = value["page_subtype"]
        if (not isinstance(subtype, str) or subtype not in cs2_pages.FAMILIES
                or value.get("page_type", cs2_pages.FAMILIES[subtype]) != cs2_pages.FAMILIES[subtype]):
            raise ValueError("请选择与页面类型匹配的 CS2 子页面。")
        override["page_subtype"] = subtype
    return override


def classify(prompt, *, registered_games=None, override=None):
    from . import harness_policy
    from .game_memory import detect_game

    text = _normalized(prompt)
    override = {} if override is None else validate_override(override)
    game_text = _normalized(override["game"]) if "game" in override else text
    game = detect_game(game_text)
    if not game:
        aliases = dict(_EXTRA_NAMES)
        if harness_policy.enabled():
            from .style_catalog import ALIASES
            aliases.update(ALIASES)
        for key, terms in (registered_games or {}).items():
            aliases[key] = (*aliases.get(key, ()), key.replace("-", " "), key, *terms)
        # A registered library may also contain the bare slug. Respect the
        # title disambiguation already performed by detect_game above.
        named = {key for key, terms in aliases.items()
                 if any(term.casefold() != "asphalt" and _match(game_text, term) for term in (key, *terms))}
        game = next(iter(named)) if len(named) == 1 else override.get("game")
    page = classify_page(prompt)
    # An unspecified screenshot of a named game conventionally means its play view.
    # Any unsupported explicit interface remains unknown and gets no gameplay reference.
    if page == "unknown" and game and not re.search(r"menu|inventory|dialog|screen selection|lobby|loading|pause|page|菜单|背包|界面|大厅|载入|页面|暂停", text):
        page = "gameplay"
    subtype = cs2_pages.infer(text, _match) if game == "cs2" else None
    if "page_subtype" in override:
        if game != "cs2":
            raise ValueError("当前游戏不支持此 CS2 子页面。")
        subtype = override["page_subtype"]
    if subtype and ("page_type" not in override or override["page_type"] == cs2_pages.FAMILIES[subtype]):
        page = cs2_pages.FAMILIES[subtype]
    else:
        subtype = None
    page = override.get("page_type", page)
    world = "not_applicable"
    if page in {"gameplay", "unknown"}:
        world = "scene" if page == "gameplay" else "not_applicable"
    elif (any(_match(text, term) for term in ("world visible", "visible world", "over the battlefield", "over gameplay", "over the map", "over the track", "visible behind", "background gameplay", "背景可见", "可见战场", "底下的地图", "叠在", "叠加在"))
          or (page == "shop" and game in {"wesnoth", "openttd", "lol", "dota2"})):
        world = "visible_world"
    if any(_match(text, term) for term in ("dialog only", "only the dialog", "isolated dialog", "flat screen", "flat ui", "no world visible", "only ui", "full-screen shop", "fullscreen shop", "covering the entire screen", "纯界面", "仅窗口", "只显示窗口", "无场景", "纯平面", "全屏商城", "全屏商店")):
        world = "not_applicable"
    depth = "not_applicable" if game in _FLAT_WORLD else world
    fields = list(dict.fromkeys((*_FIELDS[page], *_TARGETS.get((game, page), ()), *cs2_pages.FIELDS.get(subtype, ()))))
    if page == "gameplay" and _HIDDEN_HUD.search(text):
        fields = [field for field in fields if field in _WORLD_FIELDS]
    tab = cs2_pages.settings_tab(text,_match) if subtype == "06-settings" else None
    return {"version": VERSION, "game": game, "page_type": page, **({"page_subtype": subtype} if subtype else {}),
            **({"page_variant":tab} if tab else {}),
            **({"live_stage":cs2_pages.live_stage(text,_match,default="active_round")} if subtype == "08-live-round" else {}),
            "fields": fields,
            "modalities": {"depth": depth, "semantic": world, "instances": world}}


def reader_guidance(plan):
    # Never pass expected values, the generation prompt, reference pixels or an upload's arbitrary keys.
    if not isinstance(plan, dict) or plan.get("page_type") not in _FIELDS:
        return ""
    fields = (*_FIELDS[plan["page_type"]], *_TARGETS.get((plan.get("game"), plan["page_type"]), ()),
              *cs2_pages.FIELDS.get(plan.get("page_subtype"), ()))
    if isinstance(plan.get("fields"), list):
        fields = tuple(field for field in fields if field in plan["fields"])
    if not fields:
        return ""
    return ("Inspection priorities, only for visible content compatible with the actual screen: "
            + ", ".join(dict.fromkeys(fields)) + ". Keep each literal with its visible row, item or widget. "
            "Discover additional visible fields. Never invent fields, text, owners or boxes to fill this list.")


def draw_guidance(plan):
    page = plan["page_type"]
    if page in {"gameplay", "unknown"}:
        return ""
    results = ""
    if page == "results":
        results = (" Give each global action a single control in its native toolbar or footer. "
                   "Check all corners before placing another copy of a camera, settings, spectate or continue action. "
                   "Use one consistent set of standings columns; repeat row-owned values only for their participants. "
                   "When timing gaps are printed, compute them consistently from the displayed times.")
    return ("Generate the requested " + page.replace("_", " ") + " as a complete in-game interface capture. "
            "Follow this page's navigation, hierarchy, type scale and row/column alignment. Keep each caption "
            "with its value and owner. Use the supplied reference, when present, for this page's composition "
            "and widget styling. Preserve the requested content and avoid extra gameplay overlays. "
            "When the page naturally contains them, make the following roles visually legible: "
            + ", ".join(plan["fields"]) + ". These are metadata roles; never print the role keys as labels." + results)
