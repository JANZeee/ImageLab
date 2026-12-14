"use strict";
const assert = require("node:assert/strict");
const {webcrypto} = require("node:crypto");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function editor(extra={}) {
  const context = vm.createContext({FrameI18n:{add() {}}, crypto:webcrypto, ...extra});
  for (const file of ["person-plan.js","scene-generation.js"])
    vm.runInContext(readFileSync(join(__dirname,"../../frontend",file),"utf8"),context);
  return context;
}

test("moving and resizing a person preserves valid normalized geometry at all edges", () => {
  const {movePersonBox: move} = editor();
  const box = [100,300,250,700];
  assert.deepEqual([...move(box,-200,-500,false)], [0,0,150,400]);
  assert.deepEqual([...move(box,1000,1000,false)], [850,600,1000,1000]);
  assert.deepEqual([...move(box,-500,-500,true)], [100,300,124,355]);
  assert.deepEqual([...move(box,1000,1000,true)], [100,300,1000,1000]);
  assert.deepEqual([...move(box,4.1,-8.9,true)], [100,300,254,691]);
});

test("a manual count preserves existing boxes and avoids duplicate geometry", () => {
  const {personBoxCount: resize, personConflict: overlaps} = editor();
  const first = {category:"player",bbox_xyxy:[420,240,580,680]};
  const rows = resize([first],8,"pedestrian");
  assert.equal(rows[0],first);
  assert.equal(rows.length,8);
  assert.ok(rows.slice(1).every(row=>row.category==="pedestrian"));
  assert.ok(rows.every(({bbox_xyxy:box},i)=>box.every(n=>n>=0&&n<=1000)
    && rows.every((row,j)=>i===j || !overlaps(box,row.bbox_xyxy))));
  assert.equal(resize(rows,0,"person").length,0);
  assert.equal(overlaps([0,0,100,100],[40,0,140,100]),true);
  assert.equal(overlaps([0,0,100,100],[41,0,141,100]),false);
});

test("generation only sends manual changes and includes layout in the retry key", async () => {
  const requests = [];
  const {submitSceneGeneration: send} = editor({postModelEdit: async (form, url, payload) => {
    requests.push(payload);
    return {case:{id:"example"}};
  }});
  const field = value => ({value});
  const form = {dataset:{},elements:{prompt:field("Four pedestrians"),reference_mode:field("text"),
    preset_id:field(""),title:field(""),aspect_ratio:field("16:9")},personLayout:()=>undefined};
  await send(form);
  assert.ok(!Object.hasOwn(requests[0],"people_layout"));
  const box = {category:"pedestrian",bbox_xyxy:[50,300,155,620]};
  form.personLayout = () => [box];
  await send(form);
  await send(form);
  assert.deepEqual(requests[1].people_layout,[box]);
  assert.notEqual(requests[0].request_id,requests[1].request_id);
  assert.equal(requests[1].request_id,requests[2].request_id);
  form.personLayout = () => [];
  await send(form);
  assert.deepEqual(requests[3].people_layout,[]);
  assert.notEqual(requests[3].request_id,requests[1].request_id);
  form.personLayout = () => [box];
  form.elements.people_guide = {checked:true};
  await send(form);
  assert.equal(requests[4].people_guide,true);
  assert.notEqual(requests[4].request_id,requests[1].request_id);
});
