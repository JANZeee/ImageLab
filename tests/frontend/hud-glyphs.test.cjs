"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

const glyph = vm.createContext({FrameI18n:{add(){}}});
vm.runInContext(fs.readFileSync(path.join(__dirname,"../../frontend/hud-glyphs.js"),"utf8"),glyph);
const frame = {id:"pubg",after_sha256:"frame-hash",width:1264,height:848,label_revision:"r1"};
const slot = {id:"squad_slot_1",kind:"squad_slot",bbox_xyxy:[25,713,36,726],text:"1",apply:true};
const unresolved = {id:"equipment",kind:"equipment_key",bbox_xyxy:[1073,778,1082,789],text:"",apply:false};
const report = {id:"inspection",case_id:frame.id,image_sha256:frame.after_sha256,
  regions:[{id:slot.id,bbox_xyxy:slot.bbox_xyxy,expected_text:"1",observed_text:"I",status:"mismatch"}]};
const native = value => JSON.parse(JSON.stringify(value));

test("scaled preview and pixel loupe map pointer positions to final-frame half-open coordinates", () => {
  const rect = {left:10,top:20,width:632,height:424};
  assert.deepEqual(native(glyph.glyphPoint(26,380,rect,[0,0,1264,848])),[32,720]);
  const crop = glyph.glyphLoupe(slot.bbox_xyxy,1264,848);
  assert.deepEqual(native(crop),[12,700,49,739]);
  assert.deepEqual(native(glyph.glyphPoint(26,55,{left:0,top:0,width:74,height:78},crop)),[25,728]);
  assert.deepEqual(native(glyph.glyphPoint(-10,900,rect,[0,0,1264,848])),[0,848]);
  assert.deepEqual(native(glyph.glyphBounds([36,726],[25,713])),slot.bbox_xyxy);
});
test("unknown equipment text stays blank in the inspection and is excluded from repairs", () => {
  const inspected = native(glyph.glyphRequest(frame,[slot,unresolved],false,report));
  assert.deepEqual(inspected.regions[1],{id:"equipment",bbox_xyxy:unresolved.bbox_xyxy});
  const saved = native(glyph.glyphRequest(frame,[slot,unresolved],true,report));
  assert.deepEqual(saved.regions,[{id:slot.id,kind:"squad_slot",bbox_xyxy:slot.bbox_xyxy,text:"1"}]);
  assert.equal(saved.annotation_revision,"r1"); assert.equal(saved.inspection_id,report.id);
  assert.throws(() => glyph.glyphRequest(frame,[{...unresolved,apply:true}],true,report),/16/);
});
test("repair requests retain only inspections for the same frame, region and expected text", () => {
  assert.equal(glyph.glyphReportForFrame(frame,report),report);
  assert.throws(() => glyph.glyphReportForFrame({...frame,after_sha256:"other"},report),/不符/);
  for (const row of [{...slot,text:"2"},{...slot,bbox_xyxy:[26,713,36,726]},{...slot,id:"changed"}])
    assert.equal(glyph.glyphRequest(frame,[row],true,report).inspection_id,undefined);
  assert.equal(glyph.glyphRequest({...frame,after_sha256:"other"},[slot],true,report).inspection_id,undefined);
});
test("invalid glyph sizes, unsupported text, and overlapping repairs stop before sending", () => {
  assert.throws(() => glyph.glyphRequest(frame,[{...slot,bbox_xyxy:[25,713,26,714]}],true),/像素/);
  assert.throws(() => glyph.glyphRequest(frame,[{...slot,text:"9"}],true),/序号/);
  assert.throws(() => glyph.glyphRequest(frame,[slot,{...slot,id:"other"}],true),/重叠/);
  assert.throws(() => glyph.glyphRequest(frame,[{...slot,id:"binding",text:"?"}],true),/16/);
});
