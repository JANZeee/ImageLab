"use strict";

const assert = require("node:assert/strict");
const {webcrypto} = require("node:crypto");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = {id: "scene", after_sha256: "original"};
const candidate = {id: "child", after_sha256: "candidate"};
const record = {
  id: "review", case_id: source.id, source_sha256: source.after_sha256, game: "cs2",
  selected_case_id: candidate.id, candidate_sha256: candidate.after_sha256, status: "improved",
  sources: [{id: "ref-1", title: "Player & lobby", source_url: "https://example.org/ref"},
    {id: "ref-2", title: "<bad>", source_url: "javascript:example"}],
  initial_review: {status: "needs_repair", scope: "local", summary: "HUD offset", issues: [
    {evidence_ids: ["ref-1"], observation: "Offset", instruction: "Move below <marker>"},
  ], witnesses: [{id: "ref-2", usable: false, reason: "Menu"}]},
  final_review: {status: "pass", summary: "Aligned", original_score: 60, score: 85, issues: []},
};
const field = value => ({value});
const read = name => readFileSync(join(__dirname, "../../frontend", name), "utf8");
function setup(globals = {}) {
  const ui = vm.createContext({
    crypto: webcrypto, h: value => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;"),
    safeUrl: url => url, packUrl: url => url + "?pack=test", packId: "test",
    state: {config: {gameplay_fidelity_available: true}}, ...globals,
  });
  vm.runInContext(read("gameplay-fidelity.js"), ui);
  return ui;
}

test("generation opts into the selected review without purchasing another original on retry", async () => {
  const requests = [];
  const ui = setup({postModelEdit: async (_form, _path, data) => {
    requests.push(JSON.parse(JSON.stringify(data)));
    return {case: source};
  }});
  ui.FrameI18n = {add() {}, t: text => text};
  vm.runInContext(read("scene-generation.js"), ui);
  const elements = {prompt: field("A track"), preset_id: field(""), title: field(""), aspect_ratio: field("16:9"),
    reference_mode: field("text"), reference_frame: field("upload"), fidelity_enabled: {checked: false}, fidelity_game: field(""), fidelity_mode: field("review")};
  const form = {dataset: {}, elements};
  await ui.submitSceneGeneration(form);
  assert.ok(!Object.hasOwn(requests[0], "fidelity"));
  elements.fidelity_enabled.checked = true;
  await assert.rejects(ui.submitSceneGeneration(form), /请选择/);
  elements.fidelity_game.value = "asphalt";
  await ui.submitSceneGeneration(form);
  elements.fidelity_mode.value = "repair";
  await ui.submitSceneGeneration(form);
  assert.deepEqual(requests[1].fidelity, {game: "asphalt", repair: false});
  assert.deepEqual(requests[2].fidelity, {game: "asphalt", repair: true});
  assert.equal(new Set(requests.map(row => row.request_id)).size, 1);
});

test("an accepted gameplay revision only requests a HUD read while it lacks a valid result for its own pixels", () => {
  const ui = setup({TextEncoder});
  vm.runInContext(read("annotation-export.js"), ui);
  const frame = {...candidate, after_sha256: "b".repeat(64), width: 240, height: 120};
  const accepted = {...record, candidate_sha256: frame.after_sha256, annotation_transfer: {hud_review_required: true}};
  const report = {case_id: frame.id, image_sha256: frame.after_sha256, image_size: [240, 120], fields: []};
  assert.match(ui.fidelityReportView(frame, accepted), /需重新读取 HUD/);
  assert.doesNotMatch(ui.fidelityReportView({...frame, hud_readings: report}, accepted), /需重新读取 HUD/);
  assert.match(ui.fidelityReportView({...frame, hud_readings: {...report, image_sha256: "a".repeat(64)}}, accepted), /需重新读取 HUD/);
  assert.doesNotMatch(ui.fidelityReportView(source, accepted), /需重新读取 HUD/);
});

test("reports bind to image bytes, expose source evidence, scopes and blind scores, and escape model output", () => {
  const ui = setup();
  assert.ok(ui.rememberFidelity(candidate, record, true));
  assert.ok(!ui.rememberFidelity({...candidate, after_sha256: "stale"}, record, true));
  assert.equal(ui.fidelityReportView({...source, id: "wrong"}, record), "");
  const markup = ui.fidelityReportView(source, record);
  for (const snippet of ["初次对照", "局部修改", "修正后复查", "60/100", "85/100", "已采用修正版"]) {
    assert.ok(markup.includes(snippet), snippet);
  }
  assert.match(markup, /ref-1\.png\?pack=test/);
  assert.match(markup, /https:\/\/example.org\/ref/);
  assert.match(markup, /candidate\.png\?pack=test/);
  assert.match(markup, /已排除/);
  assert.match(markup, /Move below &lt;marker>/);
  assert.doesNotMatch(markup, /javascript:|<bad>/);
  assert.match(markup, /data-fidelity-version="child"/);
  assert.doesNotMatch(ui.fidelityReportView(candidate, record), /data-fidelity-version/);
  const unchanged = ui.fidelityReportView(source, {...record, status: "insufficient_evidence",
    selected_case_id: source.id, candidate_sha256: null, final_review: null});
  assert.match(unchanged, /证据不足，保留原图/);
  assert.doesNotMatch(unchanged, /candidate\.png|data-fidelity-version/);
});

