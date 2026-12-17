"use strict";

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const escapeHTML = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const icons = {
  queue: '<path d="M9 5h12M9 12h12M9 19h12M2 5l1.5 1.5L6 3.5M2 12l1.5 1.5L6 10.5"/><circle cx="4" cy="19" r="1"/>',
  pulse: '<path d="M2 12h5l3-8 4 16 3-8h5"/>',
  reload: '<path d="M20 11a8 8 0 1 0-2 6M20 4v7h-7"/>',
  stop: '<rect x="5" y="5" width="14" height="14" rx="3"/>',
  pause: '<path d="M8 5v14M16 5v14"/>',
  work: '<path d="M3 5h18v14H3z M9 5v14 M6 9h0 M6 12h0"/>',
  library:
    '<rect x="3" y="3" width="7.5" height="7.5" rx="1.6"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="1.6"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="1.6"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1.6"/>',
  flask:
    '<path d="M9 3h6 M10 3v6L4.6 18a2 2 0 0 0 1.8 3h11.2a2 2 0 0 0 1.8-3L14 9V3 M8 15h8"/>',
  compare:
    '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M12 3v18"/>',
  frame: '<path d="M8 3H4v4 M16 3h4v4 M20 17v4h-4 M4 17v4h4 M9 8h6v8H9z"/>',
  panel:
    '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M15 4v16 M6 9h6 M6 12h4"/>',
  file: '<path d="M5 3h9l5 5v13H5z M14 3v5h5 M8 12h8 M8 16h6"/>',
  video: '<rect x="3" y="5" width="13" height="14" rx="3"/><path d="m16 10 5-3v10l-5-3"/>',
  play: '<path d="m9 5 10 7-10 7z" fill="currentColor" stroke="none"/>',
  upload: '<path d="M12 15V3m-5 5 5-5 5 5 M4 15v5h16v-5"/>',
  image:
    '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8" cy="9" r="1"/><path d="m4 18 6-6 4 4 3-3 4 4"/>',
  scene: '<path d="m15 3 1.3 3.7L20 8l-3.7 1.3L15 13l-1.3-3.7L10 8l3.7-1.3L15 3z M20 13v6a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h4 M4 17l5-5 5 5"/>',
  diff: '<circle cx="9" cy="12" r="6"/><circle cx="15" cy="12" r="6"/>',
  box: '<rect x="4" y="4" width="16" height="16" rx="1.5" stroke-dasharray="4 3"/>',
  edit: '<path d="M4 20l4.6-1 11-11-3.6-3.6-11 11z M14.5 5.5l4 4"/>',
  erase: '<path d="m4 13 9-9a2 2 0 0 1 3 0l4 4a2 2 0 0 1 0 3l-8 8H8l-4-4a1.5 1.5 0 0 1 0-2z M8 9l8 7 M11 19h10"/>',
  expand: '<path d="M9 3H3v6 M15 3h6v6 M21 15v6h-6 M3 15v6h6"/>',
  shrink: '<path d="M3 9h6V3 M15 3v6h6 M21 15h-6v6 M9 21v-6H3"/>',
  grip: '<path d="m8.5 8-4 4 4 4 M15.5 8l4 4-4 4"/>',
  left: '<path d="m14.5 5-7 7 7 7"/>',
  right: '<path d="m9.5 5 7 7-7 7"/>',
  check: '<path d="m4 12 5 5L20 6"/>',
  close: '<path d="M6 6l12 12 M18 6 6 18"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
  chart: '<path d="M3 4v16h18 M7 16v-4 M12 16V7 M17 16v-6"/>',
  layers: '<path d="m3 8 9-5 9 5-9 5z m0 5 9 5 9-5 M3 17l9 5 9-5"/>',
  pencil: '<path d="M4 20h5L20 9l-5-5L4 15z M13 6l5 5"/>',
  download: '<path d="M12 3v12m-5-5 5 5 5-5 M4 17v4h16v-4"/>',
  arrow: '<path d="M5 12h14m-5-5 5 5-5 5"/>',
  chevron: '<path d="m6 9 6 6 6-6"/>',
  blind: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
};
const icon = (name) =>
  `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${icons[name] || ""}</svg>`;
const h = escapeHTML;
const routes = {
  workspace: ["工作台", "work", "图像工作台"],
  batches: ["批量生产", "layers", "批量生产"],
  jobs: ["任务中心", "queue", "任务中心"],
  library: ["素材库", "library", "素材库"],
  experiments: ["实验记录", "flask", "实验记录"],
};
const strategies = {
  "diff-envelope": "全图差异外接框",
  components: "连通区域定位",
  "hysteresis-components": "双阈值连通区域",
  "object-regions": "完整实例区域",
};
const initialQuery = new URLSearchParams(location.search);
let packId = initialQuery.get("pack") || "base";
const showcasePack = "public-scenes-01";
function packUrl(path, key = packId) {
  const url = new URL(path, location.origin);
  if (key !== "base" || ["/", "/blind"].includes(url.pathname)) url.searchParams.set("pack", key);
  else url.searchParams.delete("pack");
  return url.pathname + url.search + url.hash;
}
const splitName = (value) =>
  ({ all: "全部", dev: "开发集", test: "测试集", unassigned: "未分组" })[value] || value || "未分组";
const groupName = (value) =>
  ({
    game: "游戏场景",
    public: "公开配对",
    local: "本地样本",
    user: "本地样本",
    imported: "本地样本",
  })[value] || "本地样本";
const state = {
  cases: [],
  catalogReady: false,
  catalogError: "",
  tasks: [],
  taskId: null,
  runs: [],
  run: null,
  predRun: null,
  activeId: null,
  mode: "after",
  cut: 50,
  boxes: initialQuery.get("boxes") === "1",
  ocr: initialQuery.get("ocr") === "1",
  route: "workspace",
  group: "all",
  search: "",
  config: {},
  loadVersion: 0,
  loadingRun: null,
  historyLoaded: false,
  historyError: "",
};
const getCase = () => state.cases.find((c) => c.id === state.activeId);
function singleFrameLabel(c) {
  if (c?.source_kind === "dataset_import") return "导入成图";
  if (c?.source_kind === "generated_scene") return "已生成图像";
  return c?.source_kind === "screenshot" ? "原图" : "";
}
function comparisonSource(c) {
  if (!c?.after_url || c.source_kind === "screenshot" || c.source_kind === "dataset_import") return null;
  if (c.source_kind === "generated_scene") {
    if (!c.reference_url || c.reference_url === c.after_url ||
        (c.reference_sha256 && c.reference_sha256 === c.after_sha256)) return null;
    return {url: c.reference_url, reference: true, left: "参考图", right: "成图"};
  }
  return c.before_url ? {url: c.before_url, reference: false, left: "编辑前", right: "编辑后"} : null;
}
function editFrameLabel(c) {
  if (c.source_kind === "screenshot") return "当前截图";
  return singleFrameLabel(c) || "成图（继续编辑）";
}
const getPrediction = (c) =>
  state.predRun?.per_case?.find(
    (row) =>
      row.case_id === c.id &&
      row.hashes?.after &&
      row.hashes.after === c.after_sha256,
  );
