"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function setup(extra = {}) {
  const ui = vm.createContext({
    FrameI18n:{add(){}, t:s=>s}, dialog:{open:true},
    h: s=>String(s).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll('"',"&quot;"),
    ...extra
  });
  for (const file of ["model-manager","annotation-options","api-settings"]) {
    vm.runInContext(readFileSync(join(__dirname,"../../frontend",file+".js"),"utf8"),ui);
  }
  return ui;
}

const sha = "a".repeat(64);
const row = {id:"people", name:"YOLOX", version:"1", adapter:"yolox-coco-640", active:"custom",
  downloadable:true, status:"missing", bytes:1048576,
  files:[{name:"weights.onnx", status:"missing", bytes:1048576, sha256:sha}],
  profiles:[{id:"custom", name:"<profile>", version:"2", bytes:1234, sha256:sha, status:"ready"}]};
const snapshot = {revision:"current", models:[row], job:null,
  providers:["CPUExecutionProvider","DmlExecutionProvider"],effective:{people:"CPUExecutionProvider"}};

test("local manager distinguishes available GPU and active CPU, builtin missing and custom ready", () => {
  const ui = setup();
  const html = ui.localModelDashboard(snapshot);
  assert.match(html,/DirectML \(GPU\)/);
  assert.match(html,/<b>CPU<\/b>/);
  assert.match(html,/data-verified="true"/);
  assert.match(html,/value="custom" selected/);
  assert.match(html,/&lt;profile>/);
  assert.match(html,/data-model-action="install"/);
  assert.ok(html.includes(sha));
  assert.doesNotMatch(html,/<profile>|data-model-action="remove"|undefined|NaN/);
  const builtin = ui.localModelCard({...row, id:"ocr", active:"builtin", status:"ready"});
  assert.match(builtin,/data-model-action="remove" data-profile="custom"/);
  assert.doesNotMatch(builtin,/data-model-action="install"|data-field="sha256"/);
  for (const name of ["onnx/det_medium.onnx","onnx/ppocr_rec_batch_en.onnx","en_dict.txt"]) assert.ok(builtin.includes(name));
});

test("custom model and offline import bodies are scoped to a local path and optional checksum", () => {
  const ui = setup();
  const request = (role,fields) => JSON.parse(JSON.stringify(ui.modelImportRequest(role,fields)));
  const fields = {path:'"D:\\My models\\test.onnx"',name:" Test ",sha256:sha.toUpperCase(),api_key:"private"};
  assert.deepEqual(request("people",fields),{action:"register",role:"people",path:"D:\\My models\\test.onnx",name:"Test",sha256:sha});
  assert.deepEqual(request("ocr",{...fields,path:"/tmp/ocr"}),{action:"register",role:"ocr",path:"/tmp/ocr",name:"Test"});
  assert.deepEqual(request("zip",{...fields,path:"/tmp/test.zip"}),{action:"import",path:"/tmp/test.zip",sha256:sha});
  for (const path of ["file.onnx","\\foo","//remote/file","\\\\server\\file","https://example.org/a"]) {
    assert.throws(()=>request("people",{...fields,path}),/绝对路径/);
  }
  assert.throws(()=>request("zip",{...fields,sha256:"bad"}),/64/);
  assert.throws(()=>request("ocr",{...fields,name:" "}),/名称/);
});

function node(id) {
  return {id,isConnected:true, dataset:{}, setAttribute(key,value){this[key]=value;}};
}

test("lazy install posts only revision and role, serializes polling and refreshes OCR when finished", async () => {
  const panel = node("api-models"), content = node("fieldset"), status = node("notice");
  const polls = [], calls = [], next = [snapshot,{...snapshot,job:{state:"running"}},
    {...snapshot,job:{state:"succeeded"}}];
  const ui = setup({
    $:sel=>sel==="fieldset" ? content : status,$$:()=>[],
    clearTimeout(){},setTimeout:fn=>polls.push(fn),
    api:async(path,options,scoped)=>{
      assert.equal(path,"/api/settings/local-models");
      assert.equal(scoped,false);
      calls.push(options.body && JSON.parse(options.body));
      return next.shift();
    }
  });
  let changes = 0;
  const activate = ui.bindLocalModels(panel,()=>changes++,()=>{});
  activate(false);
  assert.equal(calls.length,0);
  await activate(true);
  const button = {dataset:{modelAction:"install"},closest:()=>({dataset:{role:"people"}})};
  const event = {target:{closest:()=>button}};
  await panel.onclick(event);
  assert.ok(content.disabled);
  await panel.onclick(event);
  assert.equal(calls.length,2);
  assert.equal(changes,0);
  await polls.shift()();
  assert.deepEqual(calls,[undefined,{revision:"current",action:"install",role:"people"},undefined]);
  assert.equal(changes,1);
  assert.equal(status.dataset.type,"success");
  assert.equal(content.disabled,false);
});

test("a new local OCR option keeps unsaved annotation settings and the original revision", async () => {
  const panel = node("api-annotations"), nodes = {}, calls = [];
  const find = key=>nodes[key] ??= node(key.replace(/^#/,""));
  const ui = setup({$:find,api:async(path,options)=>{
    assert.equal(path,"/api/settings/annotations");
    calls.push(options.body && JSON.parse(options.body));
    return {revision:String(calls.length),targets:"people",ocr_engine:"vlm",hud_review:"full",
      available_ocr:calls.length === 1 ? ["vlm"] : ["ppocr","vlm"]};
  }});
  const open = ui.bindAnnotationSettings(panel,()=>{});
  find("[data-targets]").value="people";
  find("[data-ocr-engine]").value="vlm";
  find("[data-hud-review]").value="full";
  await open();
  find("[data-targets]").value="vehicles";
  panel.onchange();
  await open(true);
  assert.match(panel.innerHTML,/value="vehicles" selected/);
  assert.match(panel.innerHTML,/value="ppocr"/);
  assert.match(panel.innerHTML,/value="vlm" selected/);
  const save = find("#api-annotations-save");
  await panel.onclick({target:{closest:()=>save}});
  assert.equal(calls.at(-1).revision,"1");
});
