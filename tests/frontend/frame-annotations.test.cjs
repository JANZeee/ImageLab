"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const vm = require("node:vm");

const source = readFileSync(join(__dirname, "../../frontend/frame-annotations.js"), "utf8");
const frame = {id:"new-edit", after_sha256:"b".repeat(64), width:80, height:40};

function workbench(annotation, reading) {
  const output = {querySelectorAll: () => []};
  const panel = {isConnected:true};
  const hud = {};
  const requests = [];
  const ui = vm.createContext({
    FrameI18n: {add() {}, t: text => text},
    FrameExport: {hudReport: c => c.hud_readings?.image_sha256 === c.after_sha256 ? c.hud_readings : null},
    packId:"fixture", packUrl: path => path, URLSearchParams,
    $: selector => ({"[data-frame-annotations]":panel, "[data-frame-annotation-content]":output, "[data-hud-panel]":hud}[selector]),
    api: async path => {
      requests.push(path);
      return path.includes("/annotations/hud/") ? reading : {report:annotation};
    },
    renderOverlay() {}, h: text => String(text), icon: () => "", hudPanel: c => "Speed " + c.hud_readings.fields[0].raw_text,
  });
  vm.runInContext(source, ui);
  return {ui, hud, requests};
}

test("an automatic result adds OCR boxes and refreshes the new version's HUD panel", async () => {
  const saved = {case_id:frame.id, image_sha256:frame.after_sha256, fields:[{raw_text:"64"}]};
  const report = {case_id:frame.id, image_sha256:frame.after_sha256, status:"ready",
    ocr:{hud:saved, word_geometry:"verified", words:[{text:"64", bbox_xyxy:[20,10,35,26]}]}};
  const {ui, hud, requests} = workbench(report, saved);
  const selected = {...frame};
  await ui.bindFrameAnnotations(selected);
  assert.equal(selected.textBoxes[0].text, "64");
  assert.equal(hud.outerHTML, "Speed 64");
  assert.deepEqual(requests.slice(1), ["/api/annotations/hud/new-edit"]);
});

test("a late result from a different case cannot change the selected version's labels", async () => {
  const {ui, hud, requests} = workbench({case_id:"original", image_sha256:frame.after_sha256, status:"ready"});
  const selected = {...frame};
  await ui.bindFrameAnnotations(selected);
  assert.equal(selected.textBoxes, undefined);
  assert.equal(hud.outerHTML, undefined);
  assert.equal(requests.length, 1);
});