const percent = (v) => (Number.isFinite(v) ? `${(v * 100).toFixed(1)}%` : "—");
const fmtDate = (d) =>
  d && !Number.isNaN(Date.parse(d))
    ? new Intl.DateTimeFormat(document.documentElement.lang || "zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      }).format(new Date(d))
    : "—";
const safeUrl = (s) => {
  try {
    const u = new URL(s, location.href);
    return ["http:", "https:"].includes(u.protocol) ? u.href : "";
  } catch {
    return "";
  }
};
const mediaUrl = (s) => {
  try {
    const u = new URL(s, location.origin);
    return typeof s === "string" && s && u.origin === location.origin
      ? u.pathname + u.search
      : "";
  } catch {
    return "";
  }
};
const btn = (label, action, style = "secondary", glyph = "") =>
  `<button type="button" class="btn ${style}" data-act="${action}">${glyph ? icon(glyph) : ""}${label}</button>`;
const ib = (label, action, glyph) =>
  `<button type="button" class="icon-btn" title="${label}" aria-label="${label}" data-act="${action}">${icon(glyph)}</button>`;
const objectList = (c) => (Array.isArray(c.objects) ? c.objects : []);
const peopleRequests = new Map();
function peopleDetection(c) {
  const detection = c?.people_detection;
  if (!detection || detection.image_sha256 !== c.after_sha256 ||
      detection.image_size?.[0] !== c.width || detection.image_size?.[1] !== c.height ||
      !Array.isArray(detection.objects)) return null;
  return detection;
}
const humanGold = (c) =>
  c.annotation_source === "human" ||
  c.annotation_source === "human_local" ||
  /human/i.test(c.annotation_provenance || "") ||
  c.objects?.some((o) => /human/.test(o.source || ""));
function annotationLabel(c) {
  if (c.removal?.review_object_ids?.length && !c.label_revision)
    return "移除区域标注待复核";
  if (c.has_object_reference && Array.isArray(c.reference_object_ids) &&
      c.reference_object_ids.length < objectList(c).length) return "含待复核对象";
  if (c.annotation_source === "verified_plan_and_pixel_difference")
    return "生成前布局 · 像素校验";
  if (c.layout_plan_id && c.layout_verification?.status === "pass" && !humanGold(c))
    return "生成前布局 · 像素校验";
  if (c.annotation_source === "verified_bar_pixels") return "成图像素校验";
  if (humanGold(c)) return "人工参考框";
  if (c.annotation_source === "asset_alpha") return "素材透明度参考框";
  if (
    objectList(c).length &&
    (c.has_object_reference === false || c.annotation_source === "vlm_estimate")
  )
    return "VLM 候选框";
  if (c.group === "game" && objectList(c).length) return "程序参考框";
  if (objectList(c).length) return "参考框";
  return c.has_object_reference === true ? "已核对 · 无编辑目标" : "未标注";
}
async function api(path, options, packScoped = true) {
  let response;
  try {
    response = await fetch(packScoped ? packUrl(path) : path, options);
  } catch {
    throw new Error("无法连接本地工作台，请检查服务后重试。");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(data?.error || data?.message || `请求失败（${response.status}）`);
    error.status = response.status;
    error.code = data?.code;
    throw error;
  }
  if (!data || typeof data !== "object" || Array.isArray(data)) throw new Error("服务返回了无效的数据，请刷新后重试。");
  return data;
}
const post = (path, payload) => {
  const submit = isImageJob(path) ? postImageJob : api;
  return submit(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
};
function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => el.classList.remove("show"), 2700);
}
function activeRoute() {
  const value = location.hash.slice(1).split("/")[0];
  return routes[value] ? value : "workspace";
}
function navigate(route) {
  if (location.hash !== `#${route}`) {
    location.hash = route;
  } else {
    state.route = route;
    render();
  }
}
function selectCase(id, fromExperiment = false) {
  if (!state.cases.some(c => c.id === id)) return;
  const task = taskForCase(id);
  if (task && !task.case_ids.includes(id)) {
    rememberTask({...task, case_ids: [...task.case_ids, id], latest_case_id: id});
  }
  showWorkspaceSelection(task?.id || null, id, fromExperiment);
}
async function refresh({navigationOnly = false} = {}) {
  const v = ++state.loadVersion;
  const [config, tasks, catalog] = await Promise.all([
    api("/api/config"), api("/api/tasks"), navigationOnly ? null : api("/api/cases"),
  ]);
  if (v !== state.loadVersion) return;
  if (catalog) {
    state.cases = catalog.cases;
    state.catalogReady = true;
    state.catalogError = "";
  }
  state.tasks = tasks.tasks;
  state.historyLoaded = false;
  state.historyError = "";
  applyWorkbenchConfig(config);
  const picker = $("#pack-select");
  picker.replaceChildren(...(config.packs || [{id: "base", title: "基础配对集"}])
    .map(({ id, title }) => new Option(id === showcasePack ? "公开游戏场景" : title, id, false, id === packId)));
  picker.onchange = () => location.assign(packUrl("/" + location.hash, picker.value));
  loadWorkspaceSelection();
  render();
}
function applyWorkbenchConfig(config) {
  state.config = { ...config, pack: packId };
  const memoryNav = $("#game-memory-nav");
  if (memoryNav) memoryNav.hidden = !config.game_memory_available;
  $("#engine-state").dataset.ready = String(config.gemini_available);
  $("#engine-state span").textContent = config.gemini_available ? "API 已配置" : "API 尚未配置";
}
function render() {
  state.route = activeRoute();
  const currentTask = getTask();
  watchVideoTasks();
  const taskLanding = state.route === "workspace" && !state.activeId;
  document.body.classList.toggle("task-start", taskLanding);
  $("#task-list").innerHTML = taskSidebarView(state.tasks, state.route === "workspace" ? state.taskId : null);
  const nav = $("#main-nav");
  nav.innerHTML = Object.entries(routes).filter(([id]) => id !== "experiments")
    .map(
      ([id, [label, glyph]]) =>
        `<a href="#${id}" class="nav-link ${state.route === id ? "active" : ""}" ${state.route === id ? 'aria-current="page"' : ""}>${icon(glyph)}<span>${label}</span></a>`,
    )
    .join("");
  const research = $("#research-nav");
  if (research) research.innerHTML = `<details class="research-nav"><summary>${icon("flask")}<span>研究工具</span>${icon("chevron")}</summary><div class="research-links"><a href="#experiments" ${state.route === "experiments" ? 'aria-current="page"' : ""}>${icon("chart")}实验记录</a><a href="${h(packUrl("/blind"))}">${icon("blind")}盲评</a></div></details>`;
  const heading = state.route === "workspace" ? currentTask?.title || getCase()?.title || (taskLanding ? "新建任务" : "图像工作台") : routes[state.route][2];
  const named = state.route === "workspace" && (currentTask || getCase());
  $("#page-heading").toggleAttribute("data-i18n-skip", Boolean(named));
  $("#page-heading").textContent = heading;
  document.title = `${named ? heading : FrameI18n.t(heading)} · RAZERImageLab`;
  const sub = {
    batches: "",
    jobs: "",
    workspace: "",
    library: `当前数据包中有 ${state.cases.length} 个素材`,
    experiments: "在固定图像对上比较定位策略。",
  };
  $("#page-meta").textContent = sub[state.route];
  $("#page-meta").hidden = !sub[state.route];
  const createActions = btn("打开截图", "import-screenshot", "secondary", "upload") +
    btn("生成场景", "generate-scene", "lime", "scene");
  const actions = {
    batches: "",
    jobs: "",
    workspace: !taskLanding && new URLSearchParams(location.search).has("batch") ?
      `<a class="btn secondary" data-back-to-batch href="#batches">${icon("layers")}返回批次</a>` : "",
    library: (state.config.dataset_exchange_available && /^data-[a-f0-9]{32}$/.test(packId)
      ? `<a class="btn secondary" href="${h(packUrl("/api/datasets/original.zip"))}" download>下载原始数据包</a>` : "") +
      (state.config.dataset_exchange_available ? btn("导入数据包", "import-dataset", "secondary", "upload") : "") +
      (state.config.training_export_available ? btn("训练集导出", "training-export", "secondary", "download") : "") +
      btn("导入图像对", "import", "secondary", "compare") + createActions,
    experiments: btn("冻结对照", "challenge", "secondary", "chart") + btn("运行实验", "run", "lime", "play"),
  };
  $("#page-actions").innerHTML = actions[state.route];
  const body = $("#page-body");
  if (state.route === "batches") {
    body.setAttribute("aria-busy", "false");
    BatchStudio.mount(body, $("#page-actions"));
    return;
  }
  if (state.route === "jobs") {
    body.setAttribute("aria-busy", "false");
    mountJobCenter(body, $("#page-actions"));
    return;
  }
  if (!taskLanding && !state.catalogReady) {
    body.setAttribute("aria-busy", String(!state.catalogError));
    body.innerHTML = state.catalogError
      ? `<div class="empty" role="alert">${h(state.catalogError)} ${btn("重试", "retry-catalog")}</div>`
      : '<div class="loading-panel" role="status">正在读取本地数据…</div>';
    if (!state.catalogError) ensureCatalog();
    return;
  }
  body.setAttribute("aria-busy", "false");
  if (state.route === "workspace" && state.activeId && !getCase()) {
    body.innerHTML = `<div class="empty" role="alert">当前数据包中找不到指定样本。 ${btn("重试", "retry-catalog")}</div>`;
    return;
  }
  if (state.route === "workspace") {
    if (taskLanding && currentTask?.video) {
      renderVideoTask(body, currentTask);
      return;
    }
    body.innerHTML = taskLanding ? taskStartView(currentTask) : workspace();
    bindInspectorTabs();
    bindViewer();
    bindTaskComposer();
    bindFidelityPanel();
    bindHudPlan(getCase());
    if (state.config.frame_annotations_available) bindFrameAnnotations(getCase());
    if (state.config.perception_available) bindPerception(getCase());
    if (state.config.hud_digit_audit_available) bindDigitAudit(getCase());
    if (state.config.pubg_validation_available !== undefined) bindPubgPanel();
  }
  if (state.route === "library") {
    body.innerHTML = library();
    updateLibrary();
  }
  if (state.route === "experiments") {
    if (!state.historyLoaded) {
      body.innerHTML = state.historyError
        ? `<div class="empty" role="alert">${h(state.historyError)}${btn("重试", "retry-history")}</div>`
        : '<div class="loading-panel" role="status">正在加载实验详情…</div>';
      if (!state.historyError) loadHistory();
      return;
    }
    body.innerHTML = experimentPage();
    if (state.runs.length && !state.run && !state.loadingRun)
      openRun(state.runs[0].id, false);
  }
}
let pendingHistory = null;
async function loadHistory() {
  if (pendingHistory) return;
  const version = state.loadVersion;
  pendingHistory = api("/api/experiments");
  try {
    const history = await pendingHistory;
    if (version !== state.loadVersion) return;
    state.runs = history.runs || [];
    state.historyLoaded = true;
    state.historyError = "";
    if (!state.runs.some(r => r.id === state.run?.id)) state.run = null;
  } catch (error) {
    if (version === state.loadVersion) state.historyError = error.message;
  } finally {
    pendingHistory = null;
    if (activeRoute() === "experiments") render();
  }
}
function sourceText(c) {
  return c.id.startsWith("local-") && !c.removal ? " data-i18n-skip" : "";
}
function thumb(c, selected = false) {
  return `<button type="button" class="case-card ${selected ? "selected" : ""}" data-case="${h(c.id)}" ${selected ? 'aria-current="true"' : ""}>
    <div class="thumb"><img loading="lazy" alt="" src="${h(mediaUrl(c.after_url))}"></div>
    <div class="case-copy"><strong${sourceText(c)} title="${h(c.title)}">${h(c.title)}</strong><small>${h(c.width)} × ${h(c.height)}</small>${humanReviewCardStatus(c)}</div></button>`;
}
function workspace() {
  const c = getCase();
  const task = getTask();
  const source = comparisonSource(c);
  const modes = {after: [singleFrameLabel(c) || "成图", "image"]};
  if (source) modes.compare = ["滑动对比", "compare"];
  if (source && !source.reference) modes.difference = ["差异", "diff"];
  const title = task?.root_case_id === c.id ? "<span>图像预览</span>" : `<span${sourceText(c)}>${h(c.title)}</span>`;
  return `<div class="workspace-grid"><section class="panel inspector"><div class="panel-head"><h2 class="panel-title">${icon("image")}${title}</h2><span class="image-size mono">${h(c.width)} × ${h(c.height)}</span></div>
    <div class="viewer" id="viewer"><div class="viewport" id="viewport"></div>
    <div class="viewer-bar"><div class="segmented" role="group" aria-label="查看模式">${Object.entries(modes)
      .map(
        ([mode, [label, glyph]]) =>
          `<button type="button" data-mode="${mode}" class="mode" aria-controls="viewport">${icon(glyph)}${label}</button>`,
      )
      .join("")}</div>
    <div class="viewer-tools"><span class="fine" data-frame-annotation-status role="status"></span>
    <button type="button" class="text-btn" data-target-retry-link hidden>查看重试选项</button>
    <button type="button" class="chip-control" data-act="boxes" title="显示参考框、人物检测框或当前实验预测">${icon("box")}目标框</button>${state.config.frame_annotations_available && !state.predRun ? '<button type="button" class="chip-control" data-act="ocr-boxes"><span>OCR 框</span></button>' : ""}<span class="vert-rule"></span><a class="icon-btn" data-download-image href="${h(mediaUrl(c.after_url))}" download="${h(c.id)}${h(c.after_extension || "")}" aria-label="下载当前图像" title="下载当前图像">${icon("download")}</a>${ib("全屏查看", "fullscreen", "expand")}</div></div></div>${task ? taskComposerView(task, c) : ""}</section>
    ${details(c, task && state.cases.find(item => item.id === task.root_case_id))}
    ${getTask() ? taskVersionsView(getTask(), state.cases, c.id) : ""}</div>`;
}
function ownerInfo(o) {
  return o.owner_id ? ` <small class="fine">归属 ${h(o.owner_id)}</small>` : "";
}
function peoplePanel(c) {
  const detection = peopleDetection(c);
  const request = peopleRequests.get(c.id);
  const configured = state.config.gemini_available;
  const action = request?.pending ? "正在检测…" : detection ? "查看检测结果" : "检测人物";
  const button = `<button type="button" class="text-btn" data-act="detect-people" ${request?.pending || (!detection && !configured) ? "disabled" : ""}>${icon("frame")}${action}</button>`;
  const refresh = detection && configured && detection.model !== state.config.people_detection_model
    ? `<button type="button" class="text-btn" data-act="refresh-people" ${request?.pending ? "disabled" : ""}>重新检测人物</button>` : "";
  const setup = !detection && !configured ? '<p class="fine">连接视觉模型即可检测人物。</p>' : "";
  const error = request?.error ? `<p class="people-error" role="alert">${h(request.error)}</p>` : "";
  let results = "";
  if (detection) {
    const rows = detection.objects.map((o) => `<li><span><b>${h(o.id)}</b> · ${h(o.category)}</span>${Number.isFinite(o.score) ? `<span>置信度 ${percent(o.score)}</span>` : ""}
      <code>[${h(o.bbox_xyxy.join(", "))}) px</code></li>`).join("");
    const path = "/api/annotations/people/" + encodeURIComponent(c.id);
    results = `<p class="fine">${h(detection.model)} · 待人工复核 · ${detection.objects.length} 人</p>
      ${rows ? `<p class="fine">成图像素坐标 [左, 上, 右, 下)</p><ul class="people-list">${rows}</ul>` : '<p class="fine">模型未检出人物。</p>'}
      <div class="people-actions">${rows ? '<button type="button" class="text-btn" data-act="review-people">加入标注草稿并复核</button>' : ""}
        <a class="text-btn" href="${h(packUrl(path))}" download="people.json">${icon("download")}导出 JSON</a>
        <a class="text-btn" href="${h(packUrl(path + "/preview.png"))}" download="people-preview.png">下载标框图</a></div>`;
  }
  return `<section class="people-panel"><div class="object-head">${button}${refresh}</div>${setup}${results}${error}</section>`;
}
async function detectPeople(requestNewDetection = false) {
  const c = getCase();
  if (!c || peopleRequests.get(c.id)?.pending) return;
  if (peopleDetection(c) && !requestNewDetection) {
    state.mode = "after";
    state.boxes = true;
    state.predRun = null;
    render();
    return;
  }
  if (!state.config.gemini_available) return;
  peopleRequests.set(c.id, { pending: true });
  render();
  try {
    const result = await post("/api/annotations/people", {
      case_id: c.id,
      after_sha256: c.after_sha256,
      annotation_revision: c.label_revision || null,
    });
    const detection = peopleDetection(result.case);
    if (!detection || detection.image_sha256 !== c.after_sha256)
      throw new Error("检测结果与当前成图不匹配，请重新载入样本。");
    const current = state.cases.find((item) => item.id === c.id);
    if (current?.after_sha256 === c.after_sha256) {
      current.people_detection = detection;
      if (state.activeId === c.id && state.route === "workspace") {
        state.mode = "after";
        state.boxes = true;
        state.predRun = null;
      }
    }
    peopleRequests.set(c.id, { completed: true });
  } catch (error) {
    peopleRequests.set(c.id, { error: error.message });
    if (error.status === 409) await refresh().catch(() => {});
  } finally {
    if (state.activeId === c.id && state.route === "workspace") render();
  }
}
function objectAnnotationPanel(c) {
  const objects = objectList(c);
  let hasCandidates = false;
  const rows = objects.map(obj => {
    const reference = FrameExport.isReferenceBox(c, obj);
    if (!reference) hasCandidates = true;
    const box = Array.isArray(obj.bbox_xyxy) && obj.bbox_xyxy.length === 4 ? `[${obj.bbox_xyxy.join(", ")}]` : "—";
    return `<li data-object-id="${h(obj.id)}" data-reference="${reference ? "reference" : "candidate"}">
      <div class="object-identity"><strong data-object-category data-i18n-skip>${h(obj.category)}</strong>
        <span class="object-status">${reference ? "参考框" : "待复核候选框"}</span></div>
      <div class="object-position"><span class="object-id" data-i18n-skip>${h(obj.id)}</span>
        <code data-object-bbox>${h(box)}</code></div>${ownerInfo(obj)}</li>`;
  }).join("");
  const pred = getPrediction(c);
  return `<div class="annotation-actions inspector-export">${btn(hasCandidates ? "复核标注" : "标注", "annotate", "secondary", "pencil")}${btn("导出标注", "export-annotations", "secondary", "download")}</div>
    <details class="inspector-fold annotation-block"><summary><span>对象标注 <span class="count">${objects.length}</span></span>${icon("chevron")}</summary>
    ${rows ? `<p class="fine">成图像素坐标 [左, 上, 右, 下)</p><ul class="object-coordinates" data-object-coordinates${objects.length > 5 ? ' tabindex="0" aria-label="对象框坐标"' : ""}>${rows}</ul>` :
      c.source_kind === "model_edit" && !(c.has_object_reference ?? c.ground_truth) ? '<p class="fine">本次审查未提供目标框，可在成图中标注。</p>' : '<p class="fine">当前图像没有已保存的对象框。</p>'}
    ${hasCandidates && c.after_sha256 ? `<button type="button" class="text-btn" data-act="export-candidates" data-candidate-case="${h(c.id)}">${icon("download")}下载候选 JSON</button>` : ""}
    ${pred ? `<div class="fine" style="margin-top:8px;color:var(--cyan)">实验 ${h(state.predRun.id.slice(0, 8))} · 蓝色预测 ${pred.predictions.length} 个框。
      ${Array.isArray(pred.reference_boxes_xyxy) ? "绿色为当次参考框。" : "这次运行未保存参考框。"}</div>` : ""}</details>`;
}
const inspectorTabs = {edit: ["编辑", "edit"], labels: ["数据标注", "layers"], review: ["质量复核", "check"]};
let activeInspectorTab = initialQuery.get("panel")==="review" ? "review" : "edit";

function bindInspectorTabs() {
  const list = $("[data-inspector-tabs]");
  if (!list) return;
  const tabs = $$('[role="tab"]', list);
  function select(tab) {
    activeInspectorTab = tab.dataset.inspectorTab;
    for (const item of tabs) {
      const selected = item === tab;
      item.setAttribute("aria-selected", String(selected));
      item.tabIndex = selected ? 0 : -1;
      document.getElementById(item.getAttribute("aria-controls")).hidden = !selected;
    }
  }
  for (const [index, tab] of tabs.entries()) {
    tab.onclick = () => select(tab);
    tab.onkeydown = event => {
      const next = {ArrowLeft: (index + tabs.length - 1) % tabs.length, ArrowRight: (index + 1) % tabs.length,
        Home: 0, End: tabs.length - 1}[event.key];
      if (next === undefined) return;
      event.preventDefault();
      select(tabs[next]);
      tabs[next].focus();
    };
  }
}

