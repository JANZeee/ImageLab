"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = readFileSync(join(__dirname, "../../frontend/api-settings.js"), "utf8");
const h = text => String(text).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll('"', "&quot;");
const roles = {generation: "image-a", edit: "image-a", removal: "image-a", planner: "vision-a", review: "vision-a", recheck: "vision-a"};
const snapshot = {configured: true, verified: true, revision: "first", roles, models: {image: ["image-a", "image-b"], vision: ["vision-a"]}};

function harness(extra = {}) {
  const ui = vm.createContext({h, icon: () => "", btn: () => "", ...extra});
  vm.runInContext(source, ui);
  return ui;
}

test("role selections are limited to their capability, and unavailable models require a new selection", () => {
  const ui = harness();
  const html = ui.apiRoleFields({...snapshot, roles: {...roles, planner: "retired"}}, {
    generation: "image-b", edit: "vision-a", review: '"><unexpected>',
  });
  const field = role => html.match(new RegExp('<select id="api-role-' + role + '"[^>]*>([\\s\\S]*?)</select>'))[1];
  assert.equal((html.match(/<select /g) || []).length, 6);
  assert.match(field("generation"), /value="image-b"[^>]* selected/);
  assert.match(field("edit"), /value="image-a"[^>]* selected/);
  assert.match(field("planner"), /value="" disabled selected[^>]*>retired/);
  assert.doesNotMatch(field("edit"), /vision-a/);
  assert.doesNotMatch(field("recheck"), /image-a/);
  assert.doesNotMatch(html, /<unexpected>/);
});

test("settings requests send candidate secrets only in a same-origin smoke-test body", async () => {
  const calls = [];
  const ui = harness({api: async (...args) => calls.push(args)});
  await ui.requestApiSettings();
  await ui.requestApiSettings("/smoke", {revision: "first", api_key: "candidate-fixture"});
  await ui.requestApiSettings("/models", {revision: "second", roles});
  assert.deepEqual(calls.map(([path]) => path), ["/api/settings", "/api/settings/smoke", "/api/settings/models"]);
  assert.ok(calls.every(([, options, packScoped]) => options.cache === "no-store" && packScoped === false));
  assert.equal(calls[0][1].body, undefined);
  assert.equal(calls[1][1].method, "POST");
  assert.equal(JSON.parse(calls[1][1].body).api_key, "candidate-fixture");
  assert.ok(!calls[2][1].body.includes("candidate-fixture"));
  const content = ui.apiSettingsContent({...snapshot, api_key: "candidate-fixture"}, {});
  assert.match(content, /id="api-key-entry"[^>]*type="password"/);
  assert.ok(!content.includes("candidate-fixture"));
});

test("settings handoff keeps workbench selection and drops unrelated URL data", () => {
  const ui = harness({URL});
  const task = "task-" + "a".repeat(32);
  const old = `http://localhost:8793/?case=race_2&task=${task}&pack=public-scenes-01&boxes=1&api_key=secret#workspace`;
  const next = ui.settingsHandoffUrl("http://127.0.0.1:8766", old, "en");
  assert.equal(next.origin, "http://127.0.0.1:8766");
  assert.equal(next.hash, "#workspace");
  for (const [key, expected] of Object.entries({case:"race_2",task,pack:"public-scenes-01",boxes:"1",lang:"en",settings:"1"})) {
    assert.equal(next.searchParams.get(key), expected);
  }
  assert.ok(!next.href.includes("secret"));
  assert.equal(ui.settingsHandoffUrl("http://127.0.0.1:8766", "http://localhost:8793/#reviewer-secret").hash, "");
  for (const candidate of [null, "not a URL", "https://example.com", "http://localhost:8793",
                           "http://token@127.0.0.1:8766", "http://127.0.0.1:8766/?forward=secret"]) {
    assert.equal(ui.settingsHandoffUrl(candidate, old), null);
  }
});

test("a legacy 404 recovers via one workspace lookup, keeping live drafts in their tab", async () => {
  for (const activeDraft of [false, true]) {
    const calls = [], redirects = [];
    const panel = {innerHTML: "", isConnected: true};
    const health = {app: "RAZERImageLab", workspace_id: "workspace", dataset_id: "dataset"};
    const ui = harness({URL, busy: false, draftChanged: false, composerJobs: new Set(),
      composerDrafts: new Map(activeDraft ? [["task/case", "unsent instruction"]] : []),
      location: {href: "http://127.0.0.1:8793/?case=fixture#library", replace: href => redirects.push(href)},
      dialog: {open: true, addEventListener() {}}, $: () => panel, modal() {},
      api: async (path, options, scoped) => {
        calls.push(path);
        assert.equal(options.method, undefined);
        assert.equal(scoped, false);
        if (path === "/api/health") return health;
        throw Object.assign(new Error("legacy"), {status: 404});
      },
      window: {RazerWorkbenchHost: {resolve: async reported => {
        assert.strictEqual(reported, health);
        return "http://127.0.0.1:8766";
      }}},
    });
    ui.openApiSettings();
    await new Promise(setImmediate);
    assert.deepEqual(calls, ["/api/settings", "/api/health"]);
    assert.equal(redirects.length, activeDraft ? 0 : 1);
    assert.match(panel.innerHTML, /设置<\/a>/);
    assert.equal(panel.innerHTML.includes('target="_blank"'), activeDraft);
    assert.ok(!panel.innerHTML.includes("unsent instruction"));
  }
});

