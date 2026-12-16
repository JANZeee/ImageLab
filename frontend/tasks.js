"use strict";

function getTask() {
  return state.tasks.find(task => task.id === state.taskId);
}

// New edit tools return their saved case immediately. Follow its image parent
// until the next catalog refresh supplies the server's complete version list.
function taskForCase(id) {
  const seen = new Set();
  while (id && !seen.has(id)) {
    const task = state.tasks.find(item => item.case_ids.includes(id));
    if (task) return task;
    seen.add(id);
    id = state.cases.find(item => item.id === id)?.parent_case_id;
  }
  return null;
}

function rememberTask(task) {
  state.tasks = [task, ...state.tasks.filter(item => item.id !== task.id)];
}

// A version has its own before/after comparison and overlay preferences.
const viewerChoices = new Map();
function rememberViewerChoice() {
  if (state.activeId && !state.predRun)
    viewerChoices.set(state.activeId, {mode: state.mode, boxes: state.boxes, ocr:state.ocr, cut: state.cut});
}

function selectViewer(c, params = null, fromExperiment = false) {
  state.viewerCaseId = c?.id ?? null;
  const saved = viewerChoices.get(c?.id);
  state.cut = saved?.cut ?? 50;
  const toggle = params?.get("boxes");
  const linked = toggle === "0" || toggle === "1";
  const auto = Boolean(state.taskId && c?.source_kind === "model_edit" && c.objects?.length);
  state.boxes = fromExperiment || (linked ? toggle === "1" : saved?.boxes ?? auto);
  const parentOcr = viewerChoices.get(c?.parent_case_id)?.ocr;
  state.ocr = !fromExperiment && (params?.has("ocr") ? params.get("ocr") === "1" : saved?.ocr ?? parentOcr ?? false);
  const view = params?.get("view");
  const chosen = ["compare", "after", "difference"].includes(view) ? view : !linked && saved?.mode;
  const source = comparisonSource(c);
  state.mode = fromExperiment || !source || (source.reference && chosen === "difference")
    ? "after" : chosen || "after";
  if (c && !fromExperiment && (linked || chosen || params?.has("ocr"))) rememberViewerChoice();
}

function showWorkspaceSelection(taskId, caseId, fromExperiment = false) {
  state.taskId = taskId;
  state.activeId = caseId;
  if (!fromExperiment) state.predRun = null;
  state.route = "workspace";
  selectViewer(getCase(), null, fromExperiment);
  const url = new URL(location.href);
  for (const [key, value] of [["task", taskId], ["case", caseId]]) {
    if (value) url.searchParams.set(key, value);
    else url.searchParams.delete(key);
  }
  url.searchParams.delete("boxes");
  url.searchParams.delete("ocr");
  url.searchParams.delete("view");
  url.searchParams.delete("layout");
  url.hash = "workspace";
  if (url.href !== location.href) history.pushState(null, "", url);
  render();
}

function loadWorkspaceSelection(restoreView = false) {
  const params = new URLSearchParams(location.search);
  const taskId = params.get("task"), requested = params.get("case");
  const task = state.tasks.find(item => item.id === taskId);
  const member = requested && (state.catalogReady === false || state.cases.some(item => item.id === requested));
  if (taskId && !task) {
    state.taskId = state.activeId = null;
    toast("当前工作区找不到此任务。");
    return;
  }
  if (task) {
    state.taskId = task.id;
    const inside = member && (task.case_ids.includes(requested) || taskForCase(requested)?.id === task.id);
    state.activeId = inside ? requested : task.latest_case_id;
    if (requested && requested !== state.activeId) toast("当前任务中找不到此版本。");
  } else {
    state.activeId = member ? requested : null;
    state.taskId = member ? taskForCase(requested)?.id || null : null;
    if (requested && !member) toast("当前数据包中找不到指定样本。");
  }
  const c = getCase();
  if (restoreView || c?.id !== state.viewerCaseId)
    selectViewer(c, !requested || requested === c?.id ? params : null);
}