function details(c, rootCase) {
  const prompt = c.generation?.prompt || c.generation_origin?.prompt || rootCase?.generation?.prompt;
  const reference = annotationLabel(c);
  const reviewStatus =
    c.review_status &&
    ({
      pass: "通过",
      fail: "未通过",
      needs_review: "待复核",
      not_requested: "未启用",
      error: "服务异常",
    }[c.review_status] ||
      c.review_status);
  const reasons = Array.isArray(c.review_reasons)
    ? c.review_reasons
    : typeof c.review_reasons === "string"
      ? [c.review_reasons]
      : [];
  const reviewSummary = reviewStatus
    ? `<div class="divider"></div><div><div class="minor-title">模型审查 <span class="pill">${h(reviewStatus)}</span></div>${reasons.length ? `<p class="fine"${sourceText(c)} title="${h(reasons.join("；"))}">${h(reasons.slice(0, 2).join("；").slice(0, 180))}</p>` : ""}</div>`
    : "";
  const sourceTxt =
    typeof c.attribution === "string" ? c.attribution : c.source;
  const sourceLink = c.source_url && safeUrl(c.source_url);
  const layers = c.asset_url && c.alpha_url ? `<div class="divider"></div><div class="row"><a class="text-btn" download="asset.png" href="${h(mediaUrl(c.asset_url))}">前景素材 PNG</a><a class="text-btn" download="alpha.png" href="${h(mediaUrl(c.alpha_url))}">透明度蒙版 PNG</a></div>` : "";
  const reports = objectRepairSummary(c) + layoutCaseReport(c) + intentVerification(c) + removalReport(c) +
    (c.semantic_review || c.semantic_recheck ? semanticTrace(c) : reviewSummary);
  const tool = (act, glyph, title, note) => `<button type="button" class="studio-action" data-act="${act}"><span class="tool-icon">${icon(glyph)}</span><span class="tool-copy"><strong>${title}</strong><small>${note}</small></span>${icon("right")}</button>`;
  const generated = c.source_kind === "generated_scene";
  const edit = tool("edit", "edit", "编辑图像", "调整 HUD、插入素材或使用模型");
  const remove = hasRemovalEditor(state.config) ? tool("remove", "erase",
    generated ? "从生成图中移除对象" : "移除对象", "点选人物、画框或使用蒙版") : "";
  const restore = c.restore_target_id ? `<button type="button" class="studio-action" data-act="restore-insertion" ${pendingRestores.has(c.id) ? "disabled" : ""}><span class="tool-icon">${icon("layers")}</span><span class="tool-copy">
    <strong>撤去刚添加的对象</strong><small><span>从添加前的图层还原</span> · <span data-i18n-skip>${h(c.restore_target_id)}</span></small></span>${icon("right")}</button>` : "";
  const tabs = Object.entries(inspectorTabs).map(([key, [label, glyph]]) => {
    const selected = key === activeInspectorTab;
    return `<button type="button" role="tab" data-inspector-tab="${key}" id="inspector-tab-${key}" aria-controls="inspector-pane-${key}" aria-selected="${selected}" tabindex="${selected ? 0 : -1}">${icon(glyph)}<span>${label}</span>${key === "review" ? '<i data-audit-indicator hidden role="img" aria-label="有数字需复核" title="有数字需复核"></i>' : ""}</button>`;
  }).join("");
  const pane = key => `<section class="inspector-pane" role="tabpanel" id="inspector-pane-${key}" aria-labelledby="inspector-tab-${key}" tabindex="0"${key === activeInspectorTab ? "" : " hidden"}>`;
  return `<aside class="panel notes"><div class="panel-head"><h2 class="panel-title" id="inspector-title">${icon("panel")}编辑工具</h2></div>
    <div class="inspector-tabs" role="tablist" aria-labelledby="inspector-title" data-inspector-tabs>${tabs}</div>
    ${pane("edit")}<div class="studio-actions">${edit + restore + remove}
      ${state.config.hud_glyphs_available && c.after_sha256 ? tool("hud-glyphs", "frame", "HUD 字符校对", "放大核对数字和字母，局部修正") : ""}
      ${canRefineRemoval(c) ? tool("refine-removal", "layers", "调整选区并复用生成图", "修改上次蒙版，无需重新生成") : ""}
      ${tool("layout", "layers", "人物布局", "绘制人物框，放置透明素材")}</div>
      ${prompt ? `<details class="inspector-fold prompt-fold"><summary><span>生成提示词</span>${icon("chevron")}</summary><p class="instruction scene-prompt" data-i18n-skip>${h(prompt)}</p></details>` : ""}
      ${removalSourceLinks(c)}
      ${generationDetails(c)}
      <details class="inspector-fold"><summary>图像详情${icon("chevron")}</summary>
        ${btn("以此图为参考新建任务", "generate-with-reference", "text-btn", "scene")}
        ${c.instruction && c.source_kind !== "generated_scene" ? `<section class="brief"><h3 class="side-label">编辑指令</h3><p class="instruction"${sourceText(c)}>${h(c.instruction)}</p></section>` : ""}
        <dl class="meta-list"><dt>数据来源</dt><dd${sourceText(c)}>${h(c.source || groupName(c.group))}</dd><dt>数据切分</dt><dd>${h(splitName(c.split))}</dd><dt>标注来源</dt><dd>${h(reference)}</dd></dl>
        ${!singleFrameLabel(c) ? `<a class="text-btn" data-download-source href="${h(mediaUrl(c.before_url))}" download="${h(c.id)}-before${h(c.before_extension || "")}">${icon("download")}下载输入画面</a>` : ""}</details>
      <details class="inspector-fold source-note"><summary>来源与授权${icon("chevron")}</summary><p${sourceText(c)}>${h(sourceTxt || "本地提供")} ${h(c.license || "")}</p>
        <dl class="meta-list"><dt>场景分组</dt><dd${sourceText(c)}>${h(c.scene_group || "—")}</dd></dl>
        ${sourceLink ? `<a href="${h(sourceLink)}" target="_blank" rel="noopener noreferrer">查看来源</a>` : ""}${layers}</details>
    </section>
    ${pane("labels")}
      ${state.config.perception_available ? perceptionPanel(c) : ""}
      ${frameAnnotationPanel(c)}
      ${objectAnnotationPanel(c)}
      ${hudPanel(c)}
      ${(c.generation?.hud_plan || c.hud_plan) ? hudPlanPanel(c) : ""}
      <details class="inspector-fold"${peopleRequests.has(c.id) ? " open" : ""}><summary>人物检测${icon("chevron")}</summary>${peoplePanel(c)}</details>
    </section>
    ${pane("review")}
      <div class="studio-actions">${humanReviewButton(c)}
      ${state.config.case_recheck_available && c.after_sha256 && c.before_sha256 ? tool("recheck-case", "frame", "模型复查", "重新核验成图") : ""}
      ${state.config.object_diagnostics_available && c.source_kind === "layout_edit" && c.layout_verification?.objects?.length
        ? tool("inspect-object", "frame", "人物诊断", "核对成图、冻结框和标签") : ""}</div>
      ${state.config.hud_digit_audit_available && c.after_sha256 ? '<section class="people-panel" data-digit-audit aria-live="polite"></section>' : ""}
      ${cs2AuditPanel(c)}
      ${fidelityPanel(c)}
      ${state.config.pubg_validation_available !== undefined ? pubgPanel(c) : ""}
      ${reports ? `<details class="inspector-fold"><summary>校验记录${icon("chevron")}</summary>${reports}</details>` : ""}
    </section></aside>`;
}
function labelTag(side, tag, label) {
  return `<span class="scene-tag ${side}"><b>${tag}</b>${label}</span>`;
}
const overlaySize = new ResizeObserver(() => renderOverlay());
function bindViewer() {
  const c = getCase(),
    v = $("#viewport");
  overlaySize.disconnect();
  if (!v || !c) return;
  const source = comparisonSource(c);
  const alignable = source && !source.reference &&
    (!c.before_width || c.before_width === c.width) &&
    (!c.before_height || c.before_height === c.height);
  const single = singleFrameLabel(c);
  if (!source || (source.reference && state.mode === "difference")) state.mode = "after";
  else if (!alignable && state.mode === "difference") state.mode = "compare";
  const compare = state.mode === "compare",
    diff = state.mode === "difference";
  v.className = "viewport " + state.mode;
  v.style.setProperty("--cut", `${state.cut}%`);
  const img = (url, cls, alt) =>
    `<img class="scene-layer ${cls}" src="${h(mediaUrl(url))}" alt="${alt}" draggable="false">`;
  $("#viewer-image-error")?.remove();
  v.innerHTML =
    img(c.after_url, "after-layer", single || "编辑后图像") +
    (compare || diff ? img(source.url, "before-layer", source.reference ? "参考图" : "编辑前图像") : "") +
    `<svg class="boxes" viewBox="0 0 ${Number(c.width) || 1} ${Number(c.height) || 1}" aria-label="目标位置"></svg>` +
    (compare
      ? `<div class="split-rule"><div class="split-grip">${icon("grip")}</div></div><input class="split-range" type="range" min="0" max="100" value="${state.cut}" aria-label="左右图像比较分界位置">${labelTag("left", "A", source.left)}${labelTag("right", "B", source.right)}`
      : diff
        ? labelTag("left", "Δ", "像素差异")
        : single ? "" : labelTag("right", "B", "编辑后"));
  for (const layer of $$(".scene-layer", v)) {
    const failed = () => {
      if (!layer.isConnected || $("#viewer-image-error")) return;
      v.insertAdjacentHTML("afterend", `<div id="viewer-image-error" class="people-error" role="alert">无法读取画面。 ${btn("重试", "retry-image")}</div>`);
    };
    layer.addEventListener("error", failed, {once: true});
    if (layer.complete && !layer.naturalWidth) failed();
  }
  $$("[data-mode]").forEach((b) => {
    b.classList.toggle("active", b.dataset.mode === state.mode);
    b.setAttribute("aria-pressed", b.dataset.mode === state.mode);
    if (b.dataset.mode === "compare")
      b.title = compare ? "关闭滑动对比" : "拖动绿线查看两张图";
    if (b.dataset.mode === "difference") {
      b.disabled = !alignable;
      b.title = alignable ? "逐像素绝对差" : "图像尺寸不同，无法直接计算像素差";
    }
  });
  $("[data-act=boxes]")?.setAttribute("aria-pressed", String(state.boxes));
  $("[data-act=ocr-boxes]")?.setAttribute("aria-pressed", String(state.ocr));
  $(".split-range")?.addEventListener("input", (e) => {
    state.cut = Number(e.target.value);
    v.style.setProperty("--cut", `${state.cut}%`);
    rememberViewerChoice();
  });
  overlaySize.observe(v);
  renderOverlay();
}
function renderOverlay() {
  const svg = $(".boxes"),
    c = getCase();
  if (!svg || !c) return;
  const url = new URL(location.href);
  if (!state.predRun && (viewerChoices.has(c.id) || state.mode === "after" && state.boxes)) {
    url.searchParams.set("case", c.id);
    url.searchParams.set("boxes", state.boxes ? "1" : "0");
    if (state.mode === "after") url.searchParams.delete("view");
    else url.searchParams.set("view", state.mode);
  } else {
    url.searchParams.delete("boxes");
    url.searchParams.delete("view");
  }
  if (state.ocr) url.searchParams.set("ocr","1");
  else url.searchParams.delete("ocr");
  if (url.href !== location.href) history.replaceState(null, "", url);
  const predictions = getPrediction(c)?.predictions || [];
  const scale = Math.min(svg.clientWidth / c.width, svg.clientHeight / c.height) || 1;
  const stroke = Math.max(c.width / 380, 1.5 / scale),
    font = Math.max(c.width / 85, 11 / scale);
  const captions = [];
  function box(o, colour, label, beside = false, below = false, candidate = false) {
    const b = o.bbox_xyxy;
    if (!Array.isArray(b) || b.length !== 4 || !b.every(Number.isFinite))
      return "";
    const [x, y, r, d] = b,
      caption = h(label);
    const above = y > font * 1.7;
    let textY = above
      ? y - font * 0.43
      : Math.min(c.height - font * 0.3, y + font * 1.2);
    const labelWidth = Math.min(
      c.width,
      Math.max(font * 2.3, Math.min(22, String(label).length) * font * 0.84),
    );
    let labelX = Math.min(x, c.width - labelWidth);
    if (below && d + font * 1.65 < c.height) {
      textY = d + font * 1.25;
    } else if (beside) {
      const gap = font * 0.3;
      if (r + gap + labelWidth <= c.width || x >= labelWidth + gap) {
        labelX = r + gap + labelWidth <= c.width ? r + gap : x - labelWidth - gap;
        textY = Math.min(c.height - font * 0.35, y + font);
      }
    }
    if (o.track_id || candidate) {
      // Keep labels legible when a row of distant targets shares the same horizon.
      labelX = Math.max(0, Math.min((x+r-labelWidth)/2, c.width-labelWidth));
      const step = font * 1.55;
      const fits = top => top >= 0 && top+step < c.height && !captions.some(([l,t,right]) =>
        l < labelX+labelWidth+stroke && right+stroke > labelX && Math.abs(t-top)<step);
      for (let i=0; i<12; i++) {
        const top = y - (i+1)*step;
        if (fits(top)) { textY=top+font; break; }
        if (fits(d+stroke+i*step)) { textY=d+stroke+i*step+font; break; }
      }
      captions.push([labelX,textY-font,labelX+labelWidth]);
    }
    const dash = candidate ? 'data-target-candidate stroke-dasharray="7 4" ' : "";
    return `<g>${o.track_id ? `<title>${h(o.category)} · ${h(o.track_id)}</title>` : ""}<rect ${dash}x="${x}" y="${y}" width="${Math.max(0, r - x)}" height="${Math.max(0, d - y)}" fill="none" stroke="${colour}" stroke-width="${stroke}"/><rect x="${labelX}" y="${textY - font}" width="${labelWidth}" height="${font * 1.35}" fill="${colour}"/><text x="${labelX + font * 0.2}" y="${textY}" fill="#172111" font-size="${font}">${caption}</text></g>`;
  }
  function proposal(o) {
    if (!inFrame(o.bbox_xyxy, c.width, c.height)) return "";
    const label = o.category || o.label || o.id || "";
    return box(o, "#ffbd72", `${FrameI18n.t("待审")} · ${label}`, false, false, true);
  }
  const focused = frameLabelFocus?.id === c.id && frameLabelFocus.sha === c.after_sha256 && state.mode === "after"
    ? box(frameLabelFocus, "#72eafa", frameLabelFocus.label, true) : "";
  const plan = $("[data-layout-toggle][aria-pressed=true]")?.plan;
  const checks = !state.predRun && plan?.id === c.id && plan.sha === c.after_sha256 ? plan.checks : null;
  const plannedRects = (checks || []).map((row,i) => {
    const b = row.planned_xyxy;
    if (!Array.isArray(b) || b.length !== 4 || !b.every(Number.isFinite)) return "";
    const [x,y,r,d] = b;
    return `<g><rect data-planned-box x="${x}" y="${y}" width="${r-x}" height="${d-y}" fill="none"
      stroke="#72eafa" stroke-width="2" stroke-dasharray="6 4" vector-effect="non-scaling-stroke"/>
      <text x="${x}" y="${Math.max(font, y-font*.4)}" font-size="${font}" fill="#72eafa" stroke="#101411"
      stroke-width="${font*.23}" paint-order="stroke">#${i+1}</text></g>`;
  }).join("");
  const people = !state.predRun && (state.boxes || checks)
    ? (checks ? c.reviewedPlayers : c.reviewedTargets) ?? c.reviewedPlayers ?? peopleDetection(c)?.objects ?? [] : [];
  const peopleRects = people.map(o => {
    const n = checks?.findIndex(row=>row.observed_id === o.id) ?? -1;
    const name = {player:"Player",pedestrian:"Pedestrian",person:"Person",vehicle:"Vehicle"}[o.category] || o.id;
    const label = c.discovered && !checks ? (o.label || o.category || o.id).replaceAll("_"," ")
      : o.track_id ? name[0]+" "+o.track_id.slice(-5) : name;
    const colour = o.track_status==="uncertain" ? "#ff8383" : c.discovered && !checks
      ? discoveryColour(o.category) : o.category==="vehicle" ? "#71e4de" : "#ffbd72";
    return box(o,colour,n < 0 ? label : `#${n+1} ${label}`,true, n >= 0);
  }).join("");
  const ocrRects = state.ocr && !state.predRun ? (c.textBoxes || []).map(row => {
    const [x,y,r,b] = row.bbox_xyxy;
    return `<rect data-ocr-box x="${x}" y="${y}" width="${r-x}" height="${b-y}" fill="none" stroke="#71dbff" stroke-width="1" vector-effect="non-scaling-stroke"><title>${h(row.text)}</title></rect>`;
  }).join("") : "";
  const sceneRects = c.showSceneText && !state.predRun ? (c.sceneTexts || []).map(row => {
    const [x,y,r,b] = row.bbox_xyxy;
    const style = row.status === "supported" ? 'stroke="#c8ff65"' : 'stroke="#ffbd72" stroke-dasharray="4 3"';
    return `<rect data-scene-box x="${x}" y="${y}" width="${r-x}" height="${b-y}" fill="none" ${style} stroke-width="2"
      vector-effect="non-scaling-stroke"><title>${h(row.text || FrameI18n.t("未能读取"))}</title></rect>`;
  }).join("") : "";
  const targetRects = (state.boxes
    ? [
        ...(getPrediction(c)
          ? (getPrediction(c).reference_boxes_xyxy || []).map((bbox_xyxy) => ({
              bbox_xyxy,
              category: "运行参考",
            }))
          : objectList(c).filter(o => state.predRun || (c.reviewedTargets == null &&
              !(state.config.frame_annotations_available && c.after_sha256 && c.source_kind === "model_edit")) ||
              c.showEditProposals || FrameExport.isReferenceBox(c,o))
        ).map(o => {
          if (!state.predRun && !FrameExport.isReferenceBox(c, o)) return proposal(o);
          const label = (c.layout_plan_id || c.source_kind === "model_edit") && o.id;
          return box(o, "#adff54", label || o.category || "参考");
        }),
        ...(!state.predRun && !checks ? (c.pendingTargets || []).map(proposal) : []),
        ...predictions.map((p, i) => box(p, "#76dbef", `P${i + 1}`)),
      ].join("")
    : "") + peopleRects;
  svg.innerHTML = ocrRects + sceneRects + targetRects + plannedRects + focused;
  svg.style.clipPath =
    state.mode === "compare" ? "inset(0 0 0 var(--cut))" : "none";
  return Boolean(targetRects);
}
function library() {
  return `<div class="library-tools"><label class="searchbox">${icon("search")}<input class="input" type="search" id="case-search" placeholder="搜索样本名称、指令或来源" aria-label="搜索样本" value="${h(state.search)}"></label><div class="segmented" role="group" aria-label="数据来源">${[
    ["all", "全部"],
    ["game", "游戏场景"],
    ["public", "公开配对"],
    ["local", "本地样本"],
  ]
    .map(
      ([id, label]) =>
        `<button class="mode ${state.group === id ? "active" : ""}" data-group="${id}">${label}</button>`,
    )
    .join(
      "",
    )}</div></div><div class="library-grid" id="library-results"></div>`;
}
function updateLibrary() {
  const target = $("#library-results");
  if (!target) return;
  const query = state.search.trim().toLocaleLowerCase();
  const local = (c) =>
    c.id.startsWith("local-") || !["game", "public"].includes(c.group);
  const filtered = state.cases.filter(
    (c) =>
      (state.group === "all" ||
        (state.group === "local"
          ? local(c)
          : c.group === state.group && !local(c))) &&
        [c.id, c.title, c.instruction, c.generation?.prompt, c.source, c.scene_group,
         ...(c.id.startsWith("local-") ? [] : [FrameI18n.t(c.title), FrameI18n.t(c.instruction)])]
        .join(" ")
        .toLocaleLowerCase()
        .includes(query),
  );
  target.innerHTML = filtered.length
    ? filtered.map((c) => thumb(c)).join("")
    : `<div class="empty">${icon("search")}${state.cases.length ? `没有符合条件的样本。${btn("清除筛选", "clear-filters")}` : "打开截图或生成场景，即可开始编辑。"}</div>`;
}
function experimentPage() {
  if (!state.runs.length)
    return `<div class="empty">${icon("flask")}暂无实验记录。选择定位策略与评测切分即可运行本地基准。<br>${btn("运行首个实验", "run", "lime", "play")}</div>`;
  const r = state.run,
    rows = state.runs;
  const list = `<aside class="panel"><div class="panel-head"><h2 class="panel-title">${icon("layers")}运行历史</h2><span class="count">${rows.length}</span></div><div class="history-list">${rows.map((x) => `<button class="history-item ${r?.id === x.id ? "active" : ""}" data-run="${h(x.id)}"><strong>${h(strategies[x.strategy] || x.method || x.strategy)}</strong><small>${h(fmtDate(x.created_at))} · ${h(splitName(x.split))} · ${h(x.id.slice(0, 8))}</small></button>`).join("")}</div></aside>`;
  if (!r)
    return `<div class="experiment-layout">${list}<div class="loading-panel">正在加载实验详情…</div></div>`;
  const a = r.aggregate || {},
    deltas = r.comparison?.deltas || {};
  const metrics = [
    ["precision", "定位精确率"],
    ["recall", "定位召回率"],
    ["f1", "F1"],
    ["mean_iou", "匹配框平均 IoU"],
  ];
  const denominators = {
    precision: `${a.tp} 命中 / ${a.scored_prediction_count} 个已评分预测`,
    recall: `${a.tp} 命中 / ${a.reference_count} 个参考框`,
    f1: "按所有已评分目标汇总",
    mean_iou: `仅统计 ${a.tp} 个命中框`,
  };
  const boxes = metrics
    .map(
      ([key, name]) =>
        `<div class="metric"><small>${name}</small><strong>${percent(a[key])}</strong><div class="delta">${h(denominators[key])}</div>${Number.isFinite(deltas[key]) ? `<div class="delta">较上次 ${deltas[key] >= 0 ? "+" : ""}${(deltas[key] * 100).toFixed(1)} 个百分点</div>` : ""}</div>`,
    )
    .join("");
  const resultRows = (r.per_case || [])
    .map(
      (x) =>
        `<tr><td>${state.cases.some((c) => c.id === x.case_id) ? `<button class="run-case" data-drill="${h(x.case_id)}">${h(x.title || x.case_id)}</button>` : h(x.title || x.case_id)}</td><td>${h(groupName(x.group))}</td><td class="mono">${x.prediction_status === "skipped_dimension_mismatch" ? "尺寸不同 · 已跳过" : (x.predictions?.length ?? "—")}</td><td class="mono">${x.metrics ? `${x.metrics.tp} / ${x.metrics.fp} / ${x.metrics.fn}` : "无参考框"}</td><td class="mono">${percent(x.background_preservation)}</td></tr>`,
    )
    .join("");
  return `<div class="experiment-layout">${list}<div><section class="panel run-stats"><div class="panel-head"><h2 class="panel-title">${icon("chart")}${h(strategies[r.strategy] || r.method || r.strategy)}</h2><span class="pill lime">${h(splitName(r.split))}</span></div><div class="metrics-grid">${boxes}</div><div class="run-facts"><span>已评分 <b>${h(a.scored_cases)} / ${h(a.case_count)}</b> 组</span><span>保护区保留率 <b>${percent(a.background_preservation)}</b>（${h(a.masked_cases)} 组有保护区）</span><span>耗时 <b>${Number.isFinite(a.elapsed_ms) ? Math.round(a.elapsed_ms) + " ms" : "—"}</b></span></div>${r.comparison ? `<p class="report-meta">变化值相对同一数据切分的上次运行 · ${h(strategies[r.comparison.baseline_strategy] || r.comparison.baseline_strategy)}</p>` : ""}<details class="report-meta"><summary>运行与数据版本</summary><div>运行 ID <code>${h(r.id)}</code></div><div>数据摘要 <code>${h(r.dataset_sha256)}</code></div><div>策略参数 <code>${h(JSON.stringify(r.params || {}))}</code></div></details></section><section class="panel"><div class="panel-head"><h2 class="panel-title">${icon("frame")}逐样本结果</h2><span class="fine">选择样本查看框的位置</span></div><div class="table-wrap"><table><thead><tr><th>图像对</th><th>来源</th><th>预测框</th><th title="以 IoU 0.5 匹配">命中 / 多检 / 漏检</th><th>保护区保留率</th></tr></thead><tbody>${resultRows}</tbody></table></div></section></div></div>`;
}
async function openRun(id, changeRoute = true) {
  const token = Symbol();
  state.loadingRun = token;
  try {
    const run = await api("/api/experiments/" + encodeURIComponent(id));
    if (state.loadingRun !== token) return;
    state.run = run;
    if (changeRoute) navigate("experiments");
    else render();
  } catch (e) {
    if (state.loadingRun === token && activeRoute() === "experiments") {
      $("#page-body").innerHTML =
        `<div class="empty">${h(e.message)} ${btn("重试", "retry", "secondary", "flask")}</div>`;
    }
  } finally {
    if (state.loadingRun === token) state.loadingRun = null;
  }
}
const dialog = $("#modal");
let busy = false;
let annotationDraft = [];
let draftChanged = false;
function mayDiscardDraft() {
  return !draftChanged || window.confirm(FrameI18n.t("放弃尚未保存的更改？"));
}
function modal(title, contents) {
  draftChanged = false;
  dialog.dataset.origin = location.href;
  $("#modal-body").innerHTML =
    `<div class="dialog-head"><h2 id="modal-heading" tabindex="-1">${title}</h2><div class="dialog-tools"><select data-ui-language aria-label="中文 / English"><option value="zh-CN">中文</option><option value="en">English</option></select>${ib("关闭对话框", "dismiss", "close")}</div></div><div class="dialog-main">${contents}</div>`;
  if (!dialog.open) dialog.showModal();
  else $("#modal-heading").focus();
}
function formEnd(label) {
  return `<p class="form-error" role="alert" hidden></p><div class="dialog-foot">${btn("取消", "dismiss", "secondary")}<button type="submit" class="btn lime">${label}</button></div>`;
}
const exportFormats = {
  yolo: ["YOLO", "每个参考框保存为类别编号、归一化中心点和宽高。类别顺序见 classes.txt。"],
  coco: ["COCO", "instances.json 包含类别、图像信息和像素坐标框 [左, 上, 宽, 高]。"],
  framelab: ["RAZERImageLab JSON", "manifest.json 保留对象 ID、像素边界框、属性和归属关系。"],
};
const exportScopes = {
  saved: "当前成图 · 已保存标注",
  pixels: "当前成图 · 像素复读 HUD",
  case: "当前成图 · 仅审核通过",
  pack: "当前数据包 · 仅审核通过",
};
function exportScopePicker(scope) {
  const options = Object.entries(exportScopes).filter(([id]) => id !== "pixels" || state.config.dataset_exchange_available).map(([id, name]) =>
    `<option value="${id}" ${id === scope ? "selected" : ""}>${h(name)}</option>`).join("");
  return `<label for="export-scope">导出范围</label><select id="export-scope">${options}</select>` +
    (state.config.training_export_available ? '<button class="text-btn training-export-link" type="button" data-act="training-export">按训练用途预检与导出</button>' : "");
}
function bindExportScope(format) {
  const control = $("#export-scope", dialog);
  control.onchange = () => exportModal($("#export-format", dialog)?.value || format, "", control.value);
}
function reviewedExportModal(c, format, scope) {
  const options = Object.entries(exportFormats).map(([id, [name]]) =>
    `<option value="${id}" ${id === format ? "selected" : ""}>${h(name)}</option>`).join("");
  const frames = scope === "case" ? [c] : state.cases;
  const approved = frames.filter(row => row.human_review?.status === "approved" && !row.human_review.stale).length;
  modal("导出标注", `<section class="annotation-export">${exportScopePicker(scope)}
    <p class="fine"><span>范围内已审核通过</span> <strong data-reviewed-count>${approved} / ${frames.length}</strong></p>
    <label for="export-format">导出格式</label><select id="export-format">${options}</select>
    <p class="form-help">ZIP 保存已通过的成图和人工审核后的标签。仅含 HUD 的样本单独保存。</p>
    <p role="status" id="export-status"></p>
    <div class="dialog-foot"><button type="button" id="export-download" class="btn lime">${icon("download")}下载 ZIP</button></div></section>`);
  bindExportScope(format);
  const panel = $(".annotation-export", dialog), picker = $("#export-format", panel);
  const range = $("#export-scope", panel), download = $("#export-download", panel), status = $("#export-status", panel);
  const key = packId;
  download.onclick = async () => {
    if (download.disabled) return;
    download.disabled = range.disabled = picker.disabled = true;
    status.className = "";
    status.textContent = "正在校验成图并准备 ZIP…";
    try {
      const kind = picker.value === "framelab" ? "json" : picker.value;
      const params = new URLSearchParams({scope, format: kind});
      if (scope === "case") params.set("case_id", c.id);
      const response = await fetch(packUrl("/api/human-review/export.zip?" + params, key), {cache: "no-store"});
      if (!response.ok) {
        const error = await response.json().catch(() => null);
        throw new Error(error?.error || "导出失败，请检查本地连接后重试。");
      }
      if (!(response.headers.get("Content-Type") || "").startsWith("application/zip")) throw new Error("服务返回了无效的数据，请刷新后重试。");
      const blob = await response.blob();
      if (!dialog.open || !panel.isConnected || getCase()?.id !== c.id || packId !== key) return;
      const filename = `${scope === "case" ? c.id : key}-approved-${kind}.zip`;
      downloadFile({filename, blob});
      status.className = "export-success";
      status.innerHTML = `<span>ZIP 下载已开始。</span> <code>${h(filename)}</code>`;
    } catch (error) {
      status.className = "form-error";
      status.textContent = error instanceof TypeError ? "导出失败，请检查本地连接后重试。" : error.message;
    } finally {
      download.disabled = range.disabled = picker.disabled = false;
    }
  };
}
function exportModal(format = "yolo", notice = "", scope = "") {
  const c = getCase();
  if (!c) return;
  if (!scope) {
    const hasHud = c.hud_readings?.fields?.some(f => f.status === "observed") ||
      c.objects?.some(o => /hud|text|health|combo|score|readout/i.test(o.category));
    scope = state.config.dataset_exchange_available && hasHud && c.has_object_reference !== true ? "pixels" : "saved";
  }
  if (scope === "pixels") return pixelExportModal(c);
  if (scope === "case" || scope === "pack") return reviewedExportModal(c, format, scope);
  const inspected = FrameExport.inspect(c);
  const allowed = ["labeled", "empty"].includes(inspected.status);
  const hud = FrameExport.hudReport(c);
  if (!allowed && hud) {
    modal("导出标注", `<section class="annotation-export"><strong${sourceText(c)}>${h(c.title || c.id)}</strong>${exportScopePicker(scope)}
    <p class="form-help">候选读数可供复核，像素复读标签可在导出范围中选择。</p>
      <div class="dialog-foot">${hudExportButton(c)}</div></section>`);
    bindExportScope(format);
    return;
  }
  const classes = FrameExport.classes(state.cases);
  const counts = new Map();
  if (allowed) {
    for (const obj of c.objects) counts.set(obj.category, (counts.get(obj.category) || 0) + 1);
  }
  const path = packUrl("/media/" + encodeURIComponent(c.id) + "/after");
  modal("导出标注", `<section class="annotation-export">
    <div class="export-sample"><img src="${h(path)}" alt=""><div><strong${sourceText(c)}>${h(c.title || c.id)}</strong>
      <div class="export-meta"><span>${h(c.width)} × ${h(c.height)} px</span><span>参考对象</span><b>${allowed ? inspected.count : "—"}</b></div></div></div>
    ${exportScopePicker(scope)}<label for="export-format">导出格式</label>
    <select id="export-format" aria-describedby="export-format-help">${Object.entries(exportFormats).map(([key, [name]]) =>
      `<option value="${key}" ${key === format ? "selected" : ""}>${name}</option>`).join("")}</select>
    <p class="form-help" id="export-format-help"></p>
    <div class="export-classes"><table><caption>数据包类别</caption><thead></thead><tbody></tbody></table></div>
    <p class="fine">${hud ? "ZIP 包含成图、已保存的对象标注和 HUD 数值 JSON。" : "ZIP 包含当前成图原文件，仅导出已保存的对象标注。其他场景对象和检测候选框需先经人工复核并保存。"}</p>
    ${inspected.status === "empty" ? '<p class="fine">已核对为空，此样本将导出零个参考框。</p>' : ""}
    ${!allowed ? `<p class="form-error">${h(inspected.reason)}</p>` : ""}
    <p role="status" id="export-status"></p>
    <div class="dialog-foot">${hud ? hudExportButton(c) : ""}${!allowed ? btn("标注", "annotate", "secondary", "pencil") : ""}
      <button type="button" id="export-download" class="btn lime" ${allowed ? "" : "disabled"}>${icon("download")}下载 ZIP</button></div>
    </section>`);
  bindExportScope(format);
  const panel = $(".annotation-export", dialog);
  const picker = $("#export-format", panel);
  const download = $("#export-download", panel);
  const status = $("#export-status", panel);
  function showFormat() {
    const nativeFormat = picker.value === "framelab";
    $("#export-format-help", panel).textContent = exportFormats[picker.value][1];
    $("thead", panel).innerHTML = `<tr>${nativeFormat ? "" : '<th scope="col">ID</th>'}<th scope="col">类别名称</th><th scope="col">当前成图对象数</th></tr>`;
    $("tbody", panel).innerHTML = classes.length ? classes.map((name, i) =>
      `<tr>${nativeFormat ? "" : `<td>${i + (picker.value === "coco" ? 1 : 0)}</td>`}<td data-i18n-skip>${h(name)}</td><td>${allowed ? counts.get(name) || 0 : "—"}</td></tr>`).join("") :
      `<tr><td colspan="${nativeFormat ? 2 : 3}">此数据包暂无参考类别。</td></tr>`;
    status.textContent = "";
    status.className = "";
  }
  showFormat();
  status.textContent = notice;
  picker.onchange = showFormat;
  download.onclick = async () => {
    if (!allowed || download.disabled) return;
    download.disabled = picker.disabled = true;
    status.className = "";
    status.textContent = "正在校验成图并准备 ZIP…";
    try {
      const [catalog, response] = await Promise.all([api("/api/cases", {cache: "no-store"}), fetch(path, {cache: "no-store"})]);
      if (!dialog.open || !panel.isConnected) return;
      if (!response.ok) throw new Error("无法读取成图，请重试。");
      const current = catalog.cases.find(item => item.id === c.id);
      if (getCase()?.id !== c.id || !current || state.route !== "workspace") {
        throw new Error("当前样本已变化，请重新打开导出窗口。");
      }
      const referenceVersion = item => JSON.stringify([item.after_sha256, item.width, item.height,
        item.label_revision, item.has_object_reference, item.ground_truth, item.annotation_source, item.objects, item.hud_readings]);
      if (referenceVersion(c) !== referenceVersion(current) ||
          JSON.stringify(classes) !== JSON.stringify(FrameExport.classes(catalog.cases))) {
        state.cases = catalog.cases;
        render();
        exportModal(picker.value, "标注或类别表已更新，请核对后重新下载。");
        return;
      }
      const archive = await FrameExport.build({format: picker.value, caseRecord: current, packCases: catalog.cases,
        packId, image: await response.blob()});
      if (!dialog.open || !panel.isConnected || getCase()?.id !== c.id || state.route !== "workspace") return;
      downloadFile(archive);
      status.className = "export-success";
      status.innerHTML = `<span>ZIP 下载已开始。</span> <code>${h(archive.filename)}</code>`;
    } catch (error) {
      status.className = "form-error";
      status.textContent = error instanceof TypeError ? "导出失败，请检查本地连接后重试。" : error.message;
    } finally {
      picker.disabled = download.disabled = false;
    }
  };
}
function downloadFile(file) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file.blob);
  link.download = file.filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
}
function modelProgress(message, pending = false) {
  return `<div class="model-progress" ${pending ? "" : "hidden"}><span class="model-spinner" aria-hidden="true"></span><span role="status">${h(message)}</span><time aria-hidden="true"></time></div>`;
}
async function postModelEdit(form, path, payload) {
  const progress = $(".model-progress", form), elapsed = $("time", progress);
  const inputs = [...form.elements].filter((el) => !el.disabled);
  inputs.forEach((el) => { el.disabled = true; });
  progress.hidden = false;
  progress.scrollIntoView({block: "nearest"});
  const start = performance.now();
  elapsed.textContent = "0 s";
  const timer = setInterval(() => { elapsed.textContent = `${Math.floor((performance.now() - start) / 1000)} s`; }, 1000);
  try {
    if (path === "/api/edits/gemini") {
      return await FrameEditRequests.send([state.config.workspace_id, state.config.dataset_id, packId],
        payload, request => post(path, request));
    }
    return await post(path, payload);
  } finally {
    clearInterval(timer);
    inputs.forEach((el) => { el.disabled = false; });
    progress.hidden = true;
  }
}
function runModal() {
  const eligible = state.cases.filter(c => !singleFrameLabel(c) && c.split !== "unassigned");
  const count = eligible.filter((c) => c.split === "dev").length;
  modal(
    "运行定位实验",
    `<form id="runner"><p class="form-help">在固定的编辑前后图上预测变化区域，用已有参考框核对定位结果。此次运行在本机完成。</p><label>定位策略<select name="strategy">${(state.config.strategies || Object.keys(strategies))
      .map(
        (key) =>
          `<option value="${h(key)}" ${key === "components" ? "selected" : ""}>${h(strategies[key] || key)}</option>`,
      )
      .join(
        "",
      )}</select></label><label>评测切分<select name="split"><option value="dev">开发集</option><option value="test">测试集</option><option value="all">全部样本</option></select></label><p class="fine" id="run-count">本次评测 ${count} 组图像对。</p>${formEnd("开始运行")}</form>`,
  );
  $("#runner [type=submit]").disabled = !count;
  $("#runner [name=split]").onchange = (e) => {
    const size = eligible.filter(c => e.target.value === "all" || c.split === e.target.value).length;
    $("#run-count").textContent = `本次评测 ${size} 组图像对。`;
    $("#runner [type=submit]").disabled = !size;
  };
}
const challengeOptions = {
  "v2-v3": ["hysteresis-components", "object-regions"],
  "v1-v2": ["components", "hysteresis-components"],
};
function challengeSummary(run, comparison) {
  const scores = run?.summary;
  if (!scores || (run.comparison_id || "v1-v2") !== comparison)
    return '<p class="fine">此对照尚无运行记录。</p>';
  const names = ["baseline", "candidate"].map((role, i) => {
    const key = run.methods?.[role]?.strategy || challengeOptions[comparison][i];
    return h(strategies[key] || key);
  });
  const rows = [scores.baseline, scores.candidate].map((s, i) =>
    `<tr><td>${names[i]}</td><td>${percent(s.f1)}</td><td>${h(s.tp)}</td><td>${h(s.fp)}</td><td>${h(s.fn)}</td></tr>`
  ).join("");
  const diagnostic = run.positive_only ? `<p class="fine">含目标样本 F1 为 ${percent(run.positive_only.baseline.f1)} → ${percent(run.positive_only.candidate.f1)}。${scores.candidate.negative_cases ? `空目标样本中，${names[1]}有 ${h(scores.candidate.negative_cases_with_false_alarms)} / ${h(scores.candidate.negative_cases)} 组出现误报。` : ""}</p>` : "";
  return `<div class="table-wrap"><table><thead><tr><th>定位器</th><th>F1</th><th>命中</th><th>多检</th><th>漏检</th></tr></thead><tbody>${rows}</tbody></table></div><p class="fine">${h(splitName(run.split))} · ${h(scores.candidate.scored)} 组有参考 · ${h(fmtDate(run.created_at))}</p>${diagnostic}`;
}
function challengeModal(run, comparison = "v2-v3") {
  const options = Object.entries(challengeOptions).map(([key, pair]) =>
    `<option value="${key}" ${key === comparison ? "selected" : ""}>${key} · ${pair.map(id => h(strategies[id])).join(" → ")}</option>`
  ).join("");
  modal("冻结参数对照", `<form id="challenge-runner"><label>对照方法<select name="comparison">${options}</select></label><div id="challenge-summary" aria-live="polite"></div><p class="form-help">两种定位器在当前数据包随附的测试图上使用相同输入。实验沿用冻结参数，个人导入和修改的标签不参与本次复测。</p>${formEnd("在测试集运行")}</form>`);
  const form = $("#challenge-runner"), summary = $("#challenge-summary"), picker = form.elements.comparison;
  let version = 0;
  async function loadSummary() {
    const current = ++version, selected = picker.value;
    summary.textContent = "正在读取最近记录…";
    try {
      const {challenge} = await api("/api/challenges/latest?comparison=" + encodeURIComponent(selected));
      if (current === version && form.isConnected) summary.innerHTML = challengeSummary(challenge, selected);
    } catch (error) {
      if (current === version && form.isConnected) summary.textContent = error.message;
    }
  }
  picker.onchange = loadSummary;
  if (run) summary.innerHTML = challengeSummary(run, comparison);
  else loadSummary();
}
function pixelExportModal(c) {
  modal("导出标注", `<section class="annotation-export">${exportScopePicker("pixels")}
    <p>仅导出与当前成图局部盲读一致的文字及坐标。</p><div role="status" id="pixel-status"></div>
    <div class="dialog-foot"><button class="btn lime" id="pixel-check">检查并复读</button></div></section>`);
  bindExportScope("framelab");
  const check=$("#pixel-check",dialog), status=$("#pixel-status",dialog), key=packId;
  check.onclick=async () => {
    check.disabled=true;
    status.textContent=FrameI18n.t("定位与盲读中…");
    try {
      const {report}=await post("/api/pixel-labels",{case_id:c.id,after_sha256:c.after_sha256});
      if (!status.isConnected || key!==packId) return;
      if(report.image_sha256!==c.after_sha256 || report.case_id!==c.id) throw new Error("校对记录与成图不符，请重新打开。");
      const rows=report.rows, matched=rows.filter(r=>r.status==="matched");
      status.innerHTML=rows.length ? `<ul>${rows.map(r=>`<li><code>${h(r.field)} · ${h(r.observed_text || "—")}</code>　<span>${h(FrameI18n.t(r.status==="matched"?"已匹配":"待复核"))}</span></li>`).join("")}</ul>` : h(FrameI18n.t("无可核对字段"));
      if(matched.length) {
        const a=document.createElement("a"); a.className="text-btn"; a.textContent=FrameI18n.t("下载已匹配标签");
        a.href=packUrl("/api/pixel-labels/export.zip?"+new URLSearchParams({case_id:c.id,after_sha256:c.after_sha256}),key);
        a.download=c.id+"-hud.zip"; status.append(a);
      }
    } catch(error) { status.textContent=error.message; }
    finally { check.disabled=false; }
  };
}

