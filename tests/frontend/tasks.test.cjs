"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const vm = require("node:vm");
const {webcrypto} = require("node:crypto");

const script = readFileSync(join(__dirname, "../../frontend/tasks.js"), "utf8");

function workbench(sessionStorage) {
  const state = {tasks: [], cases: [], taskId: null, activeId: null};
  const opened = [], errors = [], history = [];
  const location = {href: "http://localhost/", get search() {return new URL(this.href).search;}};
  const ui = vm.createContext({
    state, sessionStorage, location, URL, URLSearchParams, crypto: webcrypto, document: {querySelector: () => null},
    history: {pushState: (_data, _title, url) => {location.href = url.href; history.push(url.href);}},
    getCase: () => state.cases.find(item => item.id === state.activeId),
    singleFrameLabel: () => "", comparisonSource: c => c?.before_url ? {url: c.before_url, reference: false} : null,
    render() {}, toast: text => errors.push(text),
    screenshotModal: id => opened.push(["upload", id]),
    sceneGenerationModal: (reference, id) => opened.push(["generate", id, reference]),
  });
  vm.runInContext(script, ui);
  return {ui, state, location, opened, history, errors};
}

test("opening the workspace does not create a draft; retry after a lost reply recovers the same task", async () => {
  const {ui, location, opened, errors} = workbench();
  const requests = [];
  ui.post = async (path, data) => {
    requests.push(data.request_id);
    assert.equal(path, "/api/tasks");
    if (requests.length === 1) throw Error("lost reply");
    return {task: {id: data.request_id, title: "New task", status: "draft", latest_case_id: null, case_ids: []}};
  };
  ui.loadWorkspaceSelection();
  assert.deepEqual(requests, []);
  await ui.beginTask("new-task");
  await ui.beginTask("new-task");
  assert.equal(requests[0], requests[1]);
  assert.deepEqual(errors, ["lost reply"]);
  assert.equal(new URL(location.href).searchParams.get("task"), requests[1]);
  await ui.beginTask("task-upload");
  assert.deepEqual(opened, [["upload", requests[1]]]);
  assert.equal(requests.length, 2);
  await ui.beginTask("new-task");
  assert.notEqual(requests[2], requests[1]);
});

function tabStorage() {
  const items = new Map();
  return {
    get length() { return items.size; },
    key: i => [...items.keys()][i],
    getItem: k => items.get(k) ?? null,
    setItem: (k, v) => items.set(k, v),
    removeItem: k => items.delete(k),
  };
}

test("a model edit opens on its labeled output and remembers each version's viewer controls", () => {
  const {ui, state, location} = workbench();
  const edit = {id: "added", source_kind: "model_edit", before_url: "/original.png", after_url: "/added.png",
    objects: [{id: "enemy_1", bbox_xyxy: [3,4,7,8]}]};
  const original = {id: "original", source_kind: "screenshot", objects: []};
  state.tasks = [{id: "task", latest_case_id: edit.id, case_ids: [original.id, edit.id]}];
  location.href = "http://localhost/?task=task&case=added#workspace";
  state.catalogReady = false;
  ui.loadWorkspaceSelection();
  state.cases = [original, edit];
  state.catalogReady = true;
  ui.loadWorkspaceSelection();
  assert.deepEqual([state.mode, state.boxes], ["after", true]);
  state.boxes = false;
  state.mode = "difference";
  ui.rememberViewerChoice();
  ui.loadWorkspaceSelection();
  assert.deepEqual([state.mode, state.boxes], ["difference", false]);
  ui.showWorkspaceSelection("task", "original");
  assert.equal(state.boxes, false);
  ui.showWorkspaceSelection("task", "added");
  assert.deepEqual([state.mode, state.boxes], ["difference", false]);
  location.href = "http://localhost/?task=task&case=added&boxes=1&view=compare#workspace";
  ui.loadWorkspaceSelection(true);
  assert.deepEqual([state.mode, state.boxes], ["compare", true]);
  location.href = "http://localhost/?task=task&case=added&boxes=0#workspace";
  ui.loadWorkspaceSelection(true);
  assert.deepEqual([state.mode, state.boxes], ["after", false]);
  ui.showWorkspaceSelection("task", "added", true);
  assert.deepEqual([state.mode, state.boxes], ["after", true]);
  state.cases.push({...edit, id:"fixture", source_kind: "imported"});
  ui.showWorkspaceSelection(null, "fixture");
  assert.deepEqual([state.mode, state.boxes], ["after", false]);
});