let taskRequestId = null, creatingTask = null;
async function beginTask(action, referenceCase = null, useCurrentReference = false) {
  const origin = location.href;
  const choice = {action, referenceCase, useCurrentReference};
  if (creatingTask) {
    // The source cards are already clickable while the new draft's POST is in flight.
    // Keep the first choice on that draft, without creating another one.
    if (creatingTask.origin === origin && creatingTask.choice.action === "new-task" &&
        ["task-upload", "task-generate", "task-video"].includes(action)) {
      creatingTask.choice = choice;
    }
    return;
  }
  creatingTask = {origin, choice};
  const existing = getTask();
  const starter = document.querySelector("#new-task");
  if (starter) starter.disabled = true;
  try {
    let task = existing;
    if (action === "new-task" || !task || task.status !== "draft") {
      // A lost response can be retried without leaving a duplicate draft.
      taskRequestId ??= crypto.randomUUID();
      const result = await post("/api/tasks", {request_id: taskRequestId});
      task = result.task;
      if (!task?.id) throw new Error("服务返回了无效的数据，请刷新后重试。");
      rememberTask(task);
      taskRequestId = null;
    }
    if (origin !== location.href) { render(); return; }
    ({action, referenceCase, useCurrentReference} = creatingTask.choice);
    showWorkspaceSelection(task.id, task.latest_case_id);
    if (action === "task-video") videoModal(task.id);
    if (action === "task-upload") screenshotModal(task.id);
    if (action === "task-generate") sceneGenerationModal(referenceCase, task.id, useCurrentReference);
    if (action === "new-task") document.querySelector('[data-act="task-upload"]')?.focus();
  } catch (error) {
    toast(error.message);
  } finally {
    creatingTask = null;
    if (starter) starter.disabled = false;
  }
}

let pendingCatalog = null;
function ensureCatalog() {
  if (state.catalogReady) return Promise.resolve(true);
  if (pendingCatalog) return pendingCatalog;
  const version = state.loadVersion;
  pendingCatalog = api("/api/cases").then(catalog => {
    if (version !== state.loadVersion) return false;
    state.cases = catalog.cases;
    state.catalogReady = true;
    state.catalogError = "";
    loadWorkspaceSelection();
    return true;
  }).catch(error => {
    if (version === state.loadVersion) state.catalogError = error.message;
    return false;
  }).finally(() => {
    pendingCatalog = null;
    render();
  });
  return pendingCatalog;
}

// Session storage belongs to this browser tab. Only unsent text is persisted.
const composerDraftPrefix = "razerimagelab.edit-draft.v1/";
const composerDrafts = new Map();
const unsavedComposerKeys = new Set();
try {
  for (let i = 0; i < sessionStorage.length; i++) {
    const key = sessionStorage.key(i);
    if (!key?.startsWith(composerDraftPrefix)) continue;
    const value = sessionStorage.getItem(key);
    if (value && value.length <= 2000) composerDrafts.set(key, value);
  }
} catch { /* In-memory drafts still work when browser storage is unavailable. */ }

function composerKey(taskId, caseId) {
  const {workspace_id, dataset_id, pack} = state.config;
  const scope = workspace_id && dataset_id ? composerDraftPrefix + workspace_id + "/" + dataset_id : "memory";
  return [scope, pack || "base", taskId, caseId].join("/");
}

function saveComposerDraft(key, value) {
  if (value) composerDrafts.set(key, value);
  else composerDrafts.delete(key);
  if (value) unsavedComposerKeys.add(key);
  else unsavedComposerKeys.delete(key);
  if (!key.startsWith(composerDraftPrefix)) return;
  try {
    if (value) sessionStorage.setItem(key, value);
    else sessionStorage.removeItem(key);
    unsavedComposerKeys.delete(key);
  } catch { /* Storage may be disabled or full; keep the in-memory edit usable. */ }
}