test("opening settings from a handoff consumes only the one-time settings flag", () => {
  const location = {href: "http://localhost:8795/?pack=base&case=track&settings=1#workspace"};
  const state = {from:"library"};
  const ui = harness({URL, location, history: {state, replaceState(saved, title, url) {
    assert.strictEqual(saved, state);
    location.href = url.href;
  }}});
  assert.equal(ui.consumeSettingsLink(), true);
  assert.equal(location.href, "http://localhost:8795/?pack=base&case=track#workspace");
  assert.equal(ui.consumeSettingsLink(), false);
});

test("an older or different workspace can open verified settings without sharing its navigation", async () => {
  for (const hasHealth of [false, true]) {
    const panel = {isConnected:true, innerHTML:""};
    let scopedLookups = 0, productLookups = 0;
    const ui = harness({URL, $: () => panel, modal() {}, dialog: {open:true, addEventListener() {}},
      location: {href:"http://127.0.0.1:8766/?case=private-scene&pack=private-pack#experiments",
        replace() { assert.fail("different workspaces must not auto-navigate"); }},
      api: async path => {
        if (path === "/api/health" && hasHealth) return {app:"RAZERImageLab", workspace_id:"other"};
        throw Object.assign(new Error("legacy"), {status:404});
      },
      window: {FrameI18n:{locale:"en"}, RazerWorkbenchHost: {
        resolve: async () => { scopedLookups++; return null; },
        settingsOrigin: async () => { productLookups++; return "http://127.0.0.1:8795"; },
      }},
    });
    ui.openApiSettings();
    await new Promise(setImmediate);
    assert.equal(scopedLookups, Number(hasHealth));
    assert.equal(productLookups, 1);
    const href = panel.innerHTML.match(/href="([^"]+)"/)[1].replaceAll("&amp;", "&");
    const next = new URL(href);
    assert.equal(next.origin, "http://127.0.0.1:8795");
    assert.deepEqual([...next.searchParams], [["lang","en"],["settings","1"]]);
    assert.equal(next.hash, "");
    assert.match(panel.innerHTML, /rel="noopener noreferrer" target="_blank"/);
  }
});

test("ordinary errors retry in place and pending recovery cannot navigate a closed settings dialog", async () => {
  const run = async (status, closeDuringLookup = false) => {
    const panel = {innerHTML: "", isConnected: true}, dialog = {open: true, addEventListener() {}};
    let lookups = 0;
    const ui = harness({URL, dialog, modal() {}, $: () => panel,
      location: {href: "http://localhost:8793/", replace() { assert.fail("unexpected navigation"); }},
      api: async path => {
        if (path === "/api/health") return {app:"RAZERImageLab"};
        throw Object.assign(new Error("offline"), {status});
      },
      window: {RazerWorkbenchHost: {resolve: async () => {
        lookups++;
        if (closeDuringLookup) dialog.open = false;
        return closeDuringLookup ? "http://localhost:8766" : null;
      }}},
    });
    ui.openApiSettings();
    await new Promise(setImmediate);
    return {html:panel.innerHTML,lookups};
  };
  const offline = await run(503), missing = await run(404), closed = await run(404, true);
  assert.equal(offline.lookups, 0);
  assert.match(offline.html, /offline/);
  assert.equal(missing.lookups, 1);
  assert.match(missing.html, /id="api-reload"/);
  assert.match(missing.html, /旧版工作台/);
  assert.equal(closed.lookups, 1);
  assert.doesNotMatch(closed.html, /href=/);
});

test("provider selector keeps custom endpoints separate and vision-only models out of drawing", () => {
  const ui = harness();
  const vision = "deepseek:deepseek-flash";
  const data = {...snapshot, models: {vision: [vision], image: []},
    connections: {compatible: {base_url: "https://test.example/v1", models: {vision: ["compatible:org/vision"], image: []}},
      deepseek: {verified: true, models: {vision: [vision], image: []}}}};
  const custom = ui.apiSettingsContent(data, {}, "compatible");
  assert.match(custom, /id="api-base".*value="https:\/\/test.example\/v1"/);
  assert.match(custom, /id="api-vision".*value="org\/vision"/);
  const vendor = ui.apiSettingsContent(data, {}, "deepseek");
  assert.doesNotMatch(vendor, /id="api-base"/);
  assert.match(vendor, /id="api-role-generation"[^>]*disabled/);
  assert.match(vendor, /value="deepseek:deepseek-flash"/);
  for (const label of ["Google Gemini", "OpenAI", "DeepSeek", "OpenAI Compatible"]) assert.ok(vendor.includes(label));
});
