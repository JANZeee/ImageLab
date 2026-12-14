"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const vm = require("node:vm");

const ui = vm.createContext({
  document:{addEventListener(){}},
  FrameI18n:{add(){},locale:"en"},
  h:v=>String(v).replaceAll("<","&lt;").replaceAll('"',"&quot;"),
  icon:k=>`[${k}]`,
  URLSearchParams,packUrl:url=>url,
});
vm.runInContext(readFileSync(join(__dirname,"../../frontend/job-center.js"),"utf8") +
  "\nthis.group=jobGroups;this.card=jobGroupView;this.step=jobStep;this.stats=jobResources;", ui);
const row = {id:"image:a",case_id:"local-a",task_id:"task-a",version:1,title:"<demo>",updated:1,
  state:"ready",lane:"annotations",done:1,total:1};

test("background activity groups exact versions and surfaces failures alongside successful steps", () => {
  const groups=ui.group([row, {...row,lane:"digits",state:"failed"}, {...row,case_id:"local-b",version:2,
    state:"running",lane:"perception",updated:2}]);
  assert.equal(groups.length,2);
  assert.equal(groups[0].key,"local-b");
  assert.equal(groups[1].filter,"attention");
  assert.equal(groups[1].rows.length,2);
  assert.equal(ui.group([row],"DEMO").length,1);
  assert.equal(ui.group([row],"missing").length,0);
  const html=ui.card(groups[1],new Map());
  assert.match(html,/case=local-a/);
  assert.match(html,/&lt;demo>/);
  assert.doesNotMatch(html,/<demo>/);
});

test("cancellation controls only target eligible steps, including mixed queued and running jobs", () => {
  const mixed=ui.group([{...row,state:"running",can_cancel:true},{...row,id:"image:b",state:"queued",
    lane:"digits",can_cancel:true,reason:"low_memory"}]);
  const html=ui.card(mixed[0],new Map());
  assert.match(html,/data-jc="stop-group"/);
  assert.match(html,/Low available RAM/);
  assert.equal(html.match(/data-jc="cancel"/g).length,2);
  assert.doesNotMatch(ui.step({...row,state:"running",lane:"video_generation",done:0,total:0}),/data-jc="cancel"|max="/);
  assert.match(ui.step({...row,state:"partial",missing:["people"],can_retry:true}),/People incomplete/);
  assert.match(ui.step({...row,state:"cancelled",can_retry:true}),/Resume/);
});

test("progress represents real units, toggles language and handles unknown sensors", () => {
  assert.match(ui.step({...row,lane:"video_analysis",state:"running",stage:"analyzing",done:8,total:20}),/8 \/ 20 frames/);
  ui.FrameI18n.locale="zh-CN";
  assert.match(ui.step({...row,stage:"depth",state:"running",done:1,total:5}),/深度估计 · 1 \/ 5 步/);
  const html=ui.stats({active:1,limit:2,mode:"auto",cpu_percent:null,memory_total_mb:null,gpu_total_mb:null});
  assert.doesNotMatch(html,/null|undefined|NaN/);
  assert.match(html,/低占用/);
  ui.FrameI18n.locale="en";
});