function editSession(storage, config = {}) {
  const {ui, state} = workbench(storage);
  state.config = {workspace_id: "workspace-1", dataset_id: "dataset-1", pack: "base", gemini_available: true, ...config};
  state.cases = [{id: "source"}, {id: "branch"}];
  state.tasks = [{id: "task-a", case_ids: ["source", "branch"]}];
  state.activeId = "source"; state.taskId = "task-a";
  ui.icon = () => "";
  ui.h = s => String(s).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
  ui.modelProgress = () => "";
  ui.activeRoute = () => "workspace";
  ui.dialog = {open: false};
  const task = state.tasks[0], source = state.cases[0];
  const form = {dataset: {taskId: task.id, caseId: source.id}, elements: {instruction: {value: ""}},
    querySelector: () => ({}), setAttribute() {}};
  ui.document.querySelector = () => form;
  ui.bindTaskComposer();
  return {ui, state, form, field: form.elements.instruction, view: () => ui.taskComposerView(task, source)};
}

test("refresh restores the exact case draft in its tab and input remains available before API setup", () => {
  const storage = tabStorage(), typed = "\n  去除 <箱子>\n  原样保留阴影  ";
  const first = editSession(storage, {gemini_available: false});
  first.field.value = typed;
  first.field.oninput();
  assert.equal(storage.length, 1);
  assert.equal(storage.getItem(storage.key(0)), typed);
  const reloaded = editSession(storage, {gemini_available: false});
  assert.match(reloaded.view(), />\n\n  去除 &lt;箱子&gt;\n  原样保留阴影  <\/textarea>/);
  assert.doesNotMatch(reloaded.view().match(/<textarea[^>]*>/)[0], /disabled/);
  assert.match(reloaded.view(), /<button type="submit"[^>]*disabled/);
  assert.doesNotMatch(reloaded.ui.taskComposerView({id: "task-b"}, {id: "source"}), /原样保留/);
  assert.doesNotMatch(reloaded.ui.taskComposerView({id: "task-a"}, {id: "branch"}), /原样保留/);
  for (const other of [{dataset_id: "other"}, {pack: "other"}, {workspace_id: "other"}]) {
    assert.doesNotMatch(editSession(storage, other).view(), /原样保留/);
  }
  assert.doesNotMatch(editSession(tabStorage()).view(), /原样保留/);
  reloaded.field.value = "";
  reloaded.field.oninput();
  assert.equal(storage.length, 0);
});

test("failed edit preserves untrimmed text after reload; a successful retry clears only its source draft", async () => {
  const storage = tabStorage(), text = "  提高血量\n保留左侧  ";
  const first = editSession(storage);
  const branchKey = first.ui.composerKey("task-a", "branch");
  first.ui.saveComposerDraft(branchKey, "另一版本");
  first.field.value = text;
  first.field.oninput();
  first.ui.postModelEdit = async () => { throw new Error("model failed"); };
  await first.form.onsubmit({preventDefault() {}});
  assert.match(first.view(), /model failed/);
  assert.ok(first.view().includes(text));
  const next = editSession(storage);
  assert.ok(next.view().includes(text));
  next.field.value = text;
  next.ui.selectCase = id => assert.equal(id, "recovered");
  let calls = 0;
  next.ui.postModelEdit = async (_form, _path, request) => {
    ++calls;
    assert.equal(request.instruction, text.trim());
    return {case: {id: "recovered", parent_case_id: "source"}};
  };
  await next.form.onsubmit({preventDefault() {}});
  assert.equal(calls, 1);
  assert.doesNotMatch(editSession(storage).view(), /提高血量/);
  assert.equal(storage.getItem(branchKey), "另一版本");
});

