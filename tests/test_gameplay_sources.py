from hashlib import sha256
from io import BytesIO
from time import monotonic
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from PIL import Image

from game_edit import gameplay_sources as sources


CDN = "https://images.steamusercontent.com/ugc/123/" + "A" * 40 + "/"
ITEM = "https://steamcommunity.com/sharedfiles/filedetails/?id="


def jpeg(color):
    stream = BytesIO()
    Image.new("RGB", (640, 360), color).save(stream, "JPEG")
    return stream.getvalue()


def card(app, item="123", kind="Screenshot", image=CDN, url=None):
    return (
        f'<div class="apphub_Card" data-appid="{app}" data-publishedfileid="{item}" '
        f'data-modal-content-url="{url or ITEM + item}"><div class="apphub_CardContentType">{kind}</div>'
        f'<img class="apphub_CardContentPreviewImage" src="{image}?imw=1024">'
        '<div class="apphub_CardContentTitle">In race</div>'
        '<div class="apphub_CardContentAuthorName"><a>Test &amp; Driver</a></div></div>'
    )


def details(uploaded, cdn=CDN):
    return (f'<title>Steam Community :: Screenshot</title><meta property="og:image" content="{cdn}?imw=512">'
            '<a href="https://steamcommunity.com/app/730/screenshots/" class="apphub_sectionTab active ">'
            f'Screenshots</a><div class="detailsStatRight">{uploaded} @ 1:00pm</div>').encode()


