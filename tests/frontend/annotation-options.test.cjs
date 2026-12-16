"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function setup(extra = {}) {
  const ui = vm.createContext({
    FrameI18n:{add(){}}, h: value => String(value).replaceAll("<","&lt;").replaceAll('"',"&quot;"),
    ...extra
  });
  for (const file of ["annotation-options","api-settings","api-usage"]) {
    vm.runInContext(readFileSync(join(__dirname, "../../frontend", file+".js"), "utf8"), ui);
  }
  return ui;
}

const first = {targets:"people", ocr_engine:"ppocr", available_ocr:["ppocr","vlm"], revision:"one"};

test("new tasks default to auto and a switched-off custom prompt never leaks to other modes", () => {
  const mode = {value:"custom"}, prompt = {value:"  Signs and cars  "}, targetLabel = {};
  const area = {"[name=annotation_mode]":mode, "[name=annotation_prompt]":prompt, "[data-prompt-field]":{},
                "[data-targets]":{closest:()=>targetLabel}, "[data-preset-note]":{}, "[data-discovery-note]":{}};
  const ui = setup({$: (key, root)=>root[key], FrameI18n:{add(){},t:s=>s}});
  assert.match(ui.annotationRequestFields(), /value="auto" selected/);
  assert.doesNotMatch(ui.annotationRequestFields({mode:"custom",prompt:"</textarea><img>"}), /<img>/);
  ui.bindAnnotationRequest(area);
  assert.ok(targetLabel.hidden && !prompt.disabled);
  assert.equal(ui.readAnnotationRequest(area).prompt, "Signs and cars");
  mode.value = "preset";
  mode.onchange();
  assert.ok(!targetLabel.hidden && prompt.disabled);
  assert.equal(ui.readAnnotationRequest(area).prompt, "");
  mode.value = "auto";
  mode.onchange();
  assert.equal(ui.readAnnotationRequest(area).prompt, "");
  assert.ok(targetLabel.hidden && prompt.disabled);
  mode.value = "custom";
  for (prompt.value of ["   ", "x".repeat(2001)]) assert.throws(()=>ui.readAnnotationRequest(area), /2000/);
});

test("options expose six task scopes, enabled OCR engines and three HUD review policies", () => {
  const ui = setup();
  const html = ui.annotationOptions(first);
  assert.equal((html.match(/<select/g)||[]).length, 3);
  assert.equal((html.match(/<option/g)||[]).length, 11);
  assert.match(html,/data-targets/);
  assert.match(html,/data-ocr-engine/);
  assert.match(html,/data-hud-review/);
  for (const value of ["people","players","pedestrians","vehicles","people_vehicles","none","ppocr","vlm","full","limited","adaptive"])
    assert.ok(html.includes(`value="${value}"`));
  assert.doesNotMatch(html,/value="windows"/);
  assert.match(html,/value="people" selected/);
  assert.match(html,/value="ppocr" selected/);
  assert.match(html,/value="full" selected/);
  assert.match(ui.annotationOptions({...first,hud_review:"adaptive"}), /value="adaptive" selected/);
});

test("an unavailable local engine remains visible without a silent switch to paid OCR", () => {
  const ui = setup();
  const html = ui.annotationOptions({...first,available_ocr:["vlm"]});
  assert.match(html,/value="ppocr" selected disabled/);
  assert.doesNotMatch(html,/value="vlm" selected/);
  assert.doesNotMatch(ui.annotationOptions({...first,ocr_engine:'"><img>',targets:'"><img>'}), /<img>/);
});

