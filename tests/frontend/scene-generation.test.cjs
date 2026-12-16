"use strict";

const assert = require("node:assert/strict");
const {webcrypto} = require("node:crypto");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

test("scene retries bind to the reference bytes, source frame and aspect ratio", async () => {
  const requests = [];
  const ui = vm.createContext({
    crypto: webcrypto, validateUpload: file => file,
    FrameI18n: {add() {}, t: text => text},
    asDataURL: async file => "data:image/png;base64," + Buffer.from(await file.arrayBuffer()).toString("base64"),
    postModelEdit: async (_form, path, payload) => {
      assert.equal(path, "/api/generations");
      requests.push(JSON.parse(JSON.stringify(payload)));
      if (requests.length === 1) throw new Error("Response lost");
      return {case: {id: "generated"}};
    },
  });
  vm.runInContext(readFileSync(join(__dirname, "../../frontend/scene-generation.js"), "utf8"), ui);
  const field = value => ({value});
  const elements = {prompt: field("A track"), preset_id: field(""), title: field(""), aspect_ratio: field("16:9"),
    reference_mode: field("image"), reference_frame: field("upload"), reference_image: {files: [new Blob(["frame A"])]}};
  const form = {dataset: {}, elements, referenceCase: {id: "source", before_sha256: "original", after_sha256: "edited"}};
  await assert.rejects(ui.submitSceneGeneration(form), /Response lost/);
  elements.reference_image.files = [new Blob(["frame A"])];
  await ui.submitSceneGeneration(form);
  assert.equal(requests[1].request_id, requests[0].request_id);
  assert.equal(requests[1].reference.source_image, "data:image/png;base64,ZnJhbWUgQQ==");
  assert.ok(!form.dataset.requestSignature.includes("base64"));

  elements.reference_image.files = [new Blob(["frame B"])];
  await ui.submitSceneGeneration(form);
  assert.notEqual(requests[2].request_id, requests[1].request_id);
  elements.reference_frame.value = "before";
  await ui.submitSceneGeneration(form);
  assert.deepEqual(requests[3].reference, {frame: "before", case_id: "source", source_sha256: "original"});
  elements.reference_frame.value = "after";
  await ui.submitSceneGeneration(form);
  assert.deepEqual(requests[4].reference, {frame: "after", case_id: "source", source_sha256: "edited"});
  elements.aspect_ratio.value = "3:2";
  await ui.submitSceneGeneration(form);
  assert.equal(requests[5].aspect_ratio, "3:2");
  elements.reference_mode.value = "text"; // Previously selected case frame must not be included.
  await ui.submitSceneGeneration(form);
  assert.ok(!Object.hasOwn(requests[6], "reference"));
  assert.equal(new Set(requests.slice(1).map(r => r.request_id)).size, 6);
  assert.ok(!Object.hasOwn(requests[6], "reference_policy")); // Legacy server.
  form.dataset.referenceLibrary = "1";
  elements.reference_mode.value = "image";
  elements.reference_frame.value = "auto";
  await ui.submitSceneGeneration(form);
  await ui.submitSceneGeneration(form);
  assert.equal(requests[7].reference_policy, "auto");
  assert.ok(!Object.hasOwn(requests[7], "reference"));
  assert.equal(requests[7].request_id, requests[8].request_id);
  elements.reference_mode.value = "text"; // Ignore the library selection still in the disabled source control.
  await ui.submitSceneGeneration(form);
  assert.equal(requests[9].reference_policy, "none");
  assert.ok(!Object.hasOwn(requests[9], "reference"));
  assert.notEqual(requests[7].request_id, requests[9].request_id);
  elements.reference_mode.value = "image";
  elements.reference_frame.value = "upload";
  await ui.submitSceneGeneration(form);
  assert.equal(requests[10].reference.frame, "upload");
  assert.ok(!Object.hasOwn(requests[10], "reference_policy"));
  elements.reference_mode.value = "text";
  elements.prompt.value = "PUBG PC, a town street seen from the player's camera";
  await ui.submitSceneGeneration(form);
  assert.equal(requests[11].reference_policy, "none");
  assert.ok(!Object.hasOwn(requests[11], "reference"));
  elements.plan_page = field("settings");
  elements.plan_game = field("Forza Horizon 5");
  await ui.submitSceneGeneration(form);
  assert.deepEqual(requests[12].page_plan_override, {game:"Forza Horizon 5",page_type:"settings"});
  assert.notEqual(requests[12].request_id, requests[11].request_id);
  elements.plan_game.value = elements.plan_page.value = "";
  await ui.submitSceneGeneration(form);
  assert.ok(!Object.hasOwn(requests[13], "page_plan_override"));
});

test("annotation intent is separate from the drawing brief and participates in retry identity", async () => {
  const requests = [];
  const ui = vm.createContext({
    crypto:webcrypto, FrameI18n:{add(){},t:s=>s},
    $:(selector,form)=>form.elements[selector.match(/name=(\w+)/)[1]],
    postModelEdit:async (_form,_path,payload)=>{ requests.push(payload); return {case:{id:"frame"}}; },
  });
  for (const file of ["annotation-options","scene-generation"]) {
    vm.runInContext(readFileSync(join(__dirname,"../../frontend",file+".js"),"utf8"),ui);
  }
  const form = {dataset:{},elements:{
    prompt:{value:"An evening street"}, preset_id:{value:""}, title:{value:""}, aspect_ratio:{value:"16:9"},
    reference_mode:{value:"text"}, annotation_mode:{value:"auto"}, annotation_prompt:{value:"Read signs only"},
  }};
  await ui.submitSceneGeneration(form);
  form.elements.annotation_mode.value = "custom";
  await ui.submitSceneGeneration(form);
  assert.notEqual(requests[0].request_id, requests[1].request_id);
  assert.equal(requests[0].annotation_request.prompt, "");
  assert.equal(requests[1].annotation_request.prompt, "Read signs only");
  assert.equal(requests[1].prompt, requests[0].prompt);
});