function importDatasetModal() {
  modal("导入数据包", `<form id="dataset-import"><label>选择工作台导出的 ZIP<input type="file" class="input" name="archive" accept=".zip,application/zip" required></label>
    <p class="form-help">数据包最大为 256 MiB。</p>${formEnd("导入并打开")}</form>`);
  const form=$("#dataset-import",dialog);
  form.onsubmit=async e=>{
    e.preventDefault();
    const file=form.elements.archive.files[0], button=form.querySelector("[type=submit]");
    if(!file || button.disabled) return;
    if(file.size>256*1024**2) return formError(FrameI18n.t("数据包最大为 256 MiB。"));
    button.disabled=true;
    try {
      button.textContent=FrameI18n.t("正在校验数据包…");
      const response=await fetch(packUrl("/api/datasets/import"),{method:"POST",headers:{"Content-Type":"application/zip"},body:file});
      const result=await response.json();
      if(!response.ok) throw new Error(result.error);
      if(form.isConnected && dialog.open) location.assign(packUrl("/?case="+encodeURIComponent(result.case_id)+"#workspace",result.pack));
    } catch(error) {formError(error.message);}
    finally {button.disabled=false;button.textContent=FrameI18n.t("导入并打开");}
  };
}
function importModal() {
  modal(
    "导入图像对",
    `<form id="importer"><label>样本名称<input name="title" class="input" required maxlength="80" placeholder="例如：雨夜赛道上的蓝色赛车"></label><label>编辑指令<textarea name="instruction" class="input" required maxlength="1500" placeholder="描述原图到成图发生的修改"></textarea></label><div class="field-row"><label>编辑前<input type="file" class="input" name="before" accept="image/png,image/webp,image/jpeg" required></label><label>编辑后<input type="file" class="input" name="after" accept="image/png,image/webp,image/jpeg" required></label></div><p class="form-help">选择显示尺寸一致的单帧 PNG、JPEG 或 WebP，每张最多 8 MiB。导入后可添加人工参考框。</p>
    <label class="check"><input type="checkbox" name="measure_hud"><span>注册原生血条量测</span></label>
    <fieldset name="hud_region" hidden disabled><p class="fine">请在指令中写明起止血量，例如“将血条从100%改为65%”。下方坐标使用原图像素，依次为左、上、右、下。</p>
    <label>血条内部采样区域<input name="track_xyxy" class="input" required placeholder="1005, 1377, 1553, 1393"></label>
    <label>允许修改的范围<input name="support_xyxy" class="input" required placeholder="999, 1368, 1559, 1406"></label></fieldset>
    ${formEnd("保存图像对")}</form>`,
  );
  const form = $("#importer"), region = form.elements.hud_region;
  form.elements.measure_hud.onchange = e => {region.hidden = region.disabled = !e.target.checked;};
}
function screenshotModal(taskId) {
  if (!state.config.screenshot_import_available) {
    modal("打开截图", '<p class="form-help">当前服务版本不支持单张截图。请更新并重启服务。</p>');
    return;
  }
  modal("上传图像", `<form id="screenshot-importer">
    <label class="source-drop">
      <input type="file" name="source_image" aria-label="选择截图" accept="image/png,image/jpeg,image/webp" required>
      <span class="source-drop-art" aria-hidden="true">${icon("upload")}</span>
      <strong class="source-drop-label">拖入图像，或点击选择</strong>
      <small class="source-drop-info">PNG、JPEG 或 WebP，最大 8 MiB</small>
    </label>
    <label>项目名称（可选）<input type="text" name="title" class="input" maxlength="160" placeholder="留空使用创建时间"></label>
    ${state.config.frame_annotations_available ? annotationRequestFields() : ""}
    ${formEnd("打开图像")}</form>`);
  const form = $("#screenshot-importer");
  bindAnnotationRequest(form);
  if (taskId) form.dataset.taskId = taskId;
  const input = form.elements.source_image;
  const zone = $(".source-drop", form);
  const art = $(".source-drop-art", zone);
  const caption = $(".source-drop-label", zone);
  const info = $(".source-drop-info", zone);
  let sequence = 0;
  const submit = $("[type=submit]", form);
  submit.disabled = true;
  input.onchange = async () => {
    const token = ++sequence;
    const file = input.files[0];
    submit.disabled = true;
    formError("");
    zone.classList.remove("is-ready");
    art.innerHTML = icon("upload");
    caption.textContent = "拖入图像，或点击选择";
    info.textContent = "PNG、JPEG 或 WebP，最大 8 MiB";
    if (!file) return;
    let url;
    try {
      validateUpload(file);
      const preview = new Image();
      preview.alt = "";
      url = URL.createObjectURL(file);
      preview.src = url;
      await preview.decode();
      if (token !== sequence || !dialog.open || !form.isConnected) return;
      if (preview.naturalWidth * preview.naturalHeight > 16000000) throw new Error("图片最多 1600 万像素。");
      art.replaceChildren(preview);
      zone.classList.add("is-ready");
      caption.textContent = "点击更换图像";
      info.textContent = `${preview.naturalWidth} × ${preview.naturalHeight} · ${(file.size / 1048576).toFixed(2)} MiB`;
      submit.disabled = false;
    } catch (error) {
      if (token !== sequence || !dialog.open || !form.isConnected) return;
      input.value = "";
      formError(error.name === "EncodingError" ? "无法读取这张图像，请重新选择。" : error.message);
    } finally {
      if (url) URL.revokeObjectURL(url);
    }
  };
  zone.ondragover = e => {
    e.preventDefault();
    if (!busy) zone.classList.add("drag-over");
  };
  zone.ondragleave = e => { if (!zone.contains(e.relatedTarget)) zone.classList.remove("drag-over"); };
  zone.ondrop = e => {
    e.preventDefault();
    zone.classList.remove("drag-over");
    if (busy) return;
    if (e.dataTransfer.files.length !== 1) {
      input.value = "";
      input.onchange();
      formError("每个任务请选择一张起始图像。");
      return;
    }
    input.files = e.dataTransfer.files;
    input.dispatchEvent(new Event("change", {bubbles:true}));
  };
}
function editModal(tab, reuseDraw = false) {
  const c = getCase();
  if (!c && tab !== "remove") return;
  tab ??= "gemini";
  const options = `<label>输入版本<select name="frame">${c ? `<option value="after">${editFrameLabel(c)}</option>` : ""}${c && !singleFrameLabel(c) && tab !== "intent" ? '<option value="before">原图（编辑前）</option>' : ""}${getTask() ? "" : '<option value="upload">上传新截图</option>'}</select></label><label id="new-source-field" hidden>新截图<input class="input" type="file" name="source_image" accept="image/png,image/jpeg,image/webp" disabled></label>`;
  function syncUploadField(form) {
    const upload = form.elements.frame.value === "upload";
    $("#new-source-field", form).hidden = !upload;
    form.elements.source_image.disabled = !upload;
    form.elements.source_image.required = upload;
    if (!upload) form.elements.source_image.value = "";
  }
  const editors = [
    ["gemini", "模型编辑"], ["intent", "按指令改数值"], ["hud", "本地 HUD"], ["composite", "插入素材"],
  ];
  const tabs = `<div class="tabs-inline" role="group" aria-label="编辑方式">${editors.map(([key, label]) => `<button type="button" class="mode ${key === tab ? "active" : ""}" aria-pressed="${key === tab}" data-edit-tab="${key}">${label}</button>`).join("")}</div>`;
  if (tab === "remove" && hasRemovalEditor(state.config)) return openRemovalEditor(c, "", options, syncUploadField, reuseDraw);
  if (tab === "layout") return openLayoutEditor(c);
  if (tab === "intent") return openIntentEditor(c, tabs, options, syncUploadField);
  if (tab === "composite") return openCompositeEditor(c, tabs, options, syncUploadField);
  if (tab === "gemini") {
    const model = state.config.agents?.edit || state.config.gemini_image_model;
    const configured = state.config.image_edit_available ?? state.config.gemini_available;
    const setup = !configured ? '<div class="removal-setup"><strong>此模型尚未配置</strong><p class="form-help"><button type="button" class="text-btn" data-act="api-settings">打开 API 与模型设置</button></p></div>' : "";
    modal(
      "编辑样本",
      `${tabs}${setup}<form id="gemini-editor">${model ? `<p class="form-help">图像模型 · <code>${h(model)}</code></p>` : ""}${options}
        <label>编辑指令<textarea class="input" name="instruction" maxlength="2000" required placeholder="描述要编辑的对象与目标效果"></textarea></label>
        <p class="form-help">视觉模型会对照原图与编辑指令审查成图。</p>
        <label class="check-option"><input type="checkbox" name="annotate_people">成图后检测人物</label>
        ${modelProgress(`正在等待 ${model || "Gemini"} 返回编辑结果…`)}${formEnd("生成编辑图")}</form>`,
    );
    const form = $(`#${tab}-editor`);
    $("[type=submit]", form).disabled = !configured;
    form.elements.frame.onchange = () => syncUploadField(form);
    return;
  }
  const owners = Array.isArray(c.reference_object_ids)
    ? objectList(c).filter(o => c.reference_object_ids.includes(o.id))
    : FrameExport.inspect(c).status === "labeled" ? objectList(c) : [];
  const ownerSelect = `<label id="owner-field" hidden>关联对象（可选）<select name="owner_id" disabled><option value="">不关联</option>${owners.map((o) => `<option value="${h(o.id)}">${h(o.category || "对象")} · ${h(o.id)}</option>`).join("")}</select></label>`;
  modal(
    "编辑样本",
    `${tabs}<form id="hud-editor">${options}${ownerSelect}<div class="hud-preview"><div class="hud-surface"><canvas id="hud-preview" aria-label="血条预览，点击画面设置左上角位置"></canvas></div><span class="note">点击预览设置血条左上角，或输入像素坐标。</span></div><label>血量（%）<input class="input" type="number" name="hp" value="65" min="0" max="100" required></label><div class="field-row three"><label>横坐标 X<input type="number" name="x" class="input" min="0" required></label><label>纵坐标 Y<input type="number" name="y" class="input" min="0" required></label><label>宽度（px）<input type="number" name="width" class="input" min="8" required></label></div><p class="fine">本地绘制 HUD，并同步记录血量与像素框。</p>${formEnd("保存编辑结果")}</form>`,
  );
  const form = $("#hud-editor"),
    canvas = $("#hud-preview");
  const preview = $(".hud-surface", form);
  const note = $(".hud-preview .note", form);
  const submit = $("[type=submit]", form);
  let picture = null,
    version = 0;
  async function reset() {
    const generation = ++version;
    const frame = form.elements.frame.value;
    syncUploadField(form);
    const canAssociate = frame === "after" && owners.length > 0;
    form.elements.owner_id.value = "";
    form.elements.owner_id.disabled = !canAssociate;
    $("#owner-field", form).hidden = !canAssociate;
    submit.disabled = true;
    preview.hidden = true;
    picture = null;
    formError("");
    if (frame === "upload" && !form.elements.source_image.files.length) {
      note.textContent = "选择一张新截图以预览血条。";
      return;
    }
    const image = new Image();
    note.textContent = "正在读取截图…";
    try {
      image.src =
        frame === "upload"
          ? await asDataURL(validateUpload(form.elements.source_image.files[0]))
          : mediaUrl(frame === "before" ? c.before_url : c.after_url);
      await image.decode();
      if (generation !== version || !form.isConnected) return;
      if (image.naturalWidth < 8 || image.naturalHeight < 6)
        throw new Error("截图尺寸过小，无法放置血条。");
    } catch (err) {
      if (generation === version && form.isConnected) {
        formError(err.message || "无法读取图片。");
        note.textContent = "请选择可解码的单帧截图。";
      }
      return;
    }
    picture = image;
    const w = image.naturalWidth,
      ht = image.naturalHeight;
    preview.hidden = false;
    note.textContent = `${w} × ${ht} 像素 · 点击预览设置血条左上角。`;
    submit.disabled = false;
    canvas.width = w;
    canvas.height = ht;
    const size = Math.min(w, Math.max(8, Math.round(w * 0.13)));
    const reference = frame === "after" ? owners[0]?.bbox_xyxy : null;
    form.elements.width.value = size;
    form.elements.width.max = w;
    form.elements.x.value = Math.max(
      0,
      Math.min(
        w - size,
        reference
          ? Math.round((reference[0] + reference[2] - size) / 2)
          : Math.round(w * 0.43),
      ),
    );
    form.elements.y.value = Math.max(
      0,
      Math.min(
        ht - Math.max(6, Math.round(size / 9)),
        reference ? Math.round(reference[1] - size / 7) : Math.round(ht * 0.36),
      ),
    );
    paint();
  }
  function paint() {
    const ctx = canvas.getContext("2d"),
      w = Number(form.elements.width.value),
      x = Number(form.elements.x.value),
      y = Number(form.elements.y.value),
      hp = Number(form.elements.hp.value);
    form.elements.x.max = Math.max(0, canvas.width - w);
    form.elements.y.max = Math.max(
      0,
      canvas.height - Math.max(6, Math.round(w / 9)),
    );
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (picture && picture.complete && picture.naturalWidth)
      ctx.drawImage(picture, 0, 0, canvas.width, canvas.height);
    const ht = Math.max(6, Math.round(w / 9));
    ctx.fillStyle = "#101918";
    ctx.fillRect(x, y, w, ht);
    ctx.fillStyle = "#45504c";
    ctx.fillRect(x + 2, y + 2, Math.max(0, w - 4), ht - 4);
    ctx.fillStyle = "#a3ff49";
    ctx.fillRect(
      x + 2,
      y + 2,
      Math.max(0, Math.round(((w - 4) * hp) / 100)),
      ht - 4,
    );
  }
  canvas.onpointerdown = (e) => {
    const b = canvas.getBoundingClientRect();
    form.elements.x.value = Math.max(
      0,
      Math.min(
        Number(form.elements.x.max),
        Math.round(((e.clientX - b.left) * canvas.width) / b.width),
      ),
    );
    form.elements.y.value = Math.max(
      0,
      Math.min(
        Number(form.elements.y.max),
        Math.round(((e.clientY - b.top) * canvas.height) / b.height),
      ),
    );
    paint();
  };
  form.addEventListener("input", (e) => {
    if (e.target.name !== "frame") paint();
  });
  form.elements.frame.onchange = reset;
  form.elements.source_image.onchange = reset;
  reset();
}
function annotateModal(includePeople = false) {
  const c = getCase();
  if (!c) return;
  annotationDraft = objectList(c).map((o) => ({
    ...o,
    bbox_xyxy: [...o.bbox_xyxy],
  }));
  if (includePeople) {
    for (const o of peopleDetection(c)?.objects || []) {
      if (annotationDraft.some((item) => item.category === o.category &&
          item.bbox_xyxy.every((v, i) => v === o.bbox_xyxy[i]))) continue;
      annotationDraft.push({ candidateId: o.id, category: o.category, bbox_xyxy: [...o.bbox_xyxy] });
    }
  }
  modal(
    "标注最终成图",
    `<form id="annotator"><p class="form-help">在成图上拖出矩形，或直接输入 [左, 上, 右, 下) 像素坐标。保存后此样本使用人工参考框。</p><div class="annotation-stage"><canvas id="annotation-canvas" width="${c.width}" height="${c.height}" aria-label="拖动绘制对象边界框"></canvas></div><label>对象类别<input class="input" id="category" maxlength="80" value="object"></label><div class="box-inputs">${["左 X", "上 Y", "右 X", "下 Y"].map((text, i) => `<label>${text}<input type="number" class="input" id="coord-${i}" step="1"></label>`).join("")}</div><button type="button" class="btn secondary" data-act="add-box">${icon("box")}加入列表</button><div class="draft-list" id="draft-list"></div>${formEnd("保存标注")}</form>`,
  );
  const canvas = $("#annotation-canvas"),
    ctx = canvas.getContext("2d"),
    pic = new Image();
  const form = $("#annotator");
  if (includePeople && annotationDraft.length > objectList(c).length) draftChanged = true;
  form.dataset.caseId = c.id;
  form.dataset.annotationRevision = c.label_revision || "";
  let editingObject = null;
  let start = null,
    drag = null;
  const drawBox = (b, txt, color) => {
    const line = Math.max(2, c.width / 260);
    ctx.strokeStyle = color;
    ctx.lineWidth = line;
    ctx.strokeRect(b[0], b[1], b[2] - b[0], b[3] - b[1]);
    ctx.font = `bold ${Math.max(12, c.width / 47)}px system-ui`;
    ctx.fillStyle = color;
    ctx.fillText(txt, b[0] + 2, Math.max(c.width / 40, b[1] - 3));
  };
  function paint() {
    ctx.clearRect(0, 0, c.width, c.height);
    if (pic.complete && pic.naturalWidth)
      ctx.drawImage(pic, 0, 0, c.width, c.height);
    annotationDraft.forEach((o) => drawBox(o.bbox_xyxy, o.candidateId || o.category,
      o.candidateId ? "#ffbd72" : "#adff54"));
    if (drag) drawBox(drag, $("#category").value, "#76dbef");
  }
  function refreshDraft() {
    $("#draft-list").innerHTML = annotationDraft
      .map(
        (o, i) =>
          `<div class="draft-row"><span>${h(o.category)}${o.candidateId ? ` · ${h(o.candidateId)}` : ""}${ownerInfo(o)}</span><code>${o.bbox_xyxy.join(", ")}</code><button class="text-btn" type="button" aria-label="调整第 ${i + 1} 个框" data-edit-box="${i}">${icon("pencil")}</button><button class="text-btn" type="button" aria-label="删除第 ${i + 1} 个框" data-remove-box="${i}">${icon("close")}</button></div>`,
      )
      .join("");
    paint();
  }
  const coord = (e) => {
    const b = canvas.getBoundingClientRect();
    return [
      Math.round(
        Math.max(
          0,
          Math.min(c.width, ((e.clientX - b.left) * c.width) / b.width),
        ),
      ),
      Math.round(
        Math.max(
          0,
          Math.min(c.height, ((e.clientY - b.top) * c.height) / b.height),
        ),
      ),
    ];
  };
  canvas.onpointerdown = (e) => {
    canvas.setPointerCapture(e.pointerId);
    start = coord(e);
    drag = null;
  };
  canvas.onpointermove = (e) => {
    if (!start) return;
    const [x, y] = coord(e);
    drag = [
      Math.min(x, start[0]),
      Math.min(y, start[1]),
      Math.max(x, start[0]),
      Math.max(y, start[1]),
    ];
    paint();
  };
  canvas.onpointerup = (e) => {
    if (!start) return;
    const [x, y] = coord(e);
    const b = [
      Math.min(x, start[0]),
      Math.min(y, start[1]),
      Math.max(x, start[0]),
      Math.max(y, start[1]),
    ];
    start = null;
    drag = null;
    if (b[0] < b[2] && b[1] < b[3]) {
      b.forEach((v, i) => ($(`#coord-${i}`).value = v));
      addBox();
    }
    paint();
  };
  canvas.onpointercancel = () => {
    start = null;
    drag = null;
    paint();
  };
  function addBox() {
    const cat = $("#category").value.trim();
    const b = [0, 1, 2, 3].map((i) => $(`#coord-${i}`).valueAsNumber);
    if (
      !cat ||
      !b.every(Number.isInteger) ||
      !(
        0 <= b[0] &&
        b[0] < b[2] &&
        b[2] <= c.width &&
        0 <= b[1] &&
        b[1] < b[3] &&
        b[3] <= c.height
      )
    ) {
      formError("请输入类别与图像范围内的有效矩形。");
      return;
    }
    formError("");
    if (editingObject) {
      editingObject.category = cat;
      editingObject.bbox_xyxy = b;
    } else {
      annotationDraft.push({ category: cat, bbox_xyxy: b });
    }
    draftChanged = true;
    resetBoxEditor();
    refreshDraft();
  }
  function resetBoxEditor() {
    editingObject = null;
    [0, 1, 2, 3].forEach((i) => ($(`#coord-${i}`).value = ""));
    $("[data-act=add-box]").innerHTML = icon("box") + "加入列表";
  }
  $("[data-act=add-box]").onclick = addBox;
  $("#draft-list").onclick = (e) => {
    const edit = e.target.closest("[data-edit-box]");
    if (edit) {
      editingObject = annotationDraft[Number(edit.dataset.editBox)];
      $("#category").value = editingObject.category;
      editingObject.bbox_xyxy.forEach((value, i) => {
        $(`#coord-${i}`).value = value;
      });
      $("[data-act=add-box]").innerHTML = icon("check") + "应用调整";
      $("#coord-0").focus();
      return;
    }
    const rm = e.target.closest("[data-remove-box]");
    if (!rm) return;
    const [removed] = annotationDraft.splice(Number(rm.dataset.removeBox), 1);
    draftChanged = true;
    if (removed === editingObject) resetBoxEditor();
    refreshDraft();
  };
  pic.onload = paint;
  pic.src = mediaUrl(c.after_url);
  refreshDraft();
}
function formError(text) {
  const msg = $(".form-error", dialog);
  if (msg) {
    msg.textContent = text;
    msg.hidden = !text;
  }
}
function validateUpload(file) {
  if (
    !file ||
    !["image/png", "image/jpeg", "image/webp"].includes(file.type) ||
    file.size > (state.config.max_upload_bytes || 8 * 1024 ** 2)
  )
    throw new Error("请选择不超过 8 MiB 的 PNG、JPEG 或 WebP 图片。");
  return file;
}
function asDataURL(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("读取图片失败。"));
    reader.onload = () => resolve(reader.result);
    reader.readAsDataURL(file);
  });
}
async function submitModal(event) {
  const form = event.target;
  if (!dialog.contains(form) || form.tagName !== "FORM") return;
  event.preventDefault();
  if (busy || $("[type=submit]", form).disabled) return;
  formError("");
  const commit = $("[type=submit]", form),
    label = FrameI18n.sourceText(commit);
  busy = true;
  commit.disabled = true;
  commit.textContent = "处理中…";
  const active = getCase();
  const origin = location.href;
  try {
    let result;
    if (form.id === "video-generator") {
      await submitVideo(form);
      return;
    }
    if (form.id === "challenge-runner") {
      const picker = form.elements.comparison, comparison = picker.value;
      picker.disabled = true;
      const { challenge } = await post("/api/challenges", {split: "test", comparison});
      state.historyLoaded = false;
      state.historyError = "";
      challengeModal(challenge, comparison);
      return;
    }
    if (form.id === "runner") {
      const detail = await post("/api/experiments", {
        strategy: form.elements.strategy.value,
        split: form.elements.split.value,
      });
      state.run = detail;
      state.predRun = null;
      state.historyLoaded = false;
      state.historyError = "";
      dialog.close();
      navigate("experiments");
      toast("实验已完成");
      return;
    }
    if (form.id === "scene-generator") {
      result = await submitSceneGeneration(form);
    } else if (form.id === "screenshot-importer") {
      result = await post("/api/screenshots", {
        task_id: form.dataset.taskId,
        title: form.elements.title.value.trim(),
        annotation_request: readAnnotationRequest(form),
        source_image: await asDataURL(validateUpload(form.elements.source_image.files[0])),
      });
    } else if (form.id === "importer") {
      const before = validateUpload(form.elements.before.files[0]);
      const after = validateUpload(form.elements.after.files[0]);
      let hudRegistration;
      if (form.elements.measure_hud.checked) {
        hudRegistration = {};
        for (const field of ["track_xyxy", "support_xyxy"]) {
          const parts = form.elements[field].value.trim().split(/[\s,，]+/);
          if (parts.length !== 4 || !parts.every(v => /^\d+$/.test(v)))
            throw new Error("每个区域需要四个非负整数坐标。");
          hudRegistration[field] = parts.map(Number);
        }
      }
      const [a, b] = await Promise.all([asDataURL(before), asDataURL(after)]);
      result = await post("/api/pairs", {
        title: form.elements.title.value,
        instruction: form.elements.instruction.value,
        before: a,
        after: b,
        ...(hudRegistration ? {hud_registration:hudRegistration} : {}),
      });
    } else if (form.id === "intent-editor") {
      result = await submitIntentEditor(form);
    } else if (form.id === "removal-editor") {
      result = await submitRemovalEditor(form);
    } else if (form.id === "composite-editor") {
      result = await submitCompositeEditor(form, active);
    } else if (form.id === "hud-editor") {
      const payload = { frame: form.elements.frame.value };
      if (payload.frame === "upload")
        payload.source_image = await asDataURL(
          validateUpload(form.elements.source_image.files[0]),
        );
      else payload.case_id = active.id;
      for (const key of ["x", "y", "width", "hp"])
        payload[key] = Number(form.elements[key].value);
      if (payload.frame === "after" && form.elements.owner_id.value) {
        payload.owner_id = form.elements.owner_id.value;
      }
      result = await post("/api/edits/hud", payload);
    } else if (form.id === "gemini-editor") {
      const frame = form.elements.frame.value;
      const payload = { frame, instruction: form.elements.instruction.value };
      if (form.elements.annotate_people.checked) payload.annotate_people = true;
      if (frame === "upload")
        payload.source_image = await asDataURL(
          validateUpload(form.elements.source_image.files[0]),
        );
      else payload.case_id = active.id;
      result = await postModelEdit(form, "/api/edits/gemini", payload);
    } else if (form.id === "annotator") {
      if ([0, 1, 2, 3].some((i) => $(`#coord-${i}`).value !== ""))
        throw new Error("请先将填写的坐标加入列表。");
      result = await post("/api/annotations", {
        case_id: form.dataset.caseId,
        annotation_revision: form.dataset.annotationRevision || null,
        objects: annotationDraft.map(({ id, category, bbox_xyxy }) => ({
          ...(id ? { id } : {}),
          category,
          bbox_xyxy,
        })),
      });
    }
    if (location.href !== origin || !dialog.open || !form.isConnected) return;
    const saved = result?.case || result;
    if (form.id === "scene-generator" && result?.report) rememberFidelity(saved, result.report, true);
    if (result?.pubg_validation_report || result?.pubg_validation_error) rememberPubgResult(saved, result);
    if (result?.task) rememberTask(result.task);
    state.predRun = null;
    if (saved?.people_detection_error)
      peopleRequests.set(saved.id, { error: `成图已保存。人物检测失败，可在此重试。${saved.people_detection_error}` });
    try {
      await refresh();
    } catch (error) {
      if (!saved?.id) throw error;
      state.cases = [...state.cases.filter(item => item.id !== saved.id), saved];
    }
    if (saved?.id && !state.cases.some(item => item.id === saved.id)) state.cases.push(saved);
    if (location.href !== origin || !dialog.open || !form.isConnected) return;
    dialog.close();
    if (saved?.id) selectCase(saved.id);
    if (form.id === "annotator") {
      state.boxes = true;
      state.mode = "after";
      bindViewer();
      toast("人工标注已保存");
    } else if (saved?.people_detection_error || saved?.people_detection) {
      state.mode = "after";
      state.boxes = Boolean(saved.people_detection);
      bindViewer();
      toast(saved.people_detection_error ? "成图已保存，请在人物检测区重试。" : "成图与人物检测结果已保存");
    } else if (form.id === "removal-editor") {
      toast("移除结果已保存，可点击「滑动对比」查看变化。");
    } else if (form.id === "screenshot-importer" || form.id === "scene-generator") {
      toast("任务图像已保存");
    } else {
      toast(getTask() ? "编辑版本已保存" : "已保存新样本");
    }
  } catch (err) {
    if (location.href !== origin || !dialog.open || !form.isConnected) return;
    formError(err.message);
    if (form.id === "intent-editor" && err.status === 409) {
      const retry = $("#recheck-intent", form);
      retry.hidden = false;
      retry.onclick = async () => {
        const text = form.elements.instruction.value;
        const id = form.elements.target_id.value;
        const engine = form.elements.engine.value;
        try {
          await refresh();
          editModal("intent");
          const newForm = $("#intent-editor");
          if ([...newForm.elements.target_id.options].some((o) => o.value === id)) {
            newForm.elements.target_id.value = id;
            newForm.elements.target_id.dispatchEvent(new Event("change"));
          }
          if ([...newForm.elements.engine.options].some((o) => o.value === engine)) {
            newForm.elements.engine.value = engine;
            newForm.elements.engine.dispatchEvent(new Event("change"));
          }
          newForm.elements.instruction.value = text;
        } catch (error) { formError(error.message); }
      };
    }
  } finally {
    busy = false;
    if (form.id === "challenge-runner") form.elements.comparison.disabled = false;
    commit.disabled = false;
    commit.textContent = label;
    if (form.id === "removal-editor" && dialog.open && form.isConnected) form.pointRemoval.paint();
  }
}
dialog.addEventListener("submit", submitModal);
dialog.addEventListener("input", e => {
  if (e.target.closest("form:not(#runner):not(#challenge-runner), #layout-draft, #layout-assets")) draftChanged = true;
});
window.addEventListener("beforeunload", event => {
  if (composerJobs.size || unsavedComposerKeys.size || (dialog.open && (busy || draftChanged))) {
    event.preventDefault();
    event.returnValue = true;
  }
});
dialog.addEventListener("cancel", (e) => {
  if (busy || !mayDiscardDraft()) e.preventDefault();
});
dialog.addEventListener("click", (e) => {
  if (e.target === dialog && !busy) {
    const b = dialog.getBoundingClientRect();
    if (
      (e.clientX < b.left ||
      e.clientX > b.right ||
      e.clientY < b.top ||
      e.clientY > b.bottom) && mayDiscardDraft()
    )
      dialog.close();
  }
});
document.addEventListener("input", (e) => {
  if (e.target.id === "case-search") {
    state.search = e.target.value;
    updateLibrary();
  }
});
document.addEventListener("click", async (e) => {
  const el = e.target.closest("button,a");
  if (!el || el.disabled) return;
  if (busy && dialog.contains(el)) return;
  const taskAction = el.dataset.act;
  if (["new-task", "task-upload", "task-generate", "task-video"].includes(taskAction)) {
    await beginTask(taskAction);
    return;
  }
  if (taskAction === "select-task") {
    const task = state.tasks.find(item => item.id === el.dataset.taskId);
    if (task) showWorkspaceSelection(task.id, task.latest_case_id);
    return;
  }
  if (taskAction === "task-version") {
    if (getTask()?.case_ids.includes(el.dataset.caseId)) selectCase(el.dataset.caseId);
    return;
  }
  if (el.dataset.intentExample) {
    if (!mayDiscardDraft()) return;
    selectCase(el.dataset.intentExample);
    editModal("intent");
    return;
  }
  if (el.dataset.editTab) {
    if (el.getAttribute("aria-pressed") === "true" || !mayDiscardDraft()) return;
    editModal(el.dataset.editTab);
    return;
  }
  if (el.dataset.case) {
    selectCase(el.dataset.case);
    return;
  }
  if (el.dataset.mode) {
    state.mode = el.dataset.mode === "compare" && state.mode === "compare" ? "after" : el.dataset.mode;
    rememberViewerChoice();
    bindViewer();
    return;
  }
  if (el.dataset.group) {
    state.group = el.dataset.group;
    render();
    return;
  }
  if (el.dataset.run) {
    await openRun(el.dataset.run);
    return;
  }
  if (el.dataset.drill) {
    state.predRun = state.run;
    state.boxes = true;
    selectCase(el.dataset.drill, true);
    if (!getPrediction(getCase()))
      toast("当前图片与运行快照不匹配，已隐藏历史预测。");
    state.mode = "after";
    bindViewer();
    return;
  }
  const act = el.dataset.act;
  if (!act) return;
  if (act === "human-review") {
    await humanReviewModal(getCase());
    return;
  }
  if (act === "api-settings") {
    if (!dialog.open || mayDiscardDraft()) openApiSettings();
    return;
  }
  if (act === "refine-removal" && canRefineRemoval(getCase())) {
    editModal("remove", true);
    return;
  }
  if (act === "challenge") {
    challengeModal();
    return;
  }
  if (act === "dismiss") {
    if (!busy && mayDiscardDraft()) dialog.close();
    return;
  }
  if (act === "edit") {
    editModal();
    return;
  }
  if (act === "remove" && hasRemovalEditor(state.config)) {
    editModal("remove");
    return;
  }
  if (act === "restore-insertion") {
    await restoreInsertion(getCase(), el);
    return;
  }
  if (act === "layout") {
    openLayoutEditor(getCase());
    return;
  }
  if (act === "inspect-object") {
    openObjectDiagnostics(getCase());
    return;
  }
  if (act === "recheck-case") {
    await recheckSavedCase(getCase());
    return;
  }
  if (act === "cs2-feedback") {
    const c=getCase(), pack=packId;
    el.disabled=true;
    el.textContent=FrameI18n.t("正在反馈修复…");
    try {
      const result=await post("/api/reviews/cs2-feedback",{case_id:c.id,after_sha256:c.after_sha256});
      if (packId!==pack || getCase()?.id!==c.id) return;
      const saved={...result.case,cs2_feedback_report:result.report};
      await refresh();
      if (packId!==pack || (getCase() && ![c.id,saved.id].includes(getCase().id))) return;
      state.cases=[...state.cases.filter(row=>row.id!==saved.id),saved];
      selectCase(saved.id);
      const panel=$("[data-cs2-audit]");
      if (panel) panel.open=true;
      toast(result.report.visual_decision==="pixels_adopted" ? "修复采用" : "保留原图");
    } finally {
      if (el.isConnected) {el.disabled=false;el.textContent=FrameI18n.t("诊断并修复");}
    }
    return;
  }
  if (act === "cs2-page-audit") {
    const c=getCase(), pack=packId;
    el.disabled=true;
    el.textContent=FrameI18n.t("同页型校对中…");
    try {
      const {report}=await post("/api/reviews/cs2-page",{case_id:c.id,after_sha256:c.after_sha256});
      if (packId===pack && getCase()?.id===c.id && report.image_sha256===c.after_sha256) {
        c.cs2_page_audit=report;
        delete c.cs2_page_audit_error;
        render();
        const panel=$("[data-cs2-audit]");
        if (panel) panel.open=true;
      }
    } finally {
      if (el.isConnected) {el.disabled=false;el.textContent=FrameI18n.t("核对页面与数字归属");}
    }
    return;
  }
  if (act === "annotate") {
    annotateModal();
    return;
  }
  if (act === "export-annotations") {
    exportModal();
    return;
  }
  if (act === "training-export" && state.config.training_export_available) {
    const origin = location.href;
    if (!state.catalogReady && !await ensureCatalog()) return toast(state.catalogError || "请重试。");
    if (origin !== location.href) return;
    trainingExportModal(state.route === "library" ? "pack" : "case");
    return;
  }
  if (act === "read-hud" || act === "bind-hud") {
    await readHud(act === "bind-hud");
    return;
  }
  if (act === "hud-glyphs" && state.config.hud_glyphs_available) {
    openHudGlyphs(getCase());
    return;
  }
  if (act === "export-hud") {
    const current = getCase();
    if (current && el.dataset.exportHud === current.id) {
      try { downloadFile(FrameExport.hudFile(current)); }
      catch (error) { toast(error.message); }
    }
    return;
  }
  if (act === "export-candidates") {
    const current = getCase();
    if (current && el.dataset.candidateCase === current.id) {
      try { downloadFile(FrameExport.candidateFile(current)); }
      catch (error) { toast(error.message); }
    }
    return;
  }
  if (act === "detect-people" || act === "refresh-people") {
    await detectPeople(act === "refresh-people");
    return;
  }
  if (act === "review-people") {
    annotateModal(true);
    return;
  }
  if (act === "game-memory") {
    if (!state.catalogReady && (state.activeId || initialQuery.has("case"))) await ensureCatalog();
    return openGameMemory(getCase());
  }
  if (act === "import-dataset") return importDatasetModal();
  if (act === "import") {
    importModal();
    return;
  }
  if (act === "import-screenshot") {
    await beginTask("task-upload");
    return;
  }
  if (act === "generate-scene" || act === "generate-with-reference") {
    await beginTask("task-generate", getCase(), act === "generate-with-reference");
    return;
  }
  if (act === "clear-filters") {
    state.search = "";
    state.group = "all";
    render();
    $("#case-search")?.focus();
    return;
  }
  if (act === "retry-history") {
    state.historyError = "";
    render();
    return;
  }
  if (act === "retry-catalog") {
    state.catalogError = "";
    state.catalogReady = false;
    await boot();
    return;
  }
  if (act === "retry-image") {
    bindViewer();
    return;
  }
  if (act === "run") {
    runModal();
    return;
  }
  if (act === "ocr-boxes") {
    state.ocr = !state.ocr;
    if (!state.ocr && frameLabelFocus?.layer === "ocr") frameLabelFocus = null;
    rememberViewerChoice();
    el.setAttribute("aria-pressed", String(state.ocr));
    renderOverlay();
    if (state.ocr && !getCase()?.textBoxes?.length) toast("此图暂无文字框");
    return;
  }
  if (act === "boxes") {
    state.boxes = !state.boxes;
    if (!state.boxes && frameLabelFocus?.layer === "player") frameLabelFocus = null;
    rememberViewerChoice();
    el.setAttribute("aria-pressed", String(state.boxes));
    const visible = renderOverlay();
    if (state.boxes && !visible)
      toast(FrameI18n.t((!state.predRun && getCase()?.targetNotice) || "此样本暂无可显示的目标框"));
    return;
  }
  if (act === "fullscreen") {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await $("#viewer").requestFullscreen();
    } catch {
      toast("当前浏览器不支持全屏查看");
    }
    return;
  }
  if (act === "retry") boot();
});
document.addEventListener("fullscreenchange", () => {
  const b = $("[data-act=fullscreen]");
  if (b) {
    const l = document.fullscreenElement ? "退出全屏" : "全屏查看";
    b.innerHTML = icon(document.fullscreenElement ? "shrink" : "expand");
    b.title = l;
    b.setAttribute("aria-label", l);
  }
});
window.addEventListener("hashchange", render);
window.addEventListener("popstate", () => {
  if (dialog.open) {
    if (busy || !mayDiscardDraft()) {
      history.pushState(null, "", dialog.dataset.origin);
      return;
    }
    dialog.close();
  }
  state.predRun = null;
  loadWorkspaceSelection(true);
  render();
});
document.addEventListener("click", e => {
  const menu = $(".research-nav[open]");
  if (menu && !menu.contains(e.target)) menu.open = false;
});
document.addEventListener("keydown", e => {
  const menu = $(".research-nav[open]");
  if (menu && e.key === "Escape") {
    menu.open = false;
    $("summary", menu).focus();
  }
});
async function boot() {
  const body = $("#page-body");
  const showSettings = consumeSettingsLink();
  $("#new-task").disabled = true;
  body.setAttribute("aria-busy", "true");
  body.innerHTML = '<div class="loading-panel" role="status">正在读取本地数据…</div>';
  try {
    await refresh({navigationOnly: true});
    $("#new-task").disabled = false;
    const layoutId = new URLSearchParams(location.search).get("layout");
    if (!showSettings && layoutId && state.route === "workspace" && await ensureCatalog()
        && new URLSearchParams(location.search).get("layout") === layoutId) openLayoutEditor(getCase(), layoutId);
  } catch (e) {
    $("#page-body").setAttribute("aria-busy", "false");
    $("#page-body").innerHTML =
      `<div class="empty">${h(e.message)}<br>${btn("重新连接", "retry", "secondary", "work")}</div>`;
  }
  if (showSettings && !dialog.open) openApiSettings(showSettings);
  else if (state.config?.windows_setup_available && !state.config.gemini_available && !dialog.open)
    await maybeOpenWindowsSetup();
}
boot();
