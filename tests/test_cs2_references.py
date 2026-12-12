import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from game_edit import cs2_references as cs2
from game_edit import page_plan, reference_library as lib, scene_generation
from game_edit.catalog import Catalog,digest


class CS2ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = lib.cs2_manifest_path(self.root)
        self.path.parent.mkdir(parents=True)
        (self.root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.app = Catalog(self.root,self.root / "runs")
        self.prompt = "CS2 audio settings page"
        self.png = self.image("blue")
        self.set_index([])

    def image(self,color,compress=6):
        data = BytesIO()
        Image.new("RGB",(480,270),color).save(data,format="PNG",compress_level=compress)
        return data.getvalue()

    def frame(self,role="generation",suffix="a",raw=None,**updates):
        raw = raw if raw is not None else self.png
        file = ("audit/" if role == "audit" else "frames/") + suffix + ".png"
        row = {"game":"cs2","role":role,"id":suffix,"file":file,"page_type":"settings","subtype":"06-settings",
               "title":"Audio settings","size":[480,270],"sha256":digest(raw),
               "source_url":f"https://example.org/{suffix}","image_url":f"https://media.esports.gg/{suffix}.jpg",
               "origin_group":suffix,"attribution":"credit " + suffix,"license":"fixture","tags":[]}
        folder = self.path.parent / file
        folder.parent.mkdir(parents=True,exist_ok=True)
        folder.write_bytes(raw)
        return {**row,**updates}

    def set_index(self,frames):
        self.path.write_text(json.dumps({"game":"cs2","frames":frames,"library_version":"fixture"}))

    def test_ten_intents_and_mismatch_controls(self):
        briefs = Path(__file__).resolve().parents[1]/"experiments/cs2-pages-10/briefs.json"
        if not briefs.is_file():
            self.skipTest("Requires the optional CS2 page-study fixture")
        for row in json.loads(briefs.read_bytes()):
            with self.subTest(page=row["slug"]):
                self.assertEqual(page_plan.classify(row["prompt"])["page_subtype"],row["slug"])
        for prompt,page in (("CS2 live round with no scoreboard or buy menu","08-live-round"),
                            ("CS2 主菜单，有设置按钮","01-main-menu"),("CS2 控制角色游玩，打开回合购买菜单","07-buy-menu"),
                            ("CS2 match results page including a final scoreboard","10-match-results"),
                            ("CS2 live round with a pause menu",None),("CS2 inventory grid",None),
                            ("CS2 物品检视页面","05-inventory-inspect")):
            self.assertEqual(page_plan.classify(prompt).get("page_subtype"),page,prompt)
        corrected = page_plan.classify(self.prompt,override={"page_type":"selection","page_subtype":"04-loadout"})
        self.assertEqual(corrected["page_subtype"],"04-loadout")
        with self.assertRaises(ValueError):
            page_plan.classify("PUBG settings",override={"page_subtype":"06-settings"})

    def test_library_hit_specific_tab_default_and_network_opt_out(self):
        self.set_index([self.frame()])
        with patch.object(cs2,"_discover",side_effect=AssertionError("unexpected network")):
            for p in ("CS2 settings page","CS2 音频设置"):
                raw,selection = lib.select_reference(self.root,p,"auto")
                self.assertEqual(raw,self.png)
                self.assertEqual((selection["role"],selection["reference_tab"]),("generation","audio"))
            for p in ("CS2 video settings","CS2 准星设置","CS2 按键设置"):
                self.assertIsNone(lib.select_reference(self.root,p,"random")[0])
            self.assertNotIn("preview_url",scene_generation.reference_preview(self.app,{"prompt":self.prompt,"reference_policy":"none"}))
            self.assertNotIn("preview_url",scene_generation.reference_preview(self.app,{"prompt":"CS2 pause menu"}))
            self.path.unlink()
            self.assertEqual(lib.select_reference(self.root,self.prompt,"auto")[1]["cache_status"],"unregistered_library")

    def test_audit_identity_and_reencoded_pixels_never_reach_draw(self):
        audit = self.frame("audit","held",origin_group="steam-user:7777",attribution="Reviewer / Steam Community")
        alias = self.frame(suffix="encoded",raw=self.image("blue",0))
        author = self.frame(suffix="name",raw=self.image("red"),attribution="Reviewer")
        url = self.frame(suffix="url",raw=self.image("green"),source_url=audit["source_url"]+"?lang=cn")
        profile = self.frame(suffix="profile",raw=self.image("brown"),author_profile="https://steamcommunity.com/profiles/7777")
        self.set_index([audit,alias,author,url,profile])
        self.assertNotEqual(alias["sha256"],audit["sha256"])
        self.assertIsNone(lib.select_reference(self.root,self.prompt,"random")[0])
        # The published capture is resized and saved as a lossy JPEG, with all
        # identifiers changed before it is decoded into our PNG data format.
        jpeg = BytesIO()
        Image.open(BytesIO(self.png)).resize((720,405)).save(jpeg,format="JPEG",quality=72)
        normalized,dimensions = cs2.gameplay_sources._prepare_image(jpeg.getvalue())
        recompressed = self.frame(suffix="jpeg",raw=normalized,size=list(dimensions))
        self.set_index([audit,recompressed])
        self.assertIsNone(lib.select_reference(self.root,self.prompt,"random")[0])
        self.set_index([audit,alias,author,url,profile,self.frame(suffix="valid",raw=self.image("yellow"))])
        self.assertEqual(lib.select_reference(self.root,self.prompt,"auto")[1]["selected_id"],"valid")

    def test_missing_file_network_verification_and_repair_of_broken_cache(self):
        row = self.frame()
        self.set_index([row])
        (self.path.parent / row["file"]).unlink()
        self.enterContext(patch.object(cs2,"gemini_key",return_value="test"))
        self.enterContext(patch.object(cs2.gameplay_sources,"_items",return_value=iter(())))
        self.enterContext(patch.object(cs2.gameplay_sources,"_fetch",return_value=self.png))
        verify = self.enterContext(patch.object(cs2,"_verify",return_value={
            "page":"06-settings","settings_tab":"audio","authentic_capture":True,"clear":True,"visible_evidence":"Audio sliders"}))
        def get():
            return lib.select_reference(self.root,self.prompt,"auto")[1]["cache_status"]
        self.assertEqual((get(),get()),("online_filled","cache_hit"))
        self.assertEqual(verify.call_count,1)
        entry = next((self.path.parent/"cache").rglob("entry.json"))
        (entry.parent / json.loads(entry.read_bytes())["file"]).write_bytes(b"broken")
        self.assertEqual((get(),get()),("online_filled","cache_hit"))
        entry.write_bytes(b"{")
        self.assertEqual((get(),get()),("online_filled","cache_hit"))
        self.assertEqual(verify.call_count,3)

    def test_mismatched_online_settings_tab_and_image_are_rejected(self):
        image = self.image("orange")
        row = self.frame("audit","hold",raw=self.png)
        self.set_index([row])
        self.enterContext(patch.object(cs2,"gemini_key",return_value="test"))
        def source(*args,**kwargs):
            for k in ("one","two"):
                yield {"game":"cs2","role":"generation","subtype":"06-settings","source_url":"https://example.org/"+k,
                       "origin_group":k,"attribution":k,"license":"fixture","discovery":"live_game_hub",
                       "image_url":"https://media.esports.gg/"+k}
        self.enterContext(patch.object(cs2,"_sources",side_effect=source))
        self.enterContext(patch.object(cs2.gameplay_sources,"_fetch",side_effect=[self.image("blue",0),image]))
        self.enterContext(patch.object(cs2,"_verify",return_value={"page":"06-settings","settings_tab":"audio",
            "authentic_capture":True,"clear":True,"visible_evidence":"Audio sliders"}))
        raw,record = lib.select_reference(self.root,"CS2 video settings","auto")
        self.assertIsNone(raw)
        self.assertEqual([r["status"] for r in record["online_attempts"]],["held_out_pixels","page_unconfirmed"])
        self.assertFalse(list((self.path.parent/"cache").rglob("entry.json")))

    def test_live_stage_restricts_library_online_and_cached_candidates(self):
        default = "CS2 first-person gameplay"
        end = "CS2 gameplay with a round won banner"
        row = self.frame(subtype="08-live-round",page_type="gameplay",title="Round win",live_stage="round_end")
        self.set_index([row])
        self.assertIsNone(lib.select_reference(self.root,default,"random")[0])
        self.assertEqual(lib.select_reference(self.root,end,"auto")[1]["reference_live_stage"],"round_end")
        self.assertEqual(page_plan.classify("CS2 warmup gameplay")["live_stage"],"warmup")
        self.assertEqual(page_plan.classify("CS2 active round, without a round win banner")["live_stage"],"active_round")
        self.assertEqual(page_plan.classify("CS2 spectator view")["live_stage"],"spectating")
        for state in ("round_end","freeze_time"):
            self.assertEqual(scene_generation.plan_preview(self.app,{"prompt":"CS2 " + state})["page_plan"]["live_stage"],state)
        with patch.object(cs2,"gemini_key",return_value="test"),patch.object(cs2,"_sources",return_value=iter([
                {**row,"discovery":"live_game_hub"}])),patch.object(cs2.gameplay_sources,"_fetch",return_value=self.png),patch.object(
                cs2,"_verify",return_value={"page":"08-live-round","clear":True,"authentic_capture":True,
                    "visible_evidence":"Visible radar", "live_stage":"active_round", "round_end_banner_visible":True,
                    "stage_evidence":"RAUNT KAZANILDI"}):
            self.assertEqual(lib.select_reference(self.root,default,"auto")[1]["online_attempts"][0]["status"],
                             "round_stage_mismatch")
        entry = self.path.parent/"cache/08-live-round/active_round/entry.json"
        (entry.parent/"frames").mkdir(parents=True)
        (entry.parent/row["file"]).write_bytes(self.png)
        entry.write_text(json.dumps({**row,"visual_review":{"page":"08-live-round","clear":True,"authentic_capture":True}}))
        self.assertIsNone(lib.select_reference(self.root,default,"random")[0])

    def test_forward_reason_cites_positive_intent_and_verified_frame_coverage(self):
        state = "Two sections of volume and voice controls."
        self.set_index([self.frame(page_state=state)])
        selection = lib.select_reference(self.root,"CS2 settings page, no scoreboard","auto")[1]
        self.assertEqual(selection["eligible_count"],1)
        self.assertEqual(selection["intent_cues"],["settings page"])
        self.assertEqual(selection["reference_evidence"],state)
        self.assertIn("当前仅一张",selection["reason"])
        self.assertEqual(selection["tab_match"],"unspecified")

    def test_steam_rate_limit_throttles_subsequent_empty_catalog_requests(self):
        self.enterContext(patch.object(cs2,"gemini_key",return_value="test"))
        hub = self.enterContext(patch.object(cs2.gameplay_sources,"_items",side_effect=cs2.gameplay_sources._SteamRateLimited("429")))
        self.assertEqual(lib.select_reference(self.root,self.prompt,"auto")[1]["online_attempts"][0]["status"],"rate_limited")
        second = lib.select_reference(self.root,self.prompt,"auto")[1]
        self.assertEqual(second["status"],"no_match")
        self.assertIn("冷却",second["online_attempts"][0]["reason"])
        self.assertEqual(hub.call_count,1)
