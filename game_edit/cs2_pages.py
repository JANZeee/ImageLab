"""Page families and visible control roles for CS2 intent and reference verification."""
import re

FAMILIES = {
    "01-main-menu": "main_menu", "02-matchmaking": "selection", "03-premier-veto": "selection",
    "04-loadout": "selection", "05-inventory-inspect": "selection", "06-settings": "settings",
    "07-buy-menu": "shop", "08-live-round": "gameplay", "09-scoreboard": "results",
    "10-match-results": "results",
}
FIELDS = {
    "01-main-menu": ("navigation_entry", "active_tab", "primary_action"),
    "02-matchmaking": ("queue_state", "elapsed_queue_time", "cancel_action"),
    "03-premier-veto": ("pick_or_ban_state", "map_choice", "selection_clock", "team_turn"),
    "04-loadout": ("slot_family", "selected_slot", "equipped_item"),
    "05-inventory-inspect": ("item_name", "finish", "inspect_action"),
    "06-settings": ("option_label", "option_value", "active_settings_tab"),
    "07-buy-menu": ("player_balance", "item_name", "item_price", "buy_countdown"),
    "08-live-round": ("round_timer", "team_score", "health", "ammo_clip", "ammo_reserve"),
    "09-scoreboard": ("team_score", "participant", "kills", "deaths", "assists"),
    "10-match-results": ("winning_team", "final_score", "result_heading", "continue_action"),
}
CUES = {
    "01-main-menu": ("main menu", "home screen", "title screen", "start menu", "主菜单", "开始菜单", "启动主界面", "游戏首页"),
    "02-matchmaking": ("matchmaking queue", "matchmaking screen", "queue in progress", "searching for a match",
                       "finding a match", "queue timer", "匹配队列", "匹配中", "正在匹配", "排队界面", "匹配等待", "匹配页面"),
    "03-premier-veto": ("premier veto", "premier map pick", "map pick", "map veto", "map ban", "pick/ban",
                        "pick and ban", "选禁地图", "地图禁选", "禁图", "禁选地图", "选图倒计时", "地图投票", "优先模式选图"),
    "04-loadout": ("equipment loadout", "loadout page", "loadout screen", "loadout menu", "loadout",
                   "装备配置", "装备搭配", "出装配置", "武器配装", "配装界面", "装备栏页面"),
    "05-inventory-inspect": ("inventory-item inspect", "inventory inspect", "item inspect", "inspect screen",
                             "item inspection", "inspect item", "3d item viewer", "物品检视", "物品检视页",
                             "库存检视", "库存预览", "道具检视", "检视界面", "物品详情"),
    "06-settings": ("settings page", "settings menu", "settings screen", "audio settings", "video settings", "options menu",
                    "settings tab", "settings", "设置页", "设置菜单", "设置界面", "音频设置", "视频设置", "游戏设置", "设置"),
    "07-buy-menu": ("buy menu", "buy screen", "purchase menu", "purchase grid", "购买菜单", "购买界面", "购买面板",
                    "买枪界面", "购买轮盘", "买枪菜单", "回合购买"),
    "08-live-round": ("live round", "live match", "in-game hud", "active five-a-side match", "active round",
                      "player pov", "first-person gameplay", "gameplay", "实战画面", "实战回合", "对局中",
                      "第一人称游玩", "第一人称对战", "战斗画面", "对战画面", "实机游玩", "spectator view", "spectator mode",
                      "death camera", "round won", "round win banner", "warmup", "warm-up", "观战界面", "热身", "回合结束横幅", "死亡视角"),
    "09-scoreboard": ("in-match scoreboard", "scoreboard", "scoreboard overlay", "记分板", "计分板", "对战积分表", "对局计分表"),
    "10-match-results": ("match results", "end-of-match", "post-match", "victory screen", "defeat screen", "final results", "final scoreboard",
                         "结果页", "赛后", "结算", "胜利界面", "战败界面", "最终比分页"),
}
QUERIES = dict(zip(FAMILIES, ("main menu", "matchmaking", "map veto", "loadout", "inspect",
                              "settings", "buy menu", "gameplay", "scoreboard", "match results")))
TABS = {"audio":("audio","sound settings","音频","声音","音量"),
        "video":("video","graphics","display settings","视频","画面设置","画质","分辨率"),
        "crosshair":("crosshair","准星","準星"),"controls":("keyboard","keybinds","controls","按键","键位","键鼠","键盘"),
        "game":("game tab","game settings tab","游戏选项"),"network":("network","网络设置")}
STAGES = {"round_end":("round won","round lost","round win banner","round-end banner","end of round","end-of-round","round end","round over",
                       "回合胜利","回合结束","回合失败","回合获胜","回合落败"),
          "warmup":("warmup","warm-up","warm up","热身"),"spectating":("spectating","spectator view","spectator mode","观战"),
          "death_camera":("death camera","deathcam","killcam","death screen","死亡视角","死亡画面"),
          "freeze_time":("freeze time","freezetime","round start countdown","冻结时间","冻结阶段")}
CUES["08-live-round"] = tuple(dict.fromkeys((*CUES["08-live-round"], *(cue for terms in STAGES.values() for cue in terms))))


def live_stage(text,match,*,default=None):
    text = _positive(text)
    found = sorted((m.start(),stage) for stage,cues in STAGES.items() for cue in cues if (m:=match(text,cue)))
    if found:
        return found[0][1]
    if any(match(text,cue) for cue in ("active round","round in progress","match in progress",
                                       "live match","active five-a-side match","第一人称进行中","回合进行中")):
        return "active_round"
    return default


def settings_tab(text, match):
    text = _positive(text)
    explicit = sorted((m.start(),tab) for tab,terms in TABS.items() for term in terms
                      if (m:=match(text,term)) and (
                          re.search(r"\bactive\s+$|当前(?:选项卡)?\s*$",text[:m.start()])
                          or re.match(r"\s*(?:settings\b|设置)",text[m.end():])))
    if explicit:
        return explicit[0][1]
    hits = {tab for tab,terms in TABS.items() if any(match(text,t) for t in terms)}
    return next(iter(hits)) if len(hits)==1 else None


def _positive(text):
    return re.sub(r"\b(?:no|not|without|avoid|excluding)\s+[^.;!?\n]*?(?=\b(?:but|instead|show|render|depict)\b|[.;!?\n]|$)"
                  r"|(?:不要|不显示|排除|隐藏|没有)[^，。；\n]*?(?=但|而是|改为|[，。；\n]|$)", " ", text)


def intent_cues(text,subtype,match):
    positive = _positive(text)
    hits = sorted((m.start(), -len(m[0]), m[0]) for cue in CUES.get(subtype,()) if (m:=match(positive,cue)))
    selected, end = [],-1
    for start,neg_length,term in hits:
        if start >= end and term not in selected:
            selected.append(term)
            end = start - neg_length
    return selected[:4]


def infer(text, match):
    """Identify the visible page; menu overlays take precedence over a background round."""
    text = _positive(text)
    hits = [(m.start(), -len(term), slug) for slug, cues in CUES.items()
            for term in cues if (m := match(text, term))]
    if not hits:
        return None
    # These are other pages a player can actually open. A plausible live scene
    # in the background does not make an unsupported overlay a live-round screenshot.
    unsupported = ("pause menu", "loading screen", "accept match popup", "steam market",
                   "inventory grid", "match found popup", "暂停菜单", "加载界面", "接受比赛弹窗", "社区市场")
    if any(match(text, cue) for cue in unsupported):
        return None
    overlay = [h for h in hits if h[2] != "08-live-round"]
    return min(overlay or hits)[2]