test("a late success does not consume a newer draft or move its author to another version", async () => {
  const storage = tabStorage(), editor = editSession(storage);
  let finish;
  editor.ui.postModelEdit = () => new Promise(resolve => { finish = resolve; });
  editor.field.value = "first edit";
  const response = editor.form.onsubmit({preventDefault() {}});
  editor.field.value = "newer draft";
  editor.field.oninput();
  finish({case: {id: "saved", parent_case_id: "source"}});
  await response;
  assert.ok(editor.state.tasks[0].case_ids.includes("saved"));
  assert.equal(editor.state.activeId, "source");
  assert.match(editSession(storage).view(), /newer draft/);
});

test("blocked storage keeps the edit usable in memory and protects the unsaved text on unload", () => {
  const denied = () => { throw Error("storage disabled"); };
  const storage = {get length() { return denied(); }, setItem: denied, removeItem: denied};
  const edit = editSession(storage);
  edit.field.value = "stay local";
  edit.field.oninput();
  assert.match(edit.view(), /stay local/);
  assert.equal(vm.runInContext("unsavedComposerKeys.size", edit.ui), 1);
  edit.field.value = "";
  edit.field.oninput();
  assert.doesNotMatch(edit.view(), /stay local/);
  assert.equal(vm.runInContext("unsavedComposerKeys.size", edit.ui), 0);
});

test("a source chosen while New task is pending opens once on the new draft", async () => {
  for (const action of ["task-upload", "task-generate", "task-video"]) {
    const {ui, opened, errors} = workbench();
    let finish, requests = 0;
    ui.post = () => {requests++; return new Promise(resolve => {finish = resolve;});};
    ui.videoModal = id => opened.push(["video", id]);
    const draft = ui.beginTask("new-task");
    const reference = {id: "source"};
    const choice = ui.beginTask(action, reference, true);
    const duplicate = ui.beginTask(action);
    assert.deepEqual(opened, []);
    finish({task: {id: "fresh", status: "draft", case_ids: []}});
    await Promise.all([draft, choice, duplicate]);
    assert.equal(requests, 1);
    assert.deepEqual(errors, []);
    assert.deepEqual(opened, [action === "task-generate" ?
      ["generate", "fresh", reference] : [action.slice(5), "fresh"]]);
  }
});

test("a failed or abandoned draft must not forward a queued choice to the next task", async () => {
  const {ui, location, opened, errors} = workbench();
  for (const mode of ["fail", "leave"]) {
    let finish;
    ui.post = () => new Promise((resolve, reject) => {finish = mode === "fail" ? reject : resolve;});
    const creating = ui.beginTask("new-task");
    const pending = ui.beginTask("task-upload");
    if (mode === "leave") location.href = "http://localhost/#library";
    finish(mode === "fail" ? Error("lost reply") : {task: {id: "old", status: "draft", case_ids: []}});
    await Promise.all([creating, pending]);
  }
  ui.post = async () => ({task: {id: "next", status: "draft", case_ids: []}});
  await ui.beginTask("new-task");
  assert.deepEqual(errors, ["lost reply"]);
  assert.deepEqual(opened, []);
});

test("a delayed task creation does not navigate away from the user's new location", async () => {
  const {ui, location, opened, state} = workbench();
  let resolve;
  ui.post = () => new Promise(accept => {resolve = accept;});
  const creating = ui.beginTask("task-generate");
  location.href = "http://localhost/#library";
  resolve({task: {id: "later", status: "draft", case_ids: []}});
  await creating;
  assert.equal(state.tasks[0].id, "later");
  assert.equal(state.taskId, null);
  assert.deepEqual(opened, []);
});

test("refresh and deep links respect task boundaries including new branches and unrelated legacy cases", () => {
  const {ui, state, location} = workbench();
  state.tasks = [{id: "a", case_ids: ["a0","a1"], latest_case_id: "a1"},
    {id: "b", case_ids: ["b0"], latest_case_id: "b0"}];
  state.cases = [{id: "a0"}, {id:"a1", parent_case_id:"a0"},
    {id:"branch", parent_case_id:"a0"}, {id:"b0"}, {id:"legacy"}];
  location.href = "http://localhost/?task=a&case=b0#workspace";
  ui.loadWorkspaceSelection();
  assert.equal(state.activeId, "a1");
  location.href = "http://localhost/?case=branch#workspace";
  ui.loadWorkspaceSelection();
  assert.equal(state.taskId, "a");
  assert.equal(state.activeId, "branch");
  location.href = "http://localhost/?case=legacy#workspace";
  ui.loadWorkspaceSelection();
  assert.equal(state.activeId, "legacy");
  assert.equal(state.taskId, null);
});

