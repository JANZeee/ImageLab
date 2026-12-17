"use strict";

const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");

const source = ["video-generation", "video-analysis"].map(name =>
  readFileSync(join(__dirname, "../../frontend", name+".js"), "utf8")).join("\n;\n");

function workbench(annotations = {status:"idle"}, selective_analysis = true) {
  const task = {id:"task-demo",video:{status:"ready",sha256:"demo",annotations}};
  const state = {tasks:[task],taskId:task.id,route:"workspace",config:{video_generation:{selective_analysis}}};
  const posts = [];
  const boxes = ["people","ocr","depth","segmentation"].map(value => ({
    value, checked:annotations.features?.includes(value) || false,
  }));
  const start = {isConnected:true}, all = {}, error = {}, saved = {dataset:{savedAnalysis:"0"}};
  const elements = {"#video-annotate":start,"[data-video-all]":all,"[role=alert]":error};
  const picker = {
    querySelector: key=>elements[key],
    querySelectorAll: key=>key==="[data-video-feature]" ? boxes : annotations.cached_features ? [saved] : [],
  };
  const panel = {
    querySelector:()=>selective_analysis ? picker : null,
    querySelectorAll:()=>[],
  };
  const ui = vm.createContext({
    state, getTask:()=>task, h:String, icon:()=>"", packUrl:path=>path, taskSidebarView:()=>"",
    $:key=>key==="#video-analysis" ? panel : {},
    setTimeout() {}, clearTimeout() {},
    post:async (url,body) => {
      posts.push([url, JSON.parse(JSON.stringify(body))]);
      return {task:{video:{...task.video,annotations:{status:"queued",features:body.features}}}};
    },
  });
  vm.runInContext(source,ui);
  ui.renderVideoAnnotations(task);
  return {ui,task,posts,panel,picker,boxes,start,all,error,saved};
}

test("a new video is usable without jobs or preselection, depth alone is explicit and single-shot", async () => {
  const {panel,boxes,start,picker,posts}=workbench();
  assert.equal((panel.innerHTML.match(/data-video-feature/g)||[]).length,4);
  assert.doesNotMatch(panel.innerHTML,/ checked/);
  assert.equal(start.disabled,true);
  await start.onclick();
  boxes[2].checked=true;
  picker.onchange();
  assert.equal(start.disabled,false);
  assert.equal(posts.length,0);
  await Promise.all([start.onclick(),start.onclick()]);
  assert.deepEqual(posts,[["/api/videos/annotate",{task_id:"task-demo",sha256:"demo",features:["depth"]}]]);
  assert.match(panel.innerHTML,/等待标注/);
  assert.match(panel.innerHTML,/相对深度图/);
  assert.doesNotMatch(panel.innerHTML,/人物|OCR|分割|四宫格/);
});

test("a legacy server never receives an implicit full job", () => {
  const {panel,start,ui}=workbench(undefined,false);
  assert.match(panel.innerHTML,/请重启/);
  assert.doesNotMatch(panel.innerHTML,/id="video-annotate"/);
  assert.equal(start.onclick,undefined);
  let notice;
  ui.modal=(_,html)=>{notice=html;};
  ui.videoModal("task-demo");
  assert.match(notice,/请重启/);
});

const ready = {status:"ready", sizes:{"annotations.zip":1048576}, frames:90};

test("all fifteen valid combinations expose only relevant preview, statistics and downloads", () => {
  const {ui}=workbench();
  const keys=["people","ocr","depth","segmentation"];
  for (let mask=1;mask<16;mask++) {
    const features=keys.filter((_,n)=>mask & (1<<n)), receipt={...ready,features};
    if (mask&1) Object.assign(receipt,{people:4,tracks:1});
    if (mask&2) Object.assign(receipt,{ocr:10,ocr_frames:5});
    const html=ui.videoResult(receipt,features,"task",file=>"/"+file);
    assert.equal(html.includes("人物框"),!!(mask&1));
    assert.equal(html.includes("OCR 文本框"),!!(mask&2));
    assert.equal(html.includes("相对深度图"),!!(mask&4));
    assert.equal(html.includes("语义与实例分割"),!!(mask&8));
    assert.equal(html.includes("四宫格"),!!(mask&3) && (mask&12)===12);
    assert.ok(html.includes("/annotations.zip") && html.includes("/preview.mp4"));
    assert.doesNotMatch(html,/undefined|NaN/);
  }
  assert.deepEqual([...ui.videoFeatures(ready)],keys);
});

test("a previous selection can be restored after completion, never on change alone", async () => {
  const {panel,start,boxes,all,posts,saved}=workbench({...ready,features:["depth"],cached_features:[["segmentation"]]});
  assert.equal(start.disabled,true);
  assert.match(panel.innerHTML,/调整分析项目/);
  all.onclick();
  assert.ok(boxes.every(box=>box.checked));
  all.onclick();
  assert.ok(boxes.every(box=>!box.checked));
  assert.equal(start.disabled,true);
  saved.onclick();
  assert.equal(start.textContent,"打开已保存结果");
  assert.equal(posts.length,0);
  await start.onclick();
  assert.deepEqual(posts[0][1].features,["segmentation"]);
});

test("failed starts preserve the selection, and partially missing OCR is retryable", async () => {
  const {panel,ui,boxes,error,start}=workbench({...ready,features:["ocr"],ocr_frames:7,ocr:12,ocr_missing:2});
  assert.match(panel.innerHTML,/安装并验证 PP-OCR/);
  assert.match(panel.innerHTML,/Windows 用户也可检查 OCR 语言包/);
  assert.equal(start.disabled,false);
  ui.post=async()=>{throw new Error("busy");};
  await start.onclick();
  assert.equal(error.hidden,false);
  assert.equal(error.textContent,"busy");
  assert.equal(boxes[1].checked,true);
  assert.equal(start.disabled,false);
});

test("changing the analysis preset while previewing returns to the source frame", () => {
  const {ui}=workbench();
  const controls=["clip.mp4","preview.mp4"].map((preview,i)=>({
    dataset:{preview},pressed:String(!i),getAttribute(){return this.pressed;},setAttribute(_,v){this.pressed=v;}
  }));
  const video={paused:true,currentTime:1.52,duration:5}, capture={};
  ui.$=key=>key==="#generated-clip" ? video : key==="#video-frame" ? capture : {};
  const reset=ui.bindVideoPreview({querySelectorAll:()=>controls},file=>file);
  controls[1].onclick();
  assert.equal(video.src,"preview.mp4");
  assert.equal(capture.hidden,true);
  video.currentTime=0;
  video.onloadedmetadata();
  assert.equal(video.currentTime,1.52);
  reset();
  assert.equal(video.src,"clip.mp4");
  assert.equal(capture.hidden,false);
});
