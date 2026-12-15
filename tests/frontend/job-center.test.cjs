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

test("pending renders stay distinct until an immutable frame can be opened and checked", () => {
  const pending = {...row,id:"render:a",lane:"image_generation",state:"running",case_id:null,version:null,stage:"drawing"};
  const groups = ui.group([pending,{...pending,id:"render:b"}]);
  assert.equal(groups.length,2);
  const view = ui.card(groups[0],new Map());
  assert.match(view,/Image generation/);
  assert.match(view,/Rendering/);
  assert.doesNotMatch(view,/jc-open|integrity|video/);
  const complete = ui.group([row,{...pending,case_id:row.case_id,state:"ready"}]);
  assert.equal(complete.length,1);
  assert.equal(complete[0].rows[0].lane,"image_generation");
  assert.match(ui.card(complete[0],new Map()),/data-jc="integrity" data-value="local-a"/);
  assert.match(ui.step({...pending,state:"needs_review",reason:"uncertain_result"}),/Check provider records/);
  assert.match(ui.card(ui.group([{...row,case_id:null,lane:"video_generation"}])[0],new Map()),/task=task-a/);
});

test("integrity is presented per output and honours skipped, empty and stale data", () => {
  const report = {case_id:"<cid>",status:"failed",checks:[
    {kind:"objects",status:"passed",count:0,code:"ok"},
    {kind:"ocr",status:"failed",code:"stale"},
    {kind:"depth",status:"skipped",code:"not_applicable"},
    {kind:"segmentation",status:"review",code:"flat"},
  ]};
  const html = ui.integrityReport(report);
  assert.match(html,/&lt;cid>/);
  assert.match(html,/Object boxes<small>0/);
  assert.match(html,/Outdated/);
  assert.match(html,/Not applicable/);
  assert.match(html,/Constant values/);
  ui.FrameI18n.locale="zh-CN";
  assert.match(ui.integrityReport(report),/版本不匹配/);
  ui.FrameI18n.locale="en";
});

test("only image writes use the render queue", () => {
  for (const write of ["generations","screenshots","pairs","edits/gemini","edits/remove","edits/intent/gemini",
    "edits/hud","edits/hud-glyphs","edits/composite","layouts/"+"a".repeat(32)+"/render"])
    assert.equal(ui.isImageJob("/api/"+write),true,write);
  for (const other of ["generations/plan-preview","edits/remove/propose","edits/composite/plan","layouts",
    "layouts/propose","jobs/control","tasks","videos","annotations","training/export","settings/models"])
    assert.equal(ui.isImageJob("/api/"+other),false,other);
});

function inbox(api) {
  const env = vm.createContext({
    document:{addEventListener(){}},FrameI18n:{add(){},locale:"en"},dialog:{open:false},api,
    AbortController,setTimeout:f=>setTimeout(f,0),clearTimeout,
  });
  vm.runInContext(readFileSync(join(__dirname,"../../frontend/job-center.js"),"utf8"),env);
  return () => env.postImageJob("/api/generations",{method:"POST",headers:{"Content-Type":"application/json"}});
}
const submitted = {state:"queued",job_id:"render:"+"d".repeat(32)};

test("a lost status response retries only GET and hands the original result to the editor", async () => {
  const requests = [];
  const result = {case:{id:"local-output"},task:{id:"task-a"}};
  const submit = inbox(async (path,options) => {
    requests.push([path,options]);
    if (requests.length===1) return submitted;
    if (requests.length===2) throw new Error("connection lost");
    if (requests.length===3) return {state:"running",stage:"saving"};
    return {state:"ready",result};
  });
  assert.equal(await submit(),result);
  assert.equal(requests.length,4);
  assert.equal(requests[0][1].headers["X-ImageLab-Queue"],"1");
  for (const [path,opts] of requests.slice(1)) {
    assert.equal(path,"/api/jobs/images/"+"d".repeat(32));
    assert.equal(opts.cache,"no-store");
    assert.equal(opts.method,undefined);
  }
  assert.equal(await inbox(async()=>result)(),result);
});

test("unknown provider outcomes never trigger automatic submission or an unsafe retry", async () => {
  for (const [response,message] of [
    [{state:"needs_review",reason:"uncertain_result",status:502},/核对服务商记录/],
    [{state:"cancelled"},/任务已取消/],
    [{state:"ready"},/暂时无法确认/],
  ]) {
    let posts = 0;
    const submit = inbox(async (_,options) => options.method ? (++posts, submitted) : response);
    await assert.rejects(submit(),error=>message.test(error.message) && !error.status);
    assert.equal(posts,1);
  }
  const conflict = inbox(async (_,options)=>options.method ? submitted :
    {state:"failed",status:409,code:"edit_attempt_closed",error:"Closed"});
  await assert.rejects(conflict(),{message:"Closed",status:409,code:"edit_attempt_closed"});
});


test("a finished image with suspect integrity stays in Attention without failing its draw", () => {
  const flagged = ui.group([{...row,lane:"image_generation",integrity:"review"},row])[0];
  assert.equal(flagged.filter,"attention");
  assert.equal(flagged.rows[0].state, "ready");
  assert.match(ui.card(flagged,new Map()),/Review data/);
  const valid = ui.group([{...row,lane:"image_edit",integrity:"passed"}])[0];
  assert.equal(valid.filter,"done");
  assert.match(ui.card(valid,new Map()),/Data passed/);
  assert.equal(ui.group([{...row,state:"cancelled"}])[0].filter,"cancelled");
});
