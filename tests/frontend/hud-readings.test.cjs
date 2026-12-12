const test = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const vm = require("node:vm");

function setup() {
  const c = {id: "scene", width: 400, height: 200, after_sha256: "a".repeat(64)};
  const state = {cases: [c], activeId: c.id, route: "workspace",
    config: {hud_readings_available: true, hud_readings_model: "reviewer"}};
  const context = vm.createContext({state, packId: "one", TextEncoder, Blob, icon: () => "",
    getCase: () => state.cases.find(i => i.id === state.activeId), mediaUrl: url => url,
    h: value => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll('"', "&quot;"), render() {}});
  for (const name of ["annotation-export.js", "hud-readings.js"]) {
    vm.runInContext(readFileSync(join(__dirname, "../../frontend", name), "utf8"), context);
  }
  const report = {case_id: c.id, image_sha256: c.after_sha256, image_size: [400, 200], model: "reviewer",
    fields: [{key: "money", value: 0, raw_text: "$0", status: "observed"},
      {key: "active_weapon", value: null, status: "unreadable"},
      {key: "armor", value: null, status: "not_visible"}]};
  return {context, state, c, report};
}

test("a partial detail pass keeps the discovered fields and exposes an explicit retry", () => {
  const {context, c, report} = setup();
  c.hud_readings = {...report, detail_status: "partial"};
  const panel = context.hudPanel(c);
  assert.match(panel, /部分区域尚未读完/);
  assert.match(panel, /data-act="read-hud"/);
  assert.match(panel, /\$0/);
});

test("HUD panel reads once per frame, retains zero and displays distinct missing states", async () => {
  const {context, c, report} = setup();
  let calls = 0, complete;
  context.post = (url, body) => {
    assert.equal(url, "/api/annotations/hud");
    assert.equal(body.case_id, c.id);
    assert.equal(body.after_sha256, c.after_sha256);
    calls++;
    return new Promise(r => {complete = r;});
  };
  const first = context.readHud();
  await context.readHud();
  assert.equal(calls, 1);
  complete({case: {...c, hud_readings: report}});
  await first;
  const html = context.hudPanel(c);
  assert.match(html, /data-export-hud="scene"/);
  assert.match(html, /\$0</);
  assert.match(html, /无法辨认/);
  assert.match(html, /未显示/);
});

test("stale HUD responses cannot populate another pack; failed HUD readings offer retry", async () => {
  const {context, state, c, report} = setup();
  let complete;
  context.post = () => new Promise(r => {complete = r;});
  const request = context.readHud();
  const other = {...c};
  state.cases = [other];
  context.packId = "two";
  complete({case: {...c, hud_readings: report}});
  await request;
  assert.equal(other.hud_readings, undefined);
  context.post = async () => {throw new Error("Temporary error");};
  await context.readHud();
  assert.match(context.hudPanel(other), /Temporary error/);
  assert.match(context.hudPanel(other), /重试读取/);
  delete state.config.hud_readings_available;
  assert.equal(context.hudPanel(other), "");
});

test("generated frames distinguish unread, empty and unreadable HUDs while preserving unknown object labels", () => {
  const {context, c, report} = setup();
  Object.assign(c, {source_kind: "generated_scene", has_object_reference: false, objects: []});
  assert.match(context.hudPanel(c), /data-hud-panel open/);
  assert.match(context.hudPanel(c), /这张成图尚未读取 HUD。/);
  c.hud_readings = {...report, fields: [report.fields[2]]};
  const empty = context.hudPanel(c);
  assert.match(empty, /未发现可标注的 HUD 字段。/);
  assert.match(empty, /data-hud-visible-count[^>]*>0</);
  c.hud_readings = {...report, fields: [report.fields[1]]};
  assert.match(context.hudPanel(c), /data-hud-visible-count[^>]*>1</);
  assert.doesNotMatch(context.hudPanel(c), /未发现可标注/);
  assert.equal(context.FrameExport.inspect(c).status, "unlabeled");
});

test("a racing clock, repeated markers and a nitrous gauge stay visible and exportable together", async () => {
  const {context, c, report} = setup();
  c.hud_readings = {...report, fields: [
    {key:"race_timer", value:135.64, raw_text:"02:15.64", status:"observed"},
    {key:"nitro_gauge", value:true, raw_text:"", status:"observed"},
    ...["marker_1","marker_2"].map(owner => ({key:"rival_distance", owner, value:"45m", raw_text:"45m", status:"observed"}))
  ]};
  const html = context.hudPanel(c);
  assert.match(html, /02:15\.64/);
  assert.match(html, /氮气表/);
  assert.equal((html.match(/data-hud-field="rival_distance"/g) || []).length, 2);
  const file = context.FrameExport.hudFile(c);
  assert.deepEqual(JSON.parse(await file.blob.text()).fields, c.hud_readings.fields);
});