test("player screenshot observations link to their own evidence and prompt deviations have separate attribution", () => {
  const ui = setup();
  const review = {
    status: "needs_repair", issues: [{observation: "The horizon is level with the wheels", evidence_ids: ["ref-1"],
      reference_observations: [{id: "ref-1", observation: "Roof and road visible <together>"}],
      inference: "The gameplay camera is higher", instruction: "Raise the camera"}],
    brief_issues: [{requirement: "two cacti", observation: "Only rocks appear"}],
  };
  const compared = {...record, initial_review: review, final_review: {...record.final_review,
    original_issues: [], original_brief_issues: [{requirement: "two cacti", observation: "Missing in the original"}]}};
  const markup = ui.fidelityReportView(candidate, compared);
  const visual = markup.match(/<h5>实机截图对照<\/h5>([\s\S]*?)<\/section>/)[1];
  assert.match(visual, /画面所见/);
  assert.match(visual, /截图证据/);
  assert.match(visual, /href="[^"]*ref-1\.png\?pack=test"/);
  assert.match(visual, /Roof and road visible &lt;together>/);
  assert.match(visual, /The gameplay camera is higher/);
  assert.doesNotMatch(visual, /cacti/);
  const prompt = markup.match(/<h5>与原始提示词的偏差<\/h5>([\s\S]*?)<\/section>/)[1];
  assert.match(prompt, /<q data-i18n-skip>two cacti<\/q>/);
  assert.match(prompt, /Only rocks appear/);
  assert.doesNotMatch(prompt, /ref-1|href=|截图证据/);
  assert.match(markup, /盲评中的原图反馈[\s\S]*Missing in the original/);
  const archived = ui.fidelityReportView(source, record);
  assert.doesNotMatch(archived, /与原始提示词的偏差|截图证据|差异判断|盲评中的原图反馈/);
});

test("sources display only the comparable aspects supported by each usable witness", () => {
  const ui = setup();
  const witnesses = [
    {id: "ref-1", usable: true, comparable_aspects: ["camera", "composition", "camera", "toString"]},
    {id: "ref-2", usable: false, comparable_aspects: ["materials"], reason: "Menu"},
  ];
  const markup = ui.fidelityReportView(source, {...record, initial_review: {...record.initial_review, witnesses}});
  const rows = markup.match(/<ul class="fidelity-sources">([\s\S]*?)<\/ul>/)[1].split("</li>");
  assert.match(rows[0], /可比较维度[\s\S]*镜头视角[\s\S]*构图/);
  assert.equal(rows[0].match(/镜头视角/g).length, 1);
  assert.doesNotMatch(rows[0], /材质|toString/);
  assert.match(rows[1], /已排除/);
  assert.doesNotMatch(rows[1], /可比较维度|材质/);
  assert.doesNotMatch(ui.fidelityReportView(source, record), /可比较维度/);
});

test("opening history is read-only and finishing a manual review cannot switch tasks", async () => {
  const body = {innerHTML: ""}, panel = {open: false, isConnected: true};
  const form = {elements: {fidelity_game: field("cs2"), fidelity_mode: field("repair")}};
  const originalTask = {id: "first", case_ids: [source.id]};
  const state = {config: {gameplay_fidelity_available: true}, cases: [source], taskId: "first"};
  let active = source, reads = 0, writes = 0, release;
  const ui = setup({state, getCase: () => active, taskForCase: () => originalTask,
    rememberTask: task => Object.assign(originalTask, task),
    $: selector => ({"[data-fidelity-panel]": panel, "[data-fidelity-body]": body, form})[selector] || null,
    api: async () => { reads++; return {report: null}; },
    post: (path, request) => {
      assert.equal(path, "/api/gameplay-fidelity");
      assert.deepEqual(JSON.parse(JSON.stringify(request)), {case_id: source.id, after_sha256: source.after_sha256, game: "cs2", repair: true});
      writes++;
      return new Promise(resolve => { release = resolve; });
    }});
  ui.bindFidelityPanel();
  assert.equal(reads, 0);
  panel.open = true;
  panel.ontoggle();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(reads, 1);
  assert.equal(writes, 0);
  const pending = form.onsubmit({preventDefault() {}});
  await form.onsubmit({preventDefault() {}});
  assert.equal(writes, 1);
  active = {id: "other", after_sha256: "different"};
  state.taskId = "another";
  panel.open = false;
  panel.isConnected = false;
  release({case: candidate, report: record});
  await pending;
  assert.equal(state.taskId, "another");
  assert.deepEqual(Array.from(originalTask.case_ids), [source.id, candidate.id]);
  assert.equal(ui.fidelityState(candidate).report, record);
  ui.packId = "other-pack";
  assert.ok(!ui.fidelityState(candidate).loaded);
});
