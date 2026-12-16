"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const vm = require("node:vm");

function viewer(cases, href = "http://localhost/") {
  const clicks = [];
  const controls = Object.fromEntries(["compare", "difference", "after"].map(mode => [mode, {
    dataset: {mode}, attributes: {}, classList: {toggle() {}},
    setAttribute(key, value) { this.attributes[key] = String(value); },
  }]));
  const cutStyle = new Map();
  const viewport = {
    style: {setProperty: (key, value) => cutStyle.set(key, value)}, querySelectorAll: () => [],
    insertAdjacentHTML(_position, markup) { this.innerHTML += markup; },
  };
  const range = {addEventListener(event, handler) { this[event] = handler; }};
  const overlay = {style: {}, clientWidth: 640, clientHeight: 480};
  const container = {addEventListener() {}, setAttribute() {}};
  const elements = {"#viewport": viewport, "#modal": container, "#new-task": container, "#page-body": container, ".boxes": overlay};
  const document = {
    addEventListener(event, handler) { if (event === "click") clicks.push(handler); },
    querySelector: s => s === ".split-range" && viewport.innerHTML?.includes("split-range") ? range : elements[s],
    querySelectorAll: s => s === "[data-mode]" ? Object.values(controls) : [],
  };
  const location = new URL(href);
  const setUrl = (_state, _title, url) => { location.href = new URL(url, location.href).href; };
  const context = vm.createContext({
    document, window: {addEventListener() {}}, location, history: {replaceState: setUrl, pushState: setUrl},
    URL, URLSearchParams, ResizeObserver: class {observe() {} disconnect() {}},
    FrameI18n: {add() {}, t: text => text},
    consumeSettingsLink: () => false, FrameExport: {isReferenceBox: () => true},
    fetch: () => new Promise(() => {}),
  });
  for (const name of ["frame-annotations", "tasks", "workspace"]) {
    vm.runInContext(readFileSync(join(__dirname, "../../frontend", name + ".js"), "utf8"), context);
  }
  const state = vm.runInContext("state", context);
  state.cases = cases;
  state.activeId = cases[0].id;
  context.details = () => "";
  context.render = context.bindViewer;
  context.selectViewer(cases[0], location.searchParams);
  context.bindViewer();
  async function click(mode) {
    const target = {closest: () => controls[mode]};
    for (const handler of clicks) await handler({target});
  }
  return {state, controls, viewport, overlay, range, cutStyle, context, location, click, elements};
}

function edit(id) {
  return {id, source_kind: "model_edit", width: 640, height: 480, before_width: 640, before_height: 480,
    before_url: "/before.png", after_url: "/after.png", objects: [{id: "player", bbox_xyxy: [10, 20, 40, 60]}]};
}

test("failed discovery uses this edit's dashed proposals and disables them after review", async () => {
  const c = {...edit("second"), after_sha256:"b".repeat(64)};
  const {context, overlay, controls, elements, click, state} =
    viewer([c], "http://localhost/?case=second&boxes=1#workspace");
  const pending = {id:"o1", label:"storefront", bbox_xyxy:[41,42,80,90],status:"needs_review"};
  const report = {case_id:c.id, image_sha256:c.after_sha256, status:"partial", errors:{discovery:"timeout"},
    discovery:{mode:"auto", error:"timeout", objects:[], texts:[]},
    targets:{scope:"discovery", classes:[], objects:[], review_reasons:["discovery_failed"]}};
  const output = {querySelectorAll:()=>[], querySelector:s=>elements[s]};
  const panel = {isConnected:true, querySelector:s=>elements[s]};
  let jumped = false;
  elements["[data-frame-annotations]"] = panel;
  elements["[data-frame-annotation-content]"] = output;
  elements["[data-target-retry-link]"] = {};
  elements["[data-frame-annotation-status]"] = {};
  elements["[data-frame-retry]"] = {focus(){jumped=true;},scrollIntoView(){}};
  elements["[data-show-proposals]"] = {};
  controls.boxes = {dataset:{act:"boxes"},setAttribute(){}};
  context.FrameExport.isReferenceBox = () => false;
  context.api = async () => ({report});
  context.packUrl = path => path;
  let notice;
  context.toast = msg => {notice=msg;};
  await context.bindFrameAnnotations(c);
  assert.equal(elements["[data-frame-annotation-status]"].textContent,"目标识别未完成");
  assert.match(output.innerHTML,/data-frame-retry/);
  assert.equal(elements["[data-target-retry-link]"].hidden,false);
  elements["[data-target-retry-link]"].onclick();
  assert.equal(jumped,true);
  assert.equal(c.reviewedTargets.length,0);
  assert.match(overlay.innerHTML,/data-target-candidate stroke-dasharray/);
  assert.match(overlay.innerHTML,/待审 · player/);
  await click("boxes");
  assert.equal(overlay.innerHTML,"");
  await click("boxes");
  assert.match(overlay.innerHTML,/data-target-candidate/);
  report.status="processing";
  context.setTimeout=()=>{};
  await context.bindFrameAnnotations(c);
  assert.equal(overlay.innerHTML,"");
  await click("boxes");
  await click("boxes");
  assert.match(notice,/正在自动标注/);
  report.status="partial";
  report.discovery.objects = [pending, {...pending,bbox_xyxy:[-4,41,100,110]}];
  await context.bindFrameAnnotations(c);
  assert.equal((overlay.innerHTML.match(/data-target-candidate/g)||[]).length,1);
  assert.match(overlay.innerHTML,/待审 · storefront/);
  assert.doesNotMatch(overlay.innerHTML,/player/);
  Object.assign(report,{status:"ready",errors:{},discovery:{mode:"custom",texts:[],objects:[]}});
  await context.bindFrameAnnotations(c);
  assert.equal(elements["[data-target-retry-link]"].hidden,true);
  assert.equal(overlay.innerHTML,"");
  await click("boxes");
  await click("boxes");
  assert.match(notice,/只有候选框/);
  await click("boxes");
  const option=elements["[data-show-proposals]"];
  option.checked=true;
  option.onchange();
  assert.equal(state.boxes,true);
  assert.match(overlay.innerHTML,/待审 · player/);
  report.targets.objects=[{...pending,category:"storefront",status:"supported",track_id:"t1"}];
  await context.bindFrameAnnotations(c);
  assert.match(overlay.innerHTML,/storefront/);
  assert.doesNotMatch(overlay.innerHTML,/player|data-target-candidate/);
});

