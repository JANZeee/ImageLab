"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const vm = require("node:vm");

function create(locale) {
  const ui = vm.createContext({
    document:{addEventListener(){}},
    FrameI18n:{locale, add(){}},
    h:v=>String(v).replaceAll("<","&lt;").replaceAll('"',"&quot;"),
    icon:k=>"["+k+"]",
    packUrl:(url,pack)=>url+"?pack="+pack, URLSearchParams,
  });
  for (const file of ["training-export","job-center"])
    vm.runInContext(readFileSync(join(__dirname,"../../frontend/"+file+".js"),"utf8"),ui);
  return ui;
}

test("preflight shows the uncompressed asset budget and fixed assignments",()=>{
  const ui=create("zh");
  const text=ui.trainingCapacity({accepted:5,asset_bytes:550502400,volume_limit:402653184,volumes:[{},{}],
    registry:{frozen:3,counts:{train:3,val:1,test:1}}});
  for (const s of ["525.0 MiB","384.0 MiB","分卷 2","沿用原分区 3","训练","验证","测试"])
    assert.ok(text.includes(s),s);
  assert.equal(ui.trainingCapacity({accepted:0}),"");
});

test("downloads are restricted to verified volumes and carry the selected pack",()=>{
  const ui=create("en");
  const job={id:"abc",purpose:"detection",done:1,total:2,parts:[{number:1,size:1600,sha256:"sha"}]};
  for (const [state,action] of [["queued","cancel"],["running","cancel"],["cancelled","retry"],["failed","retry"]]){
    const card=ui.trainingJobCard({...job,state,stage:"low_disk"},"games");
    assert.ok(card.includes('data-export-action="'+action+'"'));
    assert.ok(!card.includes("1.zip"));
  }
  assert.match(ui.trainingJobCard({...job,state:"stale"},"games"),/preflight again/);
  assert.match(ui.trainingJobCard({...job,state:"ready"},"games"),/1\.zip\?pack=games/);
  const history=ui.trainingHistory([{...job,revision:3,preflight_id:"abc",accepted:6}],"games");
  assert.ok(history.includes("releases/3.json?pack=games") && history.includes("abc/1.zip?pack=games"));
});

test("queue warning shows affected workers and the disk reserve without claiming recovery",()=>{
  const ui=create("en");
  const warning=ui.jobHealthView({status:"degraded",issues:["low_disk","worker_stalled"],
    disk_available_mb:2,disk_reserve_mb:512,lanes:{perception:{state:"stalled"}}});
  for(const s of ["Low disk space","Stalled","Depth & masks","2.0 MiB","512.0 MiB"]) assert.ok(warning.includes(s),s);
  assert.ok(!warning.includes("Queues healthy"));
  assert.equal(ui.jobHealthView(null),"");
});
