const test = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const ctx = vm.createContext({FrameI18n:{add(){}, t:x=>x}, h:x=>String(x), icon:()=>""});
for (const file of ["hud-readings.js", "human-review.js"]) {
  vm.runInContext(readFileSync(path.join(__dirname, "../../frontend", file), "utf8"), ctx);
}
const copy = v => JSON.parse(JSON.stringify(v));

test("library cards distinguish pending, approved, excluded and stale reviews while leaving new images unmarked", () => {
  assert.equal(ctx.humanReviewCardStatus({}), "");
  for (const status of ["pending", "approved", "rejected"]) {
    assert.match(ctx.humanReviewCardStatus({human_review:{status}}), new RegExp('data-review-state="' + status + '"'));
  }
  assert.match(ctx.humanReviewCardStatus({human_review:{status:"pending", stale:true}}), /data-review-state="stale">需重新审核/);
});

test("reviewed readings distinguish zero, absent, unreadable, icons and the seconds value of a timer", () => {
  const base = {key:"round_timer", status:"observed", region:"top_center", evidence_type:"text", raw_text:"0:30", value:30, unit:"s"};
  const apply = (changes, key = "round_timer") => ctx.humanReviewHudValue({...base, key}, ...changes);
  assert.equal(apply(["observed", "top_center", "text", "01:09"]).value, 69);
  assert.equal(apply(["observed", "bottom_center", "text", "0"], "health").value, 0);
  assert.equal(apply(["observed", "top_right", "text", "2 Kills"], "local_kills").value, 2);
  assert.equal(apply(["observed", "middle_left", "text", "42 alive"], "alive_total").value, 42);
  assert.equal(apply(["observed", "bottom_right", "icon", "rifle"], "active_weapon").value, "rifle");
  assert.equal(apply(["observed", "bottom_right", "icon", ""], "minimap").value, true);
  assert.equal(apply(["unreadable", "top_right", "text", "?"], "score_right").value, null);
  assert.deepEqual(copy(apply(["not_visible", "top_left", "text", "82"])),
    {...base, status:"not_visible", raw_text:"", value:null, region:null, evidence_type:null});
  assert.throws(() => apply(["observed", "middle_center", "text", "?:42"]));
  assert.throws(() => apply(["observed", "", "text", "3"]));
  assert.equal(base.value, 30);
});

test("HUD reclassification keeps source immutable and object edits reject inverted or out-of-frame boxes", () => {
  const fields = values => ({querySelector(selector) {
    const key = selector.slice("[data-field=".length, -1).replaceAll('"',"");
    if (!(key in values)) return null;
    return {value:String(values[key]), valueAsNumber:Number(values[key])};
  }});
  const source = {key:"score_right", value:42, raw_text:"42", unit:"points"};
  const labels = {key:"alive_total", visibility:"observed", region:"top_right", evidence:"text", reading:"42"};
  const result = ctx.humanReviewEditedValue(fields(labels), {kind:"hud", source});
  assert.equal(result.key, "alive_total");
  assert.equal(result.value, 42);
  assert.equal(source.key, "score_right");
  const object = {kind:"object", source:{id:"p1", category:"player", bbox_xyxy:[1,2,50,100], attributes:{color:"red"}}};
  const coords = {category:"rider", box0:10, box1:0, box2:110, box3:80, attributes:'{"color":"blue"}'};
  const frame = {width:120,height:100};
  assert.deepEqual(copy(ctx.humanReviewEditedValue(fields(coords),object,frame)),
    {id:"p1", category:"rider", bbox_xyxy:[10,0,110,80], attributes:{color:"blue"}});
  assert.throws(() => ctx.humanReviewEditedValue(fields({...coords,box0:114}),object,frame));
  assert.throws(() => ctx.humanReviewEditedValue(fields({...coords,box3:101}),object,frame));
  assert.throws(() => ctx.humanReviewEditedValue(fields({...coords,attributes:"[]"}),object,frame));
  assert.equal(object.source.category,"player");
});

test("reviewers can edit discovered values and instance owners without losing the source location", () => {
  const source = {key:"quest_progress", label:"Objectives", field_type:"ratio", region:"middle_left",
    region_id:"quest_panel", owner:"Quest 1", bbox_xyxy:[8,40,30,54], raw_text:"1/3", value:1,
    status:"observed", evidence_type:"text"};
  const row = {kind:"hud", source, value:source};
  const editor = ctx.humanReviewFields(row, []);
  assert.match(editor, /input[^>]*data-field="key"[^>]*value="quest_progress"/);
  assert.match(editor, /input[^>]*data-field="owner"[^>]*value="Quest 1"/);
  assert.match(ctx.humanReviewRow(row, 0), /Objectives/);
  const values = {key:"quest_steps", owner:"Quest 2", visibility:"observed", region:source.region,
    evidence:"text", reading:"0/3"};
  const controls = {querySelector(selector) { return {value:values[selector.match(/"([^"]+)"/)[1]]}; }};
  assert.deepEqual(copy(ctx.humanReviewEditedValue(controls, row)),
    {...source, key:"quest_steps", owner:"Quest 2", value:0, raw_text:"0/3"});
  for (const [type, raw, value] of [["text", "R&D", "R&D"], ["number", "-1,234.50", -1234.5],
    ["timer", "1:04.2", 64.2], ["component", "", true]]) {
    const edited = ctx.humanReviewHudValue({...source, field_type:type}, "observed", source.region,
      type === "component" ? "icon" : "text", raw);
    assert.equal(edited.value, value);
  }
});