const composerErrors = new Map();
const composerJobs = new Set();
function taskComposerView(task, image) {
  const key = composerKey(task.id, image.id);
  const pending = composerJobs.has(key), draft = composerDrafts.get(key) || "";
  const enabled = (state.config.image_edit_available ?? state.config.gemini_available) && !pending;
  const message = composerErrors.get(key) || (!(state.config.image_edit_available ?? state.config.gemini_available)
    ? "请先在 API 与模型设置中连接图像服务。" : "");
  // HTML consumes one newline at the start of a textarea. Supply it before the exact draft.
  return `<form id="task-composer" class="task-composer" data-task-id="${h(task.id)}" data-case-id="${h(image.id)}" aria-busy="${pending}">
    <label for="task-instruction">编辑指令</label>
    <div class="composer-input"><textarea id="task-instruction" name="instruction" rows="2" maxlength="2000" required
      placeholder="下一步想怎样修改这张图像？" aria-describedby="task-edit-status" ${pending ? "disabled" : ""}>
${h(draft)}</textarea>
    <div class="composer-controls"><span data-i18n-skip>${h(state.config.agents?.edit?.split(":")[0] === "openai" ? "OpenAI" : state.config.agents?.edit?.startsWith("compatible:") ? "OpenAI Compatible" : "Gemini")}</span>
      <button type="submit" class="btn lime" ${enabled && draft.trim() ? "" : "disabled"}>${icon("arrow")}执行编辑</button></div></div>
    <p id="task-edit-status" class="composer-feedback" role="status" ${message ? "" : "hidden"}>${h(message)}</p>
    ${modelProgress("正在编辑并审查画面…", pending)}</form>`;
}

function bindTaskComposer() {
  const form = document.querySelector("#task-composer");
  if (!form) return;
  const {taskId, caseId} = form.dataset;
  const key = composerKey(taskId, caseId);
  const field = form.elements.instruction, send = form.querySelector("[type=submit]");
  field.oninput = () => {
    saveComposerDraft(key, field.value);
    composerErrors.delete(key);
    form.querySelector(".composer-feedback").hidden = true;
    send.disabled = !field.value.trim() || !(state.config.image_edit_available ?? state.config.gemini_available) || composerJobs.has(key);
  };
  field.onkeydown = event => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.isComposing) {
      event.preventDefault();
      if (!event.repeat && !send.disabled) form.requestSubmit();
    }
  };
  form.onsubmit = async event => {
    event.preventDefault();
    const submittedText = field.value;
    const instruction = submittedText.trim();
    if (!instruction || !(state.config.image_edit_available ?? state.config.gemini_available) || composerJobs.has(key)) return;
    composerJobs.add(key);
    saveComposerDraft(key, submittedText);
    composerErrors.delete(key);
    form.setAttribute("aria-busy", "true");
    form.querySelector(".composer-feedback").hidden = true;
    let saved;
    try {
      const result = await postModelEdit(form, "/api/edits/gemini", {case_id: caseId, frame: "after", instruction});
      if (!result.case?.id || result.case.parent_case_id !== caseId) throw new Error("服务返回了无效的数据，请刷新后重试。");
      saved = result.case;
      if (composerDrafts.get(key) === submittedText) saveComposerDraft(key, "");
      state.cases = [saved, ...state.cases.filter(record => record.id !== saved.id)];
      const owner = state.tasks.find(item => item.id === taskId);
      if (owner && !owner.case_ids.includes(saved.id)) {
        rememberTask({...owner, latest_case_id: saved.id, case_ids: [...owner.case_ids, saved.id]});
      }
    } catch (error) {
      if (composerDrafts.get(key) === submittedText) composerErrors.set(key, error.message);
    } finally {
      composerJobs.delete(key);
    }
    const stillHere = activeRoute() === "workspace" && state.taskId === taskId && state.activeId === caseId;
    if (stillHere && saved && !composerDrafts.has(key) && !dialog.open && !creatingTask) {
      selectCase(saved.id);
      toast("编辑已保存为新版本。");
    } else if (stillHere) {
      render();
    } else if (saved) {
      // Completing an earlier edit can update navigation without replacing the
      // current task's textarea, cursor, version selection or modal.
      $("#task-list").innerHTML = taskSidebarView(state.tasks, activeRoute() === "workspace" ? state.taskId : null);
      const versions = $(".task-revisions");
      if (versions && state.taskId === taskId) versions.outerHTML = taskVersionsView(getTask(), state.cases, state.activeId);
    }
  };
}
