"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const vm = require("node:vm");

function workbench() {
  const shell = {addEventListener() {}, setAttribute() {}};
  const context = vm.createContext({
    window: {addEventListener() {}}, document: {addEventListener() {}, querySelector: () => shell},
    location: new URL("http://localhost/"), URL, URLSearchParams, TextEncoder,
    FrameI18n: {add() {}, t: text => text},
    ResizeObserver: class {disconnect() {}}, consumeSettingsLink: () => false,
    fetch: () => new Promise(() => {}),
    objectRepairSummary: () => "", layoutCaseReport: () => "", intentVerification: () => "",
    removalReport: () => "", hasRemovalEditor: () => false, canRefineRemoval: () => false,
    fidelityPanel: () => "", hudPanel: () => "", removalSourceLinks: () => "", generationDetails: () => "",
  });
  for (const file of ["annotation-export", "human-review", "scene-generation", "frame-annotations", "workspace"]) {
    vm.runInContext(readFileSync(join(__dirname, "../../frontend/" + file + ".js"), "utf8"), context);
  }
  return context;
}

const modelBox = {id: "enemy_1", category: "opponent", bbox_xyxy: [21, 32, 51, 79], source: "vlm_estimate"};
const edited = {id: "local-pubg", source_kind: "model_edit", source: "gemini",
  after_sha256: "a".repeat(64), width: 120, height: 90, has_object_reference: false, objects: [modelBox]};

test("editing tools show the full escaped user prompt for the source and subsequent versions", () => {
  const {details} = workbench();
  const prompt = "Keep <HUD>\n" + "terrain ".repeat(80);
  const parent = {generation:{prompt, model_prompt:"internal instructions"}};
  for (const html of [details({...edited, ...parent}), details(edited,parent)]) {
    assert.ok(html.includes("生成提示词"));
    assert.ok(html.includes("Keep &lt;HUD&gt;\n" + "terrain ".repeat(80)));
    assert.ok(!html.includes("internal instructions"));
  }
});

test("the labels tab groups coordinates and export while edit and review each keep their own actions", () => {
  const {details} = workbench();
  const html = details(edited);
  const pane = key => html.split(`id="inspector-pane-${key}"`)[1].split('role="tabpanel"')[0];
  assert.match(html, /id="inspector-tab-edit"[^>]+aria-selected="true"/);
  assert.match(pane("edit"), /data-act="edit"/);
  assert.match(pane("labels"), /data-act="export-annotations"/);
  assert.match(pane("labels"), /data-object-coordinates/);
  assert.match(pane("review"), /data-act="human-review"/);
  assert.equal((html.match(/data-object-coordinates/g) || []).length, 1);
  assert.match(html, /data-object-id="enemy_1" data-reference="candidate"/);
  assert.match(html, /data-object-category data-i18n-skip>opponent</);
  assert.match(html, /data-object-bbox>\[21, 32, 51, 79\]</);
  assert.match(html, /待复核候选框/);
  assert.match(html, /data-act="export-candidates" data-candidate-case="local-pubg"/);
});

test("mixed-status and historical frames distinguish reference boxes and proposals", () => {
  const {objectAnnotationPanel} = workbench();
  const reference = {id: "actor", category: "people", bbox_xyxy: [0, 5, 30, 50], source: "human_local"};
  const mixed = objectAnnotationPanel({...edited, has_object_reference: true, reference_object_ids: ["actor"],
    objects: [reference, modelBox]});
  assert.match(mixed, /data-object-id="actor" data-reference="reference"/);
  assert.match(mixed, /data-object-id="enemy_1" data-reference="candidate"/);
  assert.match(mixed, /下载候选 JSON/);
  const legacy = objectAnnotationPanel({...edited, has_object_reference: undefined, ground_truth: true, objects: [reference]});
  assert.match(legacy, /data-reference="reference"/);
  assert.doesNotMatch(legacy, /下载候选 JSON/);
  assert.doesNotMatch(objectAnnotationPanel({...edited, after_sha256: undefined}), /下载候选 JSON/);
});

test("a free edit without a returned box is explicitly distinguishable from a confirmed empty label set", () => {
  const {objectAnnotationPanel} = workbench();
  assert.match(objectAnnotationPanel({...edited, objects: []}), /本次审查未提供目标框/);
  assert.doesNotMatch(objectAnnotationPanel({...edited, objects: [], has_object_reference: true}), /本次审查未提供目标框|下载候选 JSON/);
});