test("the case catalog loads once on demand and cannot reopen a task the user already left", async () => {
  const {ui, state, location} = workbench();
  state.catalogReady = false;
  state.tasks = [{id: "opened", case_ids: ["first"], latest_case_id: "first"},
    {id: "draft", case_ids: [], latest_case_id: null}];
  location.href = "http://localhost/?task=opened#workspace";
  ui.loadWorkspaceSelection();
  assert.equal(state.activeId, "first");
  const calls = [];
  let complete;
  ui.api = path => {calls.push(path); return new Promise(resolve => {complete = resolve;});};
  const first = ui.ensureCatalog();
  assert.equal(ui.ensureCatalog(), first);
  location.href = "http://localhost/?task=draft#workspace";
  complete({cases: [{id: "first"}]});
  assert.equal(await first, true);
  assert.equal(state.taskId, "draft");
  assert.equal(state.activeId, null);
  await ui.ensureCatalog();
  assert.deepEqual(calls, ["/api/cases"]);
});

test("composer scopes drafts and completions to their version and submits a keyboard edit once", async () => {
  const {ui, state} = workbench();
  state.config = {gemini_available: true};
  state.tasks = [{id: "a", case_ids: ["a0"], latest_case_id: "a0"}, {id: "b", case_ids: ["b0"], latest_case_id: "b0"}];
  state.cases = [{id: "a0"}, {id: "b0"}];
  state.activeId = "a0";
  state.taskId = "a";
  ui.activeRoute = () => "workspace";
  ui.dialog = {open: false};
  ui.icon = () => "";
  ui.h = String;
  ui.modelProgress = () => "";
  ui.taskSidebarView = () => "";
  ui.$ = selector => selector === "#task-list" ? {} : null;
  const submitted = [];
  let activeForm, finalResponse;
  ui.document.querySelector = () => activeForm;
  ui.postModelEdit = (_form, url, payload) => {
    submitted.push({url, ...payload});
    return new Promise(resolve => {finalResponse = resolve;});
  };
  let sent;
  const field = {value: "remove one vehicle"};
  const send = {disabled: true}, attrs = {};
  const noDefault = {preventDefault() {}};
  activeForm = {dataset: {taskId: "a", caseId: "a0"}, elements: {instruction: field},
    querySelector: selector => selector === "[type=submit]" ? send : {},
    setAttribute: (key, value) => { attrs[key] = value; },
    requestSubmit: () => { sent = activeForm.onsubmit(noDefault); },
  };
  ui.bindTaskComposer();
  field.oninput();
  assert.match(ui.taskComposerView(state.tasks[0], state.cases[0]), /remove one vehicle/);
  assert.doesNotMatch(ui.taskComposerView(state.tasks[1], state.cases[1]), /remove one vehicle/);
  field.onkeydown({...noDefault, ctrlKey: true, key: "Enter"});
  field.onkeydown({...noDefault, metaKey: true, key: "Enter", repeat: true});
  await activeForm.onsubmit(noDefault);
  assert.equal(attrs["aria-busy"], "true");
  assert.deepEqual(submitted, [{url: "/api/edits/gemini", frame: "after", case_id: "a0", instruction: field.value}]);
  state.taskId = "b";
  state.activeId = "b0";
  finalResponse({case: {id: "a1", parent_case_id: "a0"}});
  await sent;
  assert.equal(state.activeId, "b0");
  assert.equal(state.taskId, "b");
  assert.equal(state.tasks.find(task => task.id === "a").latest_case_id, "a1");
  assert.doesNotMatch(ui.taskComposerView(state.tasks[0], {id: "a0"}), /remove one vehicle/);
});
