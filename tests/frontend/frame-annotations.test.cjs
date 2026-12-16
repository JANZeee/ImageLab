"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const vm = require("node:vm");

const source = readFileSync(join(__dirname, "../../frontend/frame-annotations.js"), "utf8");
const frame = {id:"new-edit", after_sha256:"b".repeat(64), width:80, height:40};

function workbench(annotation, reading) {
  const output = {querySelectorAll: () => []};
  const panel = {isConnected:true};
  const hud = {};
  const requests = [];
  const ui = vm.createContext({
    FrameI18n: {add() {}, t: text => text},
    FrameExport: {hudReport: c => c.hud_readings?.image_sha256 === c.after_sha256 ? c.hud_readings : null},
    packId:"fixture", packUrl: path => path, URLSearchParams,
    $: selector => ({"[data-frame-annotations]":panel, "[data-frame-annotation-content]":output, "[data-hud-panel]":hud}[selector]),
    api: async path => {
      requests.push(path);
      return path.includes("/annotations/hud/") ? reading : {report:annotation};
    },
    renderOverlay() {}, h: text => String(text), icon: () => "", hudPanel: c => "Speed " + c.hud_readings.fields[0].raw_text,
  });
  vm.runInContext(readFileSync(join(__dirname,"../../frontend/annotation-options.js"),"utf8"), ui);
  vm.runInContext(source, ui);
  return {ui, hud, requests, output};
}

test("HUD review uses the current frame, shows budget holds and safely locates flagged readings", async () => {
  const receipt = {mode:"limited", total:21, reused:2, standard:7, escalated:2, full:13, pending:1,
    standard_batches:1, full_batches:2, hard_examples:[
      {index:20,key:"lap", owner:"<img>",raw_text:"3/4",bbox_xyxy:[3,1,21,19],reason:"budget"},
      {index:1,key:"speed",owner:"car",raw_text:"92",bbox_xyxy:[30,10,85,17],reason:"wrong_owner"}
    ]};
  const {ui, output} = workbench({case_id:frame.id,image_sha256:frame.after_sha256,status:"ready",
    ocr:{word_geometry:"local",data_engine:receipt}});
  const button = {dataset:{engineRow:"0"}};
  output.querySelectorAll = sel => sel==="[data-engine-row]" ? [button] : [];
  ui.h = value => String(value).replaceAll("<","&lt;");
  ui.state = {mode:"compare"};
  let views = 0;
  ui.bindViewer = () => views++;
  assert.equal(ui.dataEnginePanel(undefined,frame),"");
  await ui.bindFrameAnnotations({...frame});
  assert.match(output.innerHTML,/<details[^>]*data-engine-review>/);
  assert.match(output.innerHTML,/限制复查/);
  assert.match(output.innerHTML,/2\/21/);
  assert.match(output.innerHTML,/因上限暂缓<\/span> 1/);
  assert.match(output.innerHTML,/归属不符/);
  assert.match(output.innerHTML,/&lt;img>/);
  assert.doesNotMatch(output.innerHTML,/<img>|data-engine-row="1"/);
  button.onclick();
  assert.equal(ui.state.mode,"after");
  assert.equal(views,1);
  const focus = vm.runInContext("frameLabelFocus",ui);
  assert.equal(focus.sha,frame.after_sha256);
  assert.equal(focus.bbox_xyxy,receipt.hard_examples[0].bbox_xyxy);
  assert.equal(focus.label,"3/4");
  assert.equal(focus.layer,"ocr");
});

test("an automatic result adds OCR boxes and refreshes the new version's HUD panel", async () => {
  const saved = {case_id:frame.id, image_sha256:frame.after_sha256, fields:[{raw_text:"64"}]};
  const report = {case_id:frame.id, image_sha256:frame.after_sha256, status:"ready",
    ocr:{hud:saved, word_geometry:"verified", words:[{text:"64", bbox_xyxy:[20,10,35,26]}]}};
  const {ui, hud, requests} = workbench(report, saved);
  const selected = {...frame};
  await ui.bindFrameAnnotations(selected);
  assert.equal(selected.textBoxes[0].text, "64");
  assert.equal(hud.outerHTML, "Speed 64");
  assert.deepEqual(requests.slice(1), ["/api/annotations/hud/new-edit"]);
});