test("discovered inventory fields retain their panel, repeated owners, pixel evidence and partial readings", async () => {
  const {context, c, report} = setup();
  c.after_url = "/media/scene/after?pack=one";
  c.hud_readings = {...report, screen_type:"equipment_shop", screen_label_zh:"装备商店",
    regions:[{id:"items", label:"Items", label_zh:"商品", bbox_xyxy:[10,10,300,190]}],
    fields:[
      ...["Gloves", "Boots"].map((owner, i) => ({key:"item_cost", label:"Unit price", label_zh:"单价",
        region_id:"items", owner, field_type:"number", status:"observed", raw_text:"0", value:0,
        region:"top_left", context_text:"<Coins>", bbox_xyxy:[50,20+i*40,90,40+i*40]})),
      {key:"owned_badge", label:"Owned", region_id:"items", field_type:"component", status:"observed",
        evidence_type:"icon", raw_text:"", value:true, bbox_xyxy:[110,20,120,30]},
      {key:"shop_notice", label:"Shop notice", region_id:"items", field_type:"text", status:"unreadable",
        raw_text:"S…", value:null, bbox_xyxy:[12,100,78,111]},
    ]};
  const html = context.hudPanel(c);
  assert.match(html, /data-hud-visible-count[^>]*>4</);
  assert.equal((html.match(/class="hud-region"/g) || []).length, 1);
  assert.equal((html.match(/data-hud-field="item_cost"/g) || []).length, 2);
  for (const s of ["Equipment shop", "装备商店", "商品", "单价", "Unit price", "Gloves", "Boots", "&lt;Coins>",
    "[50, 20, 90, 40) px", 'viewBox="44 14 52 32"', 'href="/media/scene/after?pack=one"', "Owned",
    "可辨片段", "S…", "无法辨认"]) assert.ok(html.includes(s), s);
  assert.doesNotMatch(html, /<Coins>|未显示|弹匣弹药/);
  const file = await context.FrameExport.hudFile(c).blob.text();
  assert.deepEqual(JSON.parse(file), c.hud_readings);
  c.hud_readings.fields[0].bbox_xyxy[2] = 401;
  assert.equal(context.FrameExport.hudReport(c), null);
});

test("dense discovered regions start compact and machine-style display labels read as words", () => {
  const {context, c, report} = setup();
  c.hud_readings = {...report, screen_type:"shop_menu", regions:[{id:"grid", label:"item_grid"}],
    fields:Array.from({length:24}, (_, i) => ({key:"item_cost", label:"item_price", region_id:"grid",
      owner:"Item " + i, field_type:"number", status:"observed", raw_text:"35", value:35}))};
  const html = context.hudPanel(c);
  assert.match(html, /<details class="hud-region"><summary><span data-i18n-skip>Item grid</);
  assert.match(html, />Item price</);
  assert.match(html, /data-hud-visible-count[^>]*>24</);
});

test("PUBG component visibility, zero kills and roster names display and download without object boxes", async () => {
  const {context, state, c, report} = setup();
  state.config.hud_reader_revision = 3;
  Object.assign(c, {source_kind: "generated_scene", has_object_reference: false, objects: []});
  c.hud_readings = {...report, fields: [
    {key: "local_kills", value: 0, raw_text: "0", status: "observed"},
    {key: "minimap", value: true, raw_text: "", status: "observed"},
    {key: "squad_member", owner: "roster_row_2", value: "Gamma", raw_text: "Gamma", status: "observed"},
    {key: "squad_roster", value: true, raw_text: "", status: "observed"},
  ]};
  assert.match(context.hudPanel(c), /更新 HUD 标注/);
  c.hud_readings.reader_revision = 3;
  const html = context.hudPanel(c);
  assert.doesNotMatch(html, /更新 HUD 标注/);
  assert.match(html, /data-hud-visible-count[^>]*>4</);
  for (const item of ["小地图", "可见", "队列第 2 行", "队伍列表", "Gamma", "本地玩家击杀数", ">0<"])
    assert.ok(html.includes(item), item);
  assert.match(html, /data-act="export-hud"/);
  const download = context.FrameExport.hudFile(c);
  assert.equal(download.filename, "scene-hud.json");
  assert.deepEqual(JSON.parse(await download.blob.text()), c.hud_readings);
  c.hud_readings.fields[1].key = "local_kills";
  assert.throws(() => context.FrameExport.hudFile(c));
});
