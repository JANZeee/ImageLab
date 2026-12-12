"""Look up public player screenshots by Steam game, with verified item provenance."""

from datetime import date, datetime, timezone
from hashlib import sha256
from html import unescape
from html.parser import HTMLParser
from http.client import HTTPException
from io import BytesIO
import json
from pathlib import Path
import re
import time
from urllib.parse import urlencode, urlsplit
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from PIL import Image, ImageOps


class GameplaySourceError(RuntimeError):
    """No usable reference was retrieved within the search budget."""


class _SteamRateLimited(GameplaySourceError):
    """Stop requesting the rate-limited service immediately."""


_GAMES = {"cs2": 730, "pubg": 578080, "apex": 1172470, "asphalt": 1815780, "dota2": 570, "btd6": 960090}
_PUBLIC_FRAMES = json.loads(Path(__file__).with_name("gameplay_references.json").read_bytes())
_ALIASES = {
    "counter strike 2": "cs2", "counterstrike 2": "cs2", "绝对武力2": "cs2",
    "pubg battlegrounds": "pubg", "playerunknown s battlegrounds": "pubg", "绝地求生": "pubg",
    "apex legends": "apex", "apex英雄": "apex",
    "asphalt 9": "asphalt", "asphalt 9 legends": "asphalt", "asphalt legends": "asphalt",
    "asphalt legends unite": "asphalt", "狂野飙车9": "asphalt",
    "dota 2": "dota2", "刀塔2": "dota2", "刀塔 2": "dota2",
    "bloons td 6": "btd6", "bloons td6": "btd6", "气球塔防6": "btd6", "气球塔防 6": "btd6",
}
# Only non-private, game-specific search terms can leave the workbench.
_TERMS = {
    "cs2": ("dust ii", "dust 2", "dust2", "mirage", "inferno", "ancient", "anubis", "overpass", "nuke", "vertigo", "train", "office", "gameplay"),
    "pubg": ("erangel", "miramar", "sanhok", "vikendi", "taego", "deston", "rondo", "karakin", "gameplay"),
    "apex": ("olympus", "world's edge", "kings canyon", "storm point", "broken moon", "district", "gameplay"),
    "asphalt": ("san francisco", "shanghai", "cairo", "scotland", "himalayas", "osaka", "nevada"),
    "dota2": ("lane", "river", "tower", "rune", "ward", "gameplay"),
    "btd6": ("monkey meadow", "chimps", "round", "bloons", "gameplay"),
}
# Steam searches player captions. A precise terrain query can be empty; driving
# terms retrieve other in-race candidates whose terrain still needs visual review.
_ASPHALT_TERRAINS = {
    "desert": ("desert", "deserts", "dune", "dunes", "cacti", "cactus", "sand banks", "沙漠", "沙丘", "仙人掌"),
    "snow": ("snow", "snowy", "glacier", "雪地", "积雪"),
    "canyon": ("canyon", "canyons", "峡谷"),
    "coast": ("coast", "coastal", "waterfront", "海岸", "沿海"),
    "city": ("city", "urban", "downtown", "城市", "市区"),
}
_ASPHALT_DRIVING = {
    "drift": ("drift", "drifting", "漂移"),
    "nitro": ("nitro", "氮气"),
    "jump": ("jump", "jumping", "jump ramp", "飞跃", "跳台"),
    "starting grid": ("starting grid", "start stripe", "starting line", "起跑线", "发车格"),
}
_MAX_IMAGE = 10 * 1024 * 1024
_CS2_RELEASE = date(2023, 9, 27)  # The same Steam App ID previously hosted CS:GO.
# Previously inspected gameplay in experiments/five-game-closure and experiments/multigen-fidelity.
# The public gallery is queried each time, and the CDN must return the verified original bytes.
_ANCHORS = {
    "cs2": ("3793602083", "b3df6e0400868b5142221d37e2a92899fdda489ee0c21d42e01101626dc229e8"),
    "pubg": ("1344044872", "4d1f6dde0fbde0b769bd6d51948bc17f25bf06eb136111911bb6243749810350"),
    "apex": ("3849974766", "60203bdf3195f34bb85cf61643003f553ad50fc2a7b2a85cf15f0fab42b2c887"),
    "asphalt": ("3846296719", "e6604c70d39044b34cd3cffd70eb36273a1184c1c1b7ceaeab3b34c4eb99fd44"),
    "dota2": ("3827011147", "40e5e260004f013165632680013aa67a0feb730a91d053fee8924a354306f98e"),
    "btd6": ("3840381524", "46a9ccfef58d7949c12044beb65d2dc4465e88d6f827b97b502dae8c1ee5d08f"),
}
_ANCHOR_MEDIA = {
    "cs2": "17612275864093841082/FC7437227EDC1D83971119E17C72536A2C4CB88E",
    "pubg": "920298038393399219/6169343390D03C24D8CF85821F7E6D099AAAEF77",
    "apex": "14550024192669931770/84089AD012166A51737CAA7C4AC1DD8B3EE4923A",
    "asphalt": "15099173137792628532/B1CAFAE1670A664C19B8B4DEE729649298FC1974",
    "dota2": "16783474236605051715/5D42F205DF0178D7E5F7C7E3272BAEE1A1909C4A",
    "btd6": "16204115956040273419/DB1EA0F9C913DAF429BF30A520C18D60F040586A",
}


