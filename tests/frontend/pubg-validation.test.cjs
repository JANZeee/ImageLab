"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const {webcrypto} = require("node:crypto");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const vm = require("node:vm");

const code = file => readFileSync(join(__dirname, "../../frontend", file), "utf8");
function setup(globals = {}) {
  const ui = vm.createContext({FrameI18n:{add(){}}, state:{config:{pubg_validation_available:true}},
    packId:"test", h:v=>String(v).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll('"',"&quot;"),
    mediaUrl:v=>v || "", safeUrl:v=>v, icon:()=>"", crypto:webcrypto, ...globals});
  vm.runInContext(code("pubg-validation.js"), ui);
  return ui;
}

test("PUBG scope follows the saved brief and edit origin, with negation and Unicode normalization", () => {
  const ui = setup();
  for (const item of [{generation:{prompt:"ＰＵＢＧ 草地"}}, {generation_origin:{prompt:"PUBG_PC gameplay"}},
    {instruction:"给绝地求生画面加背包"}, {title:"PlayerUnknown’s Battlegrounds"}])
    assert.match(ui.pubgPanel({...item,id:"x",after_sha256:"123"}), /data-pubg-validation/);
  for (const prompt of ["CS2 gameplay","不要 PUBG","avoid PUBG","apubgmobile"])
    assert.equal(ui.mentionsPubg(prompt), false);
});

test("report keeps brief and fidelity judgments separate, restricts evidence to valid frame boxes", () => {
  const ui = setup(), c = {id:"f",after_sha256:"sha",after_url:"/media/f/after?pack=test"};
  const report = {case_id:"f",after_sha256:"sha",status:"completed",brief:"PUBG",intent:{status:"pass",reason:"Brief met"},
    fidelity:{status:"fail",reason:"HUD collision"},reference:{source_url:"javascript:alert(1)",title:"<title>"},
    checks:{hud_duplicate:{status:"fail",reason:"Repeated widget",evidence:[
      {component:"ammo",region:"bottom",observation:"<text>",box_1000:[300,600,500,720]},
      {component:"bad",region:"",observation:"",box_1000:[-10,0,1200,500]}]}}};
  assert.throws(()=>ui.bindPubgReport({...c,after_sha256:"old"},report),/报告与当前/);
  const markup = ui.pubgReportView(c, ui.bindPubgReport(c,report));
  assert.match(markup,/data-pubg-axis="intent"[\s\S]*?data-verdict="pass"/);
  assert.match(markup,/data-pubg-axis="fidelity"[\s\S]*?data-verdict="fail"/);
  assert.match(markup,/data-pubg-check="hud_duplicate" open/);
  assert.match(markup,/left:30%;top:60%;width:20%;height:12%/);
  assert.equal((markup.match(/class="pubg-box"/g) || []).length,1);
  assert.match(markup,/&lt;text>/); assert.doesNotMatch(markup, /javascript:/);
});

test("opting into a PUBG review does not create a different paid drawing request", async () => {
  const requests = [];
  const ui = setup({postModelEdit:async(_form,_route,payload)=>{requests.push(payload);return {case:{id:"x"}};}});
  vm.runInContext(code("scene-generation.js"),ui);
  const field = value=>({value});
  const f={dataset:{},elements:{prompt:field("PUBG 深林"),preset_id:field(""),title:field(""),aspect_ratio:field("16:9"),
    reference_mode:field("text"),reference_frame:field("upload"),pubg_validation:{checked:true,disabled:false}}};
  await ui.submitSceneGeneration(f);
  f.elements.pubg_validation.checked=false;
  await ui.submitSceneGeneration(f);
  assert.equal(requests[0].pubg_validation,true);
  assert.equal(requests[0].request_id,requests[1].request_id);
  assert.ok(!Object.hasOwn(requests[1],"pubg_validation"));
});