class GameplaySourcesTests(unittest.TestCase):
    def test_moba_and_tower_defense_resolve_aliases_and_query_their_own_gallery(self):
        for game, alias, chinese, app, topic, query in (
            ("dota2", "Dota 2", "刀塔2", 570, "lane", "private testcase in a lane"),
            ("btd6", "Bloons TD 6", "气球塔防6", 960090, "round", "private testcase from round 10"),
        ):
            with self.subTest(game=game):
                self.assertEqual(sources.canonical_game(chinese), game)
                gallery = f"https://steamcommunity.com/app/{app}/screenshots/"
                def fetch(url, **kwargs):
                    if url.startswith(gallery):
                        self.assertEqual(parse_qs(urlsplit(url).query)["searchText"], [topic])
                        self.assertNotIn("private", url)
                        return card(app).encode()
                    if url == CDN:
                        return jpeg("red")
                    self.fail("Unexpected URL: " + url)
                with patch.object(sources, "_fetch", side_effect=fetch):
                    [(row, normalized)] = sources.search_gameplay(alias, query=query, limit=1)
                self.assertEqual((row["game"], row["app_id"]), (game, app))
                self.assertEqual(row["sha256"], sha256(normalized).hexdigest())

    def test_asphalt_terrain_precedes_generic_race_and_empty_search_falls_back_to_driving(self):
        looked_up = []

        def fetch(url, **_):
            if url == CDN:
                return jpeg("red")
            topic = parse_qs(urlsplit(url).query).get("searchText", [""])[0]
            looked_up.append(topic)
            if topic == "desert":
                return b""
            if topic == "starting grid":
                return card(1815780, "124").replace("In race", "Start the season").encode()
            self.assertEqual(topic, "drift")
            return card(1815780).replace("In race", "Drifting").encode()

        query = "Private XYZ, desert dune kart on a track at a starting grid, race gameplay."
        with patch.object(sources, "_fetch", side_effect=fetch):
            [(meta, _)] = sources.search_gameplay("asphalt", query=query, limit=1)
        self.assertEqual(looked_up, ["desert", "starting grid", "drift"])
        self.assertEqual(meta["search_terms_attempted"], looked_up)
        self.assertEqual(meta["search_term"], "drift")
        self.assertEqual(meta["source_url"], ITEM + "123")

    def test_explicit_map_takes_priority_over_terrain_and_terrain_words_are_game_specific(self):
        self.assertEqual(sources._search_topics("asphalt", "Osaka downtown racing nitro"),
                         ["osaka", "city", "nitro", ""])
        self.assertEqual(sources._search_topics("asphalt", "沙丘上的漂移"), ["desert", "drift", ""])
        self.assertEqual(sources._search_topics("apex", "desert drift"), [""])

    def test_live_search_uses_public_term_and_binds_original_pixels_to_correct_card(self):
        raw = jpeg("orange")
        calls = []

        def fetch(url, **_):
            calls.append(url)
            if "steamcommunity.com/app/" in url:
                return (card(730, "120") + card(1815780, "121", "Artwork") +
                        card(1815780, "122", url=ITEM + "77") + card(1815780)).encode()
            self.assertEqual(url, CDN)
            return raw

        with patch.object(sources, "_fetch", side_effect=fetch):
            [(meta, png)] = sources.search_gameplay("Asphalt Legends", query="secret-user-code Osaka", limit=1)
        self.assertEqual(len(calls), 2)
        self.assertEqual(parse_qs(urlsplit(calls[0]).query)["searchText"], ["osaka"])
        self.assertNotIn("secret", str(calls))
        self.assertEqual((meta["source_url"], meta["author"], meta["discovery"]),
                         (ITEM + "123", "Test & Driver", "live_game_hub"))
        self.assertEqual(meta["image_url"], CDN)
        self.assertEqual(meta["source_sha256"], sha256(raw).hexdigest())
        self.assertEqual(meta["sha256"], sha256(png).hexdigest())
        self.assertEqual(Image.open(BytesIO(png)).size, (meta["width"], meta["height"]))

    def test_cs2_card_requires_correct_detail_image_and_post_release_date(self):
        app = "https://steamcommunity.com/app/730/screenshots/"
        for date, media, accepted in (("26 Sep, 2023", CDN, False), ("27 Sep, 2023", CDN, True),
                                      ("27 Sep, 2023", CDN.replace("A", "B"), False)):
            with self.subTest(date=date, media=media):
                def fetch(url, **_):
                    if url.startswith(app):
                        return card(730).encode()
                    if url == ITEM + "123&l=english":
                        return details(date, media)
                    if url == CDN:
                        return jpeg("blue")
                    self.fail(url)
                with patch.object(sources, "_fetch", side_effect=fetch):
                    if accepted:
                        [(meta, _)] = sources.search_gameplay("Counter-Strike 2", limit=1)
                        self.assertEqual(meta["uploaded_at"], "2023-09-27")
                    else:
                        with self.assertRaises(sources.GameplaySourceError):
                            sources.search_gameplay("Counter-Strike 2", limit=1)

    def test_hash_pinned_anchor_requires_live_bytes_and_keeps_separate_discovery(self):
        anchor = jpeg("green")
        raw = jpeg("blue")
        calls = []

        def fetch(url, **_):
            calls.append(url)
            if "steamcommunity.com/app/" in url:
                return card(1815780).encode()
            return raw if url == CDN else anchor

        for pin, expected in ((sha256(anchor).hexdigest(), ["revalidated_research_anchor", "live_game_hub"]),
                              ("0" * 64, ["live_game_hub"])):
            calls.clear()
            with patch.dict(sources._ANCHORS, {"asphalt": ("8888", pin)}), patch.object(sources, "_fetch", side_effect=fetch):
                rows = sources.search_gameplay("asphalt")
                self.assertEqual([meta["discovery"] for meta, _ in rows], expected)
                self.assertEqual(len(calls), 3)

    def test_repeated_pixels_are_returned_once(self):
        raw = jpeg("blue")
        def fetch(url, **_):
            return (card(1815780) + card(1815780, "124")).encode() if "steamcommunity.com/app/" in url else raw
        with patch.object(sources, "_fetch", side_effect=fetch):
            rows = sources.search_gameplay("asphalt", limit=3)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0]["source_url"], ITEM + "123")

    def test_invalid_games_and_non_gameplay_payloads_fail_closed(self):
        for url in (CDN.replace("https:", "http:"), CDN + "?x=1", CDN + "#x",
                    CDN.replace(".com/", ".com.evil.example/"), CDN.replace(".com/", ".com:443/"),
                    CDN.replace("images.", "user:password@images."), CDN.replace("ugc/", "other/"), ""):
            self.assertFalse(sources._image_url(url))
        with patch.object(sources, "_fetch") as fetch:
            for game, limit in (("https://example.org", 1), ("asphalt", 0), ("asphalt", 4)):
                with self.assertRaises(ValueError):
                    sources.search_gameplay(game, limit=limit)
            fetch.assert_not_called()
        with self.assertRaises(sources.GameplaySourceError):
            sources._prepare_image(b"not an image")
        for size in ((400, 225), (480, 800), (4000, 300)):
            data = BytesIO()
            Image.new("RGB", size, "black").save(data, "PNG")
            with self.assertRaisesRegex(sources.GameplaySourceError, "尺寸"):
                sources._prepare_image(data.getvalue())
        with self.assertRaisesRegex(sources.GameplaySourceError, "超时"):
            sources._fetch(CDN, deadline=monotonic() - 1, limit=10)

    def test_rate_limit_does_not_retry_or_return_fabricated_references(self):
        with patch.object(sources, "_fetch", side_effect=sources._SteamRateLimited("429")) as fetch:
            with self.assertRaisesRegex(sources.GameplaySourceError, "429"):
                sources.search_gameplay("asphalt", query="race")
            self.assertEqual(fetch.call_count, 1)

    def test_fetch_caps_bytes_and_will_not_follow_redirects(self):
        with patch.object(sources, "build_opener") as builder:
            opener = builder.return_value
            opener.open.return_value = BytesIO(b"12345")
            with self.assertRaisesRegex(sources.GameplaySourceError, "读取上限"):
                sources._fetch(CDN, deadline=monotonic() + 2, limit=4)
            handler, = builder.call_args.args
            self.assertIsInstance(handler, sources._NoRedirect)
            self.assertIsNone(handler.redirect_request(None, None, 302, None, None, "http://localhost"))