def supported_games():
    return [*_GAMES, *_PUBLIC_FRAMES]


def canonical_game(game):
    if not isinstance(game, str):
        raise ValueError("请选择支持的游戏。")
    for key, item in _PUBLIC_FRAMES.items():
        if game.strip().casefold() in (key, item["game"].casefold()):
            return key
    slug = " ".join(re.sub(r"[^\w\s]", " ", game.casefold()).split())
    slug = _ALIASES.get(slug, slug)
    if slug not in _GAMES:
        raise ValueError("请选择列表中有实机截图来源的游戏。")
    return slug


def _search_topics(game, query):
    words = query[:8000].casefold()
    def mentions(term):
        return bool(re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", words))

    specific = next((term for term in _TERMS[game] if mentions(term)), "")
    if game != "asphalt":
        return [specific, ""] if specific else [""]
    terrain = next((term for term, aliases in _ASPHALT_TERRAINS.items() if any(map(mentions, aliases))), "")
    action = next((term for term, aliases in _ASPHALT_DRIVING.items() if any(map(mentions, aliases))), "")
    if specific or terrain or action:
        # At most three focused gallery queries before the unfiltered hub. Drift
        # is a fallback for driving evidence, never a claim about the reference map.
        return list(dict.fromkeys(t for t in (specific, terrain, action, "drift") if t))[:3] + [""]
    generic = next((term for term in ("race", "gameplay") if mentions(term)), "")
    return [generic, ""] if generic else [""]


class _ScreenshotCards(HTMLParser):
    """Read only cards explicitly labelled Screenshot in the requested app's hub."""

    def __init__(self, app_id):
        super().__init__(convert_charrefs=True)
        self.app_id = app_id
        self.cards = {}
        self.card = None
        self.depth = 0
        self.field = None
        self.field_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if tag == "a" and self.card is not None and self.field == "author":
            link = attrs.get("href") or ""
            if re.fullmatch(r"https://steamcommunity\.com/(?:id|profiles)/[\w-]+/?",link):
                self.card["author_profile"] = link
        if tag == "img" and self.card is not None and "apphub_CardContentPreviewImage" in classes:
            self.card["image"] = (attrs.get("src") or "").partition("?")[0]
        if tag != "div":
            return
        if "apphub_Card" in classes:
            self.card = None
            self.depth = 0
            self.field = None
            item_id = attrs.get("data-publishedfileid", "")
            page_url = f"https://steamcommunity.com/sharedfiles/filedetails/?id={item_id}"
            if (attrs.get("data-appid") == str(self.app_id) and re.fullmatch(r"[0-9]{1,20}", item_id)
                    and attrs.get("data-modal-content-url") == page_url):
                self.card = {"item_id": item_id, "kind": "", "title": "", "author": "", "image": ""}
        if self.card is None:
            return
        self.depth += 1
        for css, field in (("apphub_CardContentType", "kind"), ("apphub_CardContentTitle", "title"), ("apphub_CardContentAuthorName", "author")):
            if css in classes:
                self.field, self.field_depth = field, self.depth

    def handle_data(self, data):
        if self.card is not None and self.field:
            self.card[self.field] = (self.card[self.field] + data)[:240]

    def handle_endtag(self, tag):
        if tag != "div" or self.card is None:
            return
        if self.depth == self.field_depth:
            self.field = None
        self.depth -= 1
        if not self.depth:
            if self.card["kind"].strip() == "Screenshot":
                self.cards[self.card["item_id"]] = self.card
            self.card = None


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _fetch(url, *, deadline, limit):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise GameplaySourceError("截图检索已超时。")
    req = Request(url, headers={"User-Agent": "RAZERImageLab/1.0", "Accept-Encoding": "identity"})
    try:
        with build_opener(_NoRedirect()).open(req, timeout=min(6.0, remaining)) as response:
            data = bytearray()
            while len(data) <= limit:
                if time.monotonic() > deadline:
                    raise GameplaySourceError("截图检索已超时。")
                chunk = response.read(min(64 * 1024, limit + 1 - len(data)))
                if not chunk:
                    return bytes(data)
                data.extend(chunk)
    except HTTPError as exc:
        exc.close()
        if exc.code == 429:
            raise _SteamRateLimited("Steam 正在限制截图请求，请稍后重试。") from exc
        raise GameplaySourceError(f"Steam 截图资源返回 HTTP {exc.code}。") from exc
    except (OSError, HTTPException) as exc:
        raise GameplaySourceError("未能从 Steam 获取玩家截图。") from exc
    raise GameplaySourceError("Steam 截图资源超过读取上限。")


def _image_url(url):
    if not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return (parts.scheme == "https" and parts.netloc == "images.steamusercontent.com"
            and not parts.query and not parts.fragment and bool(re.fullmatch(r"/ugc/[0-9]+/[a-fA-F0-9]{40}/?", parts.path)))


def _prepare_image(raw):
    try:
        with Image.open(BytesIO(raw), formats=("PNG", "JPEG", "WEBP")) as im:
            if (im.width * im.height > 24_000_000 or im.width < 480 or im.height < 270
                    or not 1 <= im.width / im.height <= 4):
                raise GameplaySourceError("截图尺寸不适合画面对照。")
            rgb = ImageOps.exif_transpose(im).convert("RGB")
            rgb.thumbnail((1600, 1100), Image.Resampling.LANCZOS)
            output = BytesIO()
            rgb.save(output, format="PNG")
            return output.getvalue(), rgb.size
    except (ValueError, OSError, Image.DecompressionBombError) as exc:
        raise GameplaySourceError("玩家截图无法解码。") from exc


def _items(game, term, deadline, include_anchor):
    app_id = _GAMES[game]
    base = f"https://steamcommunity.com/app/{app_id}/screenshots/"
    search_url = base + "?" + urlencode({"l": "english", "browsefilter": "mostrecent", "searchText": term})
    cards = _ScreenshotCards(app_id)
    cards.feed(_fetch(search_url, limit=1024 * 1024, deadline=deadline).decode("utf-8", errors="replace"))
    candidates = list(cards.cards.values())
    if game == "asphalt" and " " in term:
        # Steam sometimes returns a match to just "start" for "starting grid".
        # Without the phrase in the caption, prefer the next targeted search.
        candidates = [card for card in candidates if term in card["title"].casefold()]
    candidates = candidates[:6]
    if include_anchor:
        candidates.insert(0, {"item_id": _ANCHORS[game][0], "anchor": True, "title": "", "author": "",
                              "image": "https://images.steamusercontent.com/ugc/" + _ANCHOR_MEDIA[game] + "/"})
    for card in candidates:
        item_id = card["item_id"]
        page_url = f"https://steamcommunity.com/sharedfiles/filedetails/?id={item_id}"
        if not _image_url(card["image"]):
            continue
        meta = {"game": game, "app_id": app_id, "provider": "steam_community_screenshots", "item_id": item_id,
                "source_url": page_url, "image_url": card["image"], "title": card["title"].strip(),
                "author": card["author"].strip(), "search_url": search_url, "search_term": term,
                "discovery": "revalidated_research_anchor" if card.get("anchor") else "live_game_hub"}
        if card.get("author_profile"):
            meta["author_profile"] = card["author_profile"]
        if card.get("anchor") or game != "cs2":
            # The hub binds app, item permalink, media URL and author in a single screenshot card.
            # CS2 live cards need an additional date check because CS:GO used the same hub.
            yield meta
            continue
        try:
            page = _fetch(page_url + "&l=english", limit=1024 * 1024, deadline=deadline).decode("utf-8", errors="replace")
        except _SteamRateLimited:
            raise
        except GameplaySourceError:
            if time.monotonic() >= deadline:
                break
            continue
        # Steam displays the active app section and independently identifies the image on the item page.
        poster = re.search(r'<meta\s+property="og:image"\s+content="([^"]+)"', page)
        image_url = unescape(poster[1]).partition("?")[0] if poster else ""
        title = re.search(r'<title>Steam Community :: Screenshot(?: :: ([^<]*))?</title>', page)
        if (not _image_url(image_url) or card.get("image", image_url) != image_url or not title or
                not re.search(rf'<a href="{re.escape(base)}" class="apphub_sectionTab active\s*"', page)):
            continue
        stats = re.findall(r'<div class="detailsStatRight">([^<]*)</div>', page)
        dates = (re.fullmatch(r"(\d{1,2}) ([A-Z][a-z]{2})(?:, (\d{4}))? @ .+", text.strip()) for text in stats)
        posted = next((entry for entry in dates if entry), None)
        if not posted:
            continue
        months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
        try:
            upload_date = date(int(posted[3] or datetime.now(timezone.utc).year), months.index(posted[2]) + 1, int(posted[1]))
        except ValueError:
            continue
        if upload_date < _CS2_RELEASE:
            continue
        meta["uploaded_at"] = upload_date.isoformat()
        yield meta


def search_gameplay(game: str, *, query: str = "", limit: int = 2) -> list[tuple[dict, bytes]]:
    """Return traceable online candidates. Gameplay suitability is judged by the visual reviewer."""
    game = canonical_game(game)
    if type(limit) != int or not 1 <= limit <= 3 or not isinstance(query, str):
        raise ValueError("实机对照每次可检索一至三张候选截图。")
    deadline = time.monotonic() + 24
    if game in _PUBLIC_FRAMES:
        frame = _PUBLIC_FRAMES[game]
        raw = _fetch(frame["source_url"], deadline=deadline, limit=_MAX_IMAGE)
        if sha256(raw).hexdigest() != frame["original_sha256"]:
            raise GameplaySourceError("公开实机截图已变化，无法按冻结版本校对。")
        png, (width, height) = _prepare_image(raw)
        return [({"game": game, "provider": "project_gallery", "title": frame["game"],
                  "source_url": frame["page"], "image_url": frame["source_url"], "width": width, "height": height,
                  "discovery": "pinned_public_frame", "source_sha256": frame["original_sha256"],
                  "sha256": sha256(png).hexdigest(), "retrieved_at": datetime.now(timezone.utc).isoformat()}, png)]
    found, seen, image_hashes = [], set(), set()
    attempts = 0
    last_error = None
    tried = []
    for topic in _search_topics(game, query):
        tried.append(topic)
        try:
            for meta in _items(game, topic, deadline, include_anchor=limit > 1 and not found):
                if meta["item_id"] in seen:
                    continue
                seen.add(meta["item_id"])
                attempts += 1
                try:
                    raw = _fetch(meta["image_url"], limit=_MAX_IMAGE, deadline=deadline)
                    source_sha = sha256(raw).hexdigest()
                    if meta["discovery"] == "revalidated_research_anchor" and source_sha != _ANCHORS[game][1]:
                        raise GameplaySourceError("参考截图内容已更改，原始图像校验失败。")
                    png, (width, height) = _prepare_image(raw)
                except _SteamRateLimited:
                    raise
                except GameplaySourceError as exc:
                    last_error = exc
                    if attempts >= 6:
                        break
                    continue
                pixel_sha = sha256(png).hexdigest()
                if pixel_sha not in image_hashes:
                    image_hashes.add(pixel_sha)
                    meta.update(sha256=pixel_sha, source_sha256=source_sha, width=width, height=height,
                                retrieved_at=datetime.now(timezone.utc).isoformat(), search_terms_attempted=list(tried))
                    found.append((meta, png))
                if len(found) == limit:
                    return found
                if attempts >= 6:
                    break
        except GameplaySourceError as exc:
            last_error = exc
            if isinstance(exc, _SteamRateLimited):
                break
        if attempts >= 6 or time.monotonic() >= deadline:
            break
    if not found:
        if last_error:
            raise last_error
        raise GameplaySourceError("此游戏暂无可核实的玩家截图，请稍后重试。")
    return found