function node(id) {
  return {id:id.replace(/^#/, ""),isConnected:true,dataset:{},setAttribute(k,v){this[k]=v;}};
}

test("saving a HUD-only change sends the policy and explains the limited budget", async () => {
  const panel = node("api-annotations"), nodes = {}, saved = [];
  const find = key => nodes[key] ??= node(key);
  const ui = setup({$:find,api:async (url, options) => {
    if (!options.body) return {...first,hud_review:"adaptive"};
    saved.push(JSON.parse(options.body));
    return {...first,...saved[0],revision:"updated"};
  }});
  const mode = find("[data-hud-review]"), save = find("#api-annotations-save");
  find("[data-targets]").value = first.targets;
  find("[data-ocr-engine]").value = first.ocr_engine;
  mode.value = "adaptive";
  await ui.bindAnnotationSettings(panel,()=>{})();
  assert.ok(save.disabled);
  mode.value = "limited";
  panel.onchange();
  assert.ok(!save.disabled);
  assert.match(find("[data-hud-review-help]").textContent,/2 批.*8 项.*其他模型/);
  await panel.onclick({target:{closest:()=>save}});
  assert.deepEqual(saved,[{targets:"people",ocr_engine:"ppocr",hud_review:"limited",revision:"one"}]);
  assert.ok(save.disabled && !mode.disabled);
  mode.value = "full";
  assert.equal(ui.hudReviewUpdate(panel, {hud_review:"limited"}).hud_review,"full");
  assert.equal(ui.hudReviewUpdate(panel, first).hud_review,undefined);
});

test("defaults are lazy, keep both drafts through tab changes and send no provider keys", async () => {
  const settings = {value:"draft-key"}, tabs = [node("show-connections"),node("show-annotations"),node("show-usage")];
  const panel = node("api-annotations"), nodes = {}, calls = [], changes = [];
  const find = key => nodes[key] ??= node(key);
  const ui = setup({$:find,$$:()=>tabs,api:async (url, options, scoped) => {
    assert.equal(scoped,false);
    if (url.includes("/usage?")) return {totals:{},prices:[],sources:{},as_of:""};
    assert.equal(url,"/api/settings/annotations");
    calls.push(options);
    return options.body ? {...first, ...JSON.parse(options.body), revision:"two"} : first;
  }});
  const targets = find("[data-targets]"), ocr = find("[data-ocr-engine]");
  targets.value = first.targets;
  ocr.value = first.ocr_engine;
  ui.bindUsage(settings,panel,ui.bindAnnotationSettings(panel,d=>changes.push(d)));
  assert.equal(calls.length,0);
  tabs[1].onclick();
  await new Promise(setImmediate);
  assert.ok(settings.hidden && !panel.hidden);
  const save = find("#api-annotations-save");
  assert.equal(save.disabled,true);
  targets.value = "people_vehicles";
  panel.onchange();
  assert.equal(find("[data-vehicle-cost]").hidden,false);
  assert.equal(save.disabled,false);
  tabs[2].onclick();
  tabs[0].onclick();
  assert.ok(!settings.hidden && panel.hidden);
  assert.equal(settings.value,"draft-key");
  tabs[1].onclick();
  assert.equal(calls.length,1);
  await panel.onclick({target:{closest:()=>save}});
  assert.equal(calls.length,2);
  assert.deepEqual(JSON.parse(calls[1].body), {targets:"people_vehicles",ocr_engine:"ppocr",revision:"one"});
  assert.equal(save.disabled,true);
  assert.equal(changes.at(-1),false);
  assert.equal(find("#api-annotations-feedback").dataset.type,"success");
});

test("revision conflicts hold the local draft until explicit reload", async () => {
  const panel = node("api-annotations"), nodes = {};
  const find = key => nodes[key] ??= node(key);
  const ui = setup({$:find,api:async (url, options) => {
    if (options.body) throw Object.assign(new Error("stale"),{status:409});
    return {...first,available_ocr:["vlm"]};
  }});
  const engine = find("[data-ocr-engine]"), save = find("#api-annotations-save");
  find("[data-targets]").value = "people";
  engine.value = "ppocr";
  const activate = ui.bindAnnotationSettings(panel,()=>{});
  await activate();
  assert.ok(save.disabled);
  assert.equal(find("[data-engine-missing]").hidden,false);
  engine.value = "vlm";
  panel.onchange();
  assert.ok(!save.disabled);
  await panel.onclick({target:{closest:()=>save}});
  assert.equal(find("#api-annotations-feedback").dataset.type,"error");
  const retry = find("#api-annotations-reload");
  assert.equal(retry.hidden,false);
  assert.ok(save.disabled && engine.disabled);
  await panel.onclick({target:{closest:()=>retry}});
  assert.ok(!engine.disabled && retry.hidden);
});

test("direct link consumes only the annotation tab parameter", () => {
  const location = {href:"http://localhost:8766/?settings=annotations&case=xx#workspace"};
  const ui = setup({URL,location,history:{replaceState:(_,__,url)=>{location.href=url.href;}}});
  assert.equal(ui.consumeSettingsLink(),"annotations");
  assert.equal(location.href,"http://localhost:8766/?case=xx#workspace");
});