test("discovered objects, scene text and normal OCR are independent display layers", () => {
  const c = {...edit("sign"), objects:[], discovered:true,
    reviewedTargets:[{category:"vending_machine",track_id:"track-5",bbox_xyxy:[5,6,60,80]}],
    textBoxes:[{text:"25",bbox_xyxy:[15,16,31,30]}],
    sceneTexts:[{text:"SHOP",status:"supported",bbox_xyxy:[4,134,55,155]},
                {text:"",status:"needs_review",bbox_xyxy:[10,22,56,36]}]};
  const {context,overlay,state} = viewer([c], "http://localhost/?case=sign&boxes=1#workspace");
  assert.match(overlay.innerHTML,/vending machine/);
  assert.doesNotMatch(overlay.innerHTML,/data-scene-box|data-ocr-box/);
  c.showSceneText = true;
  state.boxes = false;
  context.renderOverlay();
  assert.match(overlay.innerHTML,/data-scene-box/);
  assert.match(overlay.innerHTML,/stroke-dasharray/);
  assert.doesNotMatch(overlay.innerHTML,/data-ocr-box|vending machine/);
  state.ocr = true;
  context.renderOverlay();
  assert.match(overlay.innerHTML,/data-ocr-box/);
  assert.match(overlay.innerHTML,/SHOP/);
});

test("the comparison button toggles both ways, preserves labels and remembers the divider per edit", async () => {
  const {context, viewport, overlay, controls, range, cutStyle, location, click} =
    viewer([edit("first"), edit("second")], "http://localhost/?case=first&boxes=1#workspace");
  assert.match(context.workspace(), /<button\b[^>]*data-mode="compare"/);
  assert.equal(viewport.className, "viewport after");
  assert.equal(controls.compare.attributes["aria-pressed"], "false");
  assert.doesNotMatch(viewport.innerHTML, /split-range|before-layer/);
  assert.match(overlay.innerHTML, /player/);

  await click("compare");
  assert.equal(controls.compare.attributes["aria-pressed"], "true");
  assert.equal(location.searchParams.get("view"), "compare");
  assert.match(viewport.innerHTML, /before-layer[^>]+\/before\.png/);
  assert.match(viewport.innerHTML, /after-layer[^>]+\/after\.png/);
  assert.match(viewport.innerHTML, /split-range/);
  assert.equal(cutStyle.get("--cut"), "50%");
  range.input({target: {value: "73"}});
  assert.equal(cutStyle.get("--cut"), "73%");
  assert.match(overlay.style.clipPath, /--cut/);
  assert.match(overlay.innerHTML, /player/);

  context.showWorkspaceSelection(null, "second");
  assert.equal(viewport.className, "viewport after");
  await click("compare");
  assert.equal(cutStyle.get("--cut"), "50%");
  context.showWorkspaceSelection(null, "first");
  assert.equal(viewport.className, "viewport compare");
  assert.equal(cutStyle.get("--cut"), "73%");

  await click("compare");
  assert.equal(viewport.className, "viewport after");
  assert.equal(controls.compare.attributes["aria-pressed"], "false");
  assert.doesNotMatch(viewport.innerHTML, /before-layer|split-range/);
  assert.equal(overlay.style.clipPath, "none");
  assert.match(overlay.innerHTML, /player/);
  assert.notEqual(location.searchParams.get("view"), "compare");
});