test("a late result from a different case cannot change the selected version's labels", async () => {
  const {ui, hud, requests} = workbench({case_id:"original", image_sha256:frame.after_sha256, status:"ready"});
  const selected = {...frame};
  await ui.bindFrameAnnotations(selected);
  assert.equal(selected.textBoxes, undefined);
  assert.equal(hud.outerHTML, undefined);
  assert.equal(requests.length, 1);
});

test("the planned people summary distinguishes people from players and never invents an overlap", () => {
  const {ui} = workbench({});
  const objects = [{category:"pedestrian",status:"supported"},{category:"player",status:"supported"}];
  const layout = {matched:1, checks:[
    {status:"matched",expected_category:"player",category:"player",iou:.82},
    {status:"offset",expected_category:"pedestrian",category:"pedestrian",iou:.35}
  ], unmatched_ids:[]};
  const players = {objects,coverage:"supported",layout_check:layout};
  const html = ui.frameLayoutPanel(players,objects);
  assert.equal((html.match(/data-layout-row/g)||[]).length,2);
  assert.match(html,/1\/2/);
  assert.match(html,/0\.35/);
  assert.match(html,/全部人物<\/span> 2/);
  assert.match(html,/仅玩家<\/span> 1/);
  layout.checks.push({status:"unconfirmed",expected_category:"player"});
  const pending = ui.frameLayoutPanel(players,objects);
  assert.match(pending,/IoU —/);
  assert.match(pending,/全部人物<\/span> —/);
  assert.equal(ui.frameLayoutPanel({objects},objects),"");
});

test("selected targets replace unfiltered observations and explain the export gate", async () => {
  const objects = [{category:"vehicle",track_id:"t-abc",track_status:"matched",status:"supported", bbox_xyxy:[1,1,20,20]}];
  const report = {case_id:frame.id, image_sha256:frame.after_sha256, status:"ready",ocr:{},
    players:{objects:[{id:"excluded", category:"player",status:"supported"}]},
    targets:{objects, classes:["vehicle"], review_reasons:["vehicle_coverage"], yolo_available:false}};
  const {ui,output} = workbench(report);
  const selected = {...frame};
  await ui.bindFrameAnnotations(selected);
  assert.equal(selected.reviewedTargets,objects);
  assert.match(output.innerHTML,/t-abc/);
  assert.doesNotMatch(output.innerHTML,/excluded/);
  assert.match(output.innerHTML,/可能漏标车辆/);
  assert.match(output.innerHTML,/暂缓导出目标 YOLO/);
});

test("discovery preserves ordinary OCR, rejects out-of-frame text and keeps uncertain labels distinct", async () => {
  const objects = [{id:"m",category:"vending_machine",track_id:"t-001",status:"supported",bbox_xyxy:[1,2,10,18]}];
  const report = {case_id:frame.id,image_sha256:frame.after_sha256,status:"ready",
    ocr:{word_geometry:"verified",words:[{text:"23",bbox_xyxy:[6,2,17,12]}]},
    discovery:{mode:"custom",classes:[{id:"vending_machine",label:"Vending machine"}],
      objects:[...objects,{id:"uncertain",label:"vehicle",status:"needs_review",bbox_xyxy:[11,2,48,30]}],
      texts:[{text:"SHOP",status:"supported",bbox_xyxy:[1,1,22,15]},
             {text:"",status:"needs_review",bbox_xyxy:[41,3,56,12]},
             {text:"not-visible",status:"supported",bbox_xyxy:[-3,10,80,50]}]},
    targets:{scope:"discovery",objects,classes:["vending_machine"],review_reasons:["discovery_review"],yolo_available:false}};
  const {ui,output} = workbench(report);
  const selected = {...frame};
  await ui.bindFrameAnnotations(selected);
  assert.equal(selected.reviewedTargets,objects);
  assert.equal(selected.textBoxes.length,1);
  assert.equal(selected.textBoxes[0].text,"23");
  assert.equal(selected.sceneTexts.length,2);
  assert.match(output.innerHTML,/Vending machine/);
  assert.match(output.innerHTML,/SHOP/);
  assert.match(output.innerHTML,/未能读取/);
  assert.match(output.innerHTML,/uncertain/);
  assert.match(output.innerHTML,/发现结果待复核/);
  assert.doesNotMatch(output.innerHTML,/not-visible/);
});
