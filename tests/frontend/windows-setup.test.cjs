"use strict";
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function setup(extra = {}) {
  const ui = vm.createContext({
    FrameI18n:{add(){}}, dialog:{open:false}, busy:false,
    icon:() => "", h:s => String(s).replaceAll("<","&lt;"), ...extra
  });
  for (const file of ["model-manager","windows-setup"]) {
    vm.runInContext(readFileSync(join(__dirname, "../../frontend",file+".js"),"utf8"),ui);
  }
  return ui;
}

test("setup opens only for new profiles, never over pending dialogs", async () => {
  for (const [first, open, busy, expected] of [
    [true,false,false,1], [false,false,false,0], [true,true,false,0], [true,false,true,0],
  ]) {
    const calls = [];
    const ui = setup({api:async (path,options,pack) => {
      assert.equal(path,"/api/setup");
      assert.equal(pack,false);
      assert.equal(options.cache,"no-store");
      return {auto_show:first};
    }, dialog:{open}, busy});
    ui.openWindowsSetup = () => calls.push("setup");
    await ui.maybeOpenWindowsSetup();
    assert.equal(calls.length, expected);
  }
  await setup({api:async()=>{throw new Error("offline");}}).maybeOpenWindowsSetup();
});

test("setup uses the selected profile and never counts a broken active model as ready", () => {
  const ui = setup();
  const snapshot = {models:[
    {id:"people",status:"missing",downloadable:true,active:"custom",profiles:[
      {id:"custom",name:"<custom>",status:"ready"}],bytes:75},
    {id:"ocr",name:"OCR",active:"builtin",status:"missing",downloadable:false,bytes:9},
    {id:"depth",name:"Depth",active:"builtin",status:"invalid",downloadable:true,bytes:30},
  ]};
  let result = ui.setupModelInfo(snapshot);
  assert.equal(result.ready,1);
  assert.equal(result.complete,false);
  assert.equal(result.bytes,105);
  const html = ui.setupModelDashboard(snapshot);
  assert.match(html,/&lt;custom>/);
  assert.doesNotMatch(html,/<custom>/);
  assert.match(html,/data-model-action="install"/);
  assert.match(html,/data-model-action="import"/);
  assert.match(html,/请检查外部模型路径/);
  snapshot.models[1].status = snapshot.models[2].status = "ready";
  assert.equal(ui.setupModelInfo(snapshot).complete,true);
  assert.doesNotMatch(ui.setupModelDashboard(snapshot),/data-model-action="install"/);
  snapshot.models[0].profiles[0].status = "invalid";
  snapshot.models[0].status = "ready";
  assert.equal(ui.setupModelInfo(snapshot).complete,false);
});

test("reopening during a previous check waits only for a busy check and stops on close", async () => {
  let calls = 0;
  const ui = setup({setTimeout:fn => fn(), api:async path => {
    assert.equal(path,"/api/setup/check");
    if (!calls++) throw Object.assign(new Error("busy"), {status:409});
    return {ok:true};
  }});
  assert.equal((await ui.setupCheckRequest(() => true)).ok,true);
  assert.equal(calls,2);
  calls = 0;
  assert.equal(await ui.setupCheckRequest(() => !calls),undefined);
  assert.equal(calls,1);
  ui.api = async () => { throw new Error("offline"); };
  await assert.rejects(ui.setupCheckRequest(() => true), /offline/);
});

test("system checks distinguish external video tools, low storage and CPU support", () => {
  const {setupCheckRow:row} = setup();
  assert.match(row({id:"ffmpeg",ok:true,bundled:false}),/外部 FFmpeg/);
  assert.match(row({id:"ffmpeg",ok:true,bundled:true}),/内置 FFmpeg/);
  assert.match(row({id:"ffmpeg",ok:false,detail:"timeout"}),/超时/);
  assert.match(row({id:"disk",ok:false,detail:"insufficient",free_bytes:512,required_bytes:2097152}),/2 MiB.*释放/);
  assert.match(row({id:"inference",ok:true,providers:["CPUExecutionProvider"]}),/data-ok="true">CPU/);
});