test("a historical split-view link opens directly with the button pressed", () => {
  const {controls, viewport} = viewer([edit("edit")], "http://localhost/?case=edit&view=compare#workspace");
  assert.equal(viewport.className, "viewport compare");
  assert.equal(controls.compare.attributes["aria-pressed"], "true");
  assert.match(viewport.innerHTML, /split-range/);
});

test("a frame without an independent comparison source opens as a single image even on a comparison link", () => {
  const single = {id: "single", width: 640, height: 480, after_url: "/only.png"};
  const generated = {...single, source_kind: "generated_scene", before_url: "/only.png"};
  for (const frame of [
    {...single, source_kind: "screenshot", before_url: "/only.png"},
    {...single, source_kind: "model_edit"},
    generated,
    {...generated, reference_url: "/only.png"},
    {...generated, reference_url: "/alias.png", reference_sha256: "identical", after_sha256: "identical"},
  ]) {
    const {context, viewport} = viewer([frame], "http://localhost/?case=single&view=compare#workspace");
    assert.equal(viewport.className, "viewport after");
    assert.doesNotMatch(context.workspace(), /data-mode="(?:compare|difference)"/);
    assert.doesNotMatch(viewport.innerHTML, /split-range|before-layer/);
    assert.match(viewport.innerHTML, /\/only\.png/);
  }
});

test("a generated frame can compare its independent reference without offering pixel difference", async () => {
  const frame = {id: "generated", source_kind: "generated_scene", width: 640, height: 480,
    before_url: "/output.png", after_url: "/output.png", reference_url: "/reference.png"};
  const {context, viewport, controls, click} = viewer([frame]);
  const toolbar = context.workspace();
  assert.match(toolbar, /data-mode="compare"/);
  assert.ok(!toolbar.includes('data-mode="difference"') || controls.difference.disabled);
  assert.equal(viewport.className, "viewport after");
  await click("compare");
  assert.match(viewport.innerHTML, /before-layer[^>]+\/reference\.png/);
  assert.match(viewport.innerHTML, /after-layer[^>]+\/output\.png/);
  assert.match(viewport.innerHTML, /参考图/);
  await click("compare");
  assert.equal(viewport.className, "viewport after");
  const differenceLink = viewer([frame], "http://localhost/?case=generated&view=difference#workspace");
  assert.equal(differenceLink.viewport.className, "viewport after");
});

test("different-size frames retain the split view and explain pixel differences only at the control", () => {
  const frame = {...edit("edit"), before_height: 360};
  const {context, viewport, controls} = viewer([frame], "http://localhost/?case=edit&view=difference#workspace");
  const control = controls.difference;
  assert.equal(viewport.className, "viewport compare");
  assert.match(viewport.innerHTML, /split-range/);
  assert.doesNotMatch(viewport.innerHTML, /align-note|尺寸不同|适应画布/);
  assert.equal(control.disabled, true);
  assert.match(control.title, /尺寸不同/);

  vm.runInContext('getCase().before_height = 480; state.mode = "difference"; bindViewer();', context);
  assert.equal(viewport.className, "viewport difference");
  assert.equal(control.disabled, false);
  assert.doesNotMatch(control.title, /尺寸不同/);
});

test("planned boxes render independently of regular boxes and never carry across images", () => {
  const c = {...edit("people"),after_sha256:"a".repeat(64),objects:[],
    reviewedPlayers:[{id:"body-1",category:"pedestrian",bbox_xyxy:[170,116,227,277]}]};
  const {state, context, overlay} = viewer([c]);
  state.boxes = false;
  const selector = context.document.querySelector;
  const plan = {id:c.id,sha:c.after_sha256,checks:[{planned_xyxy:[140,110,220,260],observed_id:"body-1"}]};
  context.document.querySelector = q=>q==="[data-layout-toggle][aria-pressed=true]" ? {plan} : selector(q);
  context.renderOverlay();
  assert.match(overlay.innerHTML,/data-planned-box x="140" y="110"/);
  assert.match(overlay.innerHTML,/stroke-dasharray/);
  assert.match(overlay.innerHTML,/#1 Pedestrian/);
  assert.equal(state.boxes,false);
  state.boxes = true;
  context.renderOverlay();
  assert.equal((overlay.innerHTML.match(/Pedestrian/g)||[]).length,1);
  plan.sha = "different";
  context.renderOverlay();
  assert.doesNotMatch(overlay.innerHTML,/data-planned-box|#1 Pedestrian/);
  assert.match(overlay.innerHTML,/Pedestrian/);
  context.document.querySelector = selector;
  state.boxes = false;
  context.renderOverlay();
  assert.equal(overlay.innerHTML,"");
});
