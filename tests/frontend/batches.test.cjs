"use strict";
const vm = require("node:vm");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const assert = require("node:assert/strict");

const labels = {};
const ui = vm.createContext({
  document: {addEventListener() {}},
  FrameI18n: {locale:"en", add: data=>Object.assign(labels,data), t: key=>labels[key]||key},
  h: v=>String(v??"").replaceAll("<","&lt;").replaceAll('"',"&quot;"),
  icon: ()=>"", jobName: ()=>"", packUrl: (path,key)=>path.replace("#workspace","")+"&pack="+key,
  btoa,
});
vm.runInContext(readFileSync(join(__dirname,"../../frontend/batches.js"),"utf8")+"\nthis.batch=BatchStudio;",ui);
const {previewView,stepCard,controls,sourcePayload,readLimits,exportIds,progress}=ui.batch;
const plain=obj=>JSON.parse(JSON.stringify(obj));

test("Only active batches need frequent refresh and hidden tabs wait for visibilitychange",()=>{
  const delay=ui.batch.pollDelay;
  assert.equal(delay({state:"completed"}),0);
  assert.equal(delay({state:"running"},true),0);
  assert.equal(delay({state:"paused"}),15000);
  assert.equal(delay({state:"cancelled",steps:[{state:"checking"}]}),2000);
  assert.equal(delay({state:"running"}),2000);
  assert.equal(delay(null,false,true),5000);
});

test("Preview names the target class and OCR engine for new images",()=>{
  const view=previewView({items:[],annotations:{targets:"players",ocr_engine:"ppocr"}});
  assert.match(view,/New image labels/);
  assert.match(view,/Players/);
  assert.match(view,/PP-OCR/);
});

test("Preview keeps creation gated by server decision and displays unknown prices honestly",()=>{
  const plan={items:[{title:"<script>",prompt:"<img>",edits:["<custom>"]}],max_draws:2,planned_draws:2,
    warning:"请先配置绘图与审查模型。",estimated_usd:null,can_start:false};
  const view=previewView(plan);
  assert.match(view,/Unknown/);
  assert.match(view,/Configure image and review models/);
  assert.match(view,/id="batch-start" disabled/);
  assert.doesNotMatch(view,/<script>|<img>|<custom>/);
  const ok=previewView({...plan,estimated_usd:0,can_start:true,warning:null});
  assert.match(ok,/\$0\.00/);
  assert.doesNotMatch(ok,/disabled/);
});

test("Ordered edits use either repeated prompts or exact existing case IDs",async()=>{
  const form={elements:{prompt:{value:"  Valley "},count:{valueAsNumber:3},edit_1:{value:"Fog"},edit_2:{value:" Rain "}}};
  const ids=new Set(["a","b"]);
  assert.deepEqual(plain(await sourcePayload(form,"prompt",ids)),{prompt:"Valley",count:3,edits:["Fog","Rain"]});
  assert.deepEqual(plain(await sourcePayload(form,"existing",ids)),{items:[
    {case_id:"a",edits:["Fog","Rain"]},{case_id:"b",edits:["Fog","Rain"]}]});
  await assert.rejects(sourcePayload(form,"existing",new Set()),/Select/);
  form.elements.edit_1.value=" ";
  await assert.rejects(sourcePayload(form,"prompt",ids),/first edit/);
});

test("File imports preserve Unicode and reject oversized files before reading",async()=>{
  const src=Buffer.from("title,prompt\n一,雨天");
  const file={name:"sample.CSV",size:src.length,arrayBuffer:async()=>src};
  const form={elements:{upload:{files:[file]}}};
  assert.deepEqual(plain(await sourcePayload(form,"file")),{filename:file.name,content_base64:src.toString("base64")});
  file.size=2097153;
  await assert.rejects(sourcePayload(form,"file"),/2 MiB/);
});

test("Controls distinguish estimate holds, receipts, and clearing a spending limit",()=>{
  assert.deepEqual(plain(readLimits({elements:{max_draws:{value:""},budget_usd:{value:""}}})),{budget_usd:null});
  const html=progress({state:"budget",reason:"max_draws",reserved_usd:2,used_usd:1,budget_usd:3,tokens:43,calls:1});
  assert.match(html,/\$2\.00 \/ \$3\.00/);
  assert.match(html,/Reported cost \$1\.00/);
  assert.match(html,/Draw limit reached/);
  assert.match(html,/data-batch="resume"/);
  assert.match(controls({state:"running"}),/data-batch="pause"/);
  assert.equal(controls({state:"completed"}),"");
});

test("Review links keep the pack, retry identifies an exact step and approved export is batch scoped",()=>{
  const row={approved_ids:["b","foreign"],case_ids:["a","b","a",""]};
  assert.deepEqual([...exportIds(row,true)],["b"]);
  assert.deepEqual([...exportIds(row,false)],["a","b"]);
  const step={item:2,step:3,state:"failed",kind:"edit",can_retry:true};
  assert.match(stepCard(step,"p",false),/data-item="2" data-step="3"/);
  const done=stepCard({...step,state:"ready",can_retry:false,case_id:"b"},"p",true);
  assert.doesNotMatch(done,/data-batch="retry"/);
  assert.match(done,/case=b&pack=p/);
  assert.match(done,/Approved/);
});
