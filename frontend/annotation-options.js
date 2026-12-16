"use strict";

FrameI18n.add({
  "标注方式": "Annotation mode",
  "自动发现": "Auto-discover",
  "自定义标注": "Custom prompt",
  "沿用预设": "Use preset",
  "标注提示词": "Annotation Prompt",
  "例如，标注行人、车辆、自动售货机，并读取招牌文字。": "For example, mark pedestrians, vehicles and vending machines, and read shop signs.",
  "请填写 1–2000 个字符的标注提示词。": "Enter an annotation prompt of 1–2000 characters.",
  "用视觉模型发现目标和场景文字，可能产生 API 费用。普通 OCR 设置保持不变。":
    "A vision model finds objects and scene text. API charges may apply. Regular OCR settings stay unchanged.",
  "后续编辑沿用此规则。": "Edits inherit these rules.",
  "使用设置中的目标类别和 OCR 引擎。": "Use the target classes and OCR engine from Settings.",
  "新任务的默认标注": "Defaults for new tasks",
  "自动发现和自定义标注单独确定目标类别。普通 OCR 使用下方引擎，现有任务保留原设置。":
    "Auto-discovery and custom prompts choose their own target classes. Regular OCR uses the engine below. Existing tasks keep their settings.",
  "目标类别": "Target classes",
  "所有人物（含 NPC）": "All people, including NPCs",
  "仅行人": "Pedestrians only",
  "仅车辆": "Vehicles only",
  "人物和车辆": "People and vehicles",
  "不检测目标": "No object detection",
  "文字与文字框": "Text and text boxes",
  "HUD 数字复核": "HUD number checks",
  "自适应": "Adaptive",
  "限制复查": "Limited",
  "完整复查": "Full",
  "当前复核方式不可用": "Current review mode unavailable",
  "按证据强弱选择审查模型，优先复用已核验结果。":
    "Reuse verified results when possible and choose the review model based on the evidence.",
  "每张图的 HUD 数字归属最多独立复查 2 批，每批最多 8 项。其他模型调用不受此限制。":
    "Limit independent checks of HUD number ownership to two batches of up to eight fields per image. This limit applies only to those checks.",
  "所有待核验数字都交给独立复查模型，可能增加 API 费用。":
    "Send all outstanding numbers to the independent recheck model. This may increase API charges.",
  "本地 PP-OCR（英文）": "Local PP-OCR (English)",
  "本地 Windows OCR": "Local Windows OCR",
  "云端视觉模型（VLM）": "Cloud vision model (VLM)",
  "当前类别不可用": "Current class unavailable",
  "PP-OCR 不可用": "PP-OCR unavailable",
  "Windows OCR 不可用": "Windows OCR unavailable",
  "VLM 不可用": "VLM unavailable",
  "当前引擎不可用": "Current engine unavailable",
  "请改选可用的 OCR 引擎。": "Choose an available OCR engine.",
  "本地 OCR 仅负责读取文字和定位文字框。HUD 字段归属与目标复核仍可能调用云端模型。":
    "Local OCR reads and locates text. HUD field assignment and object checks may still use cloud models.",
  "检测车辆会额外调用模型，可能产生费用。": "Vehicle detection makes additional model calls that may incur charges.",
  "正在读取标注设置…": "Loading annotation settings…",
  "正在保存标注设置…": "Saving annotation settings…",
  "保存标注设置": "Save annotation settings",
  "已保存，新建任务时生效。": "Saved for new tasks.",
  "标注设置损坏，请检查本机配置。": "Could not read the local annotation settings. Check the configuration file.",
  "请选择可用的目标类别和 OCR 引擎。": "Choose a supported target class and OCR engine.",
  "标注设置正在更新，请稍后重试。": "Annotation settings are being updated. Try again shortly.",
  "当前系统不支持 Windows OCR。": "Windows OCR is unavailable on this system.",
  "未配置本地 PP-OCR 模型。": "Local PP-OCR models are not configured.",
  "任务的标注规则已变化，请刷新。": "Task annotation settings changed. Refresh to continue.",
  "标注设置已在其他窗口更改，请重新读取。": "Annotation settings changed in another window. Reload to continue.",
});

const annotationTargets = {
  people:"所有人物（含 NPC）", players:"仅玩家", pedestrians:"仅行人",
  vehicles:"仅车辆", people_vehicles:"人物和车辆", none:"不检测目标",
};
const annotationEngines = {
  ppocr:"本地 PP-OCR（英文）", windows:"本地 Windows OCR", vlm:"云端视觉模型（VLM）",
};

const annotationModes = {auto:"自动发现", custom:"自定义标注", preset:"沿用预设"};
const hudReviewModes = {adaptive:"自适应", limited:"限制复查", full:"完整复查"};
const hudReviewNotes = {
  adaptive:"按证据强弱选择审查模型，优先复用已核验结果。",
  limited:"每张图的 HUD 数字归属最多独立复查 2 批，每批最多 8 项。其他模型调用不受此限制。",
  full:"所有待核验数字都交给独立复查模型，可能增加 API 费用。",
};

// Older task policies omitted this field and always used the recheck model.
function hudReviewUpdate(area, config) {
  const mode = $("[data-hud-review]", area).value || config.hud_review || "full";
  return config.hud_review || mode !== "full" ? {hud_review:mode} : {};
}

function showHudReviewNote(area, mode) {
  $("[data-hud-review-help]", area).textContent = hudReviewNotes[mode] || "";
}

function annotationRequestFields(request = {mode:"auto"}) {
  const custom = request.mode === "custom";
  return `<div class="annotation-request">
    <label><span>标注方式</span><select name="annotation_mode">
      ${Object.entries(annotationModes).map(([key,name]) =>
        `<option value="${key}"${request.mode === key ? " selected" : ""}>${name}</option>`).join("")}
    </select></label>
    <label data-prompt-field${custom ? "" : " hidden"}><span>标注提示词</span>
      <textarea name="annotation_prompt" class="input" rows="3" maxlength="2000" required${custom ? "" : " disabled"}
        placeholder="例如，标注行人、车辆、自动售货机，并读取招牌文字。">${h(request.prompt || "")}</textarea></label>
    <p class="fine"><span data-discovery-note${request.mode === "preset" ? " hidden" : ""}>用视觉模型发现目标和场景文字，可能产生 API 费用。普通 OCR 设置保持不变。</span>
      <span data-preset-note${request.mode === "preset" ? "" : " hidden"}>使用设置中的目标类别和 OCR 引擎。</span>
      <span>后续编辑沿用此规则。</span></p>
  </div>`;
}

function bindAnnotationRequest(area) {
  const mode = $("[name=annotation_mode]", area);
  if (!mode) return;
  const prompt = $("[name=annotation_prompt]", area);
  const targets = $("[data-targets]", area);
  mode.onchange = () => {
    const preset = mode.value === "preset";
    $("[data-prompt-field]", area).hidden = prompt.disabled = mode.value !== "custom";
    $("[data-discovery-note]", area).hidden = preset;
    $("[data-preset-note]", area).hidden = !preset || !!targets;
    if (targets) targets.closest("label").hidden = !preset;
  };
  mode.onchange();
}

function readAnnotationRequest(area) {
  const mode = $("[name=annotation_mode]", area)?.value;
  if (!mode) return undefined;
  const prompt = mode === "custom" ? $("[name=annotation_prompt]", area).value.trim() : "";
  if (mode === "custom" && (!prompt || [...prompt].length > 2000)) {
    throw new Error(FrameI18n.t("请填写 1–2000 个字符的标注提示词。"));
  }
  return {mode, prompt};
}

function annotationOptions(config) {
  const available = config.available_ocr || [];
  function choices(names, current, unavailable, enabled = Object.keys(names)) {
    const active = Object.keys(names).filter(key => enabled.includes(key));
    const missing = active.includes(current) ? "" :
      `<option value="${h(current || "")}" selected disabled>${unavailable}</option>`;
    return missing + active.map(key =>
      `<option value="${key}"${key === current ? " selected" : ""}>${names[key]}</option>`).join("");
  }
  const missing = new Map([["ppocr","PP-OCR 不可用"],["windows","Windows OCR 不可用"],["vlm","VLM 不可用"]]);
  return `<div class="annotation-options">
    <label><span>目标类别</span><select data-targets>${choices(annotationTargets, config.targets, "当前类别不可用")}</select></label>
    <label><span>文字与文字框</span><select data-ocr-engine>${choices(annotationEngines, config.ocr_engine,
      missing.get(config.ocr_engine) || "当前引擎不可用", available)}</select></label>
    <label><span>HUD 数字复核</span><select data-hud-review>${choices(hudReviewModes,
      config.hud_review || "full", "当前复核方式不可用")}</select></label>
  </div>
  <p class="api-help" data-hud-review-help aria-live="polite"></p>`;
}

function bindAnnotationSettings(panel, setDirty) {
  let snapshot, pending = false, stale = false, dirty = false, refreshQueued = false;
  const find = selector => $(selector, panel);
  function feedback(message, type = "") {
    const node = find("#api-annotations-feedback");
    node.textContent = message;
    node.hidden = !message;
    node.dataset.type = type;
    node.setAttribute("role", type === "error" ? "alert" : "status");
  }
  function sync() {
    const targets = find("[data-targets]"), engine = find("[data-ocr-engine]");
    const review = find("[data-hud-review]");
    dirty = targets.value !== snapshot.targets || engine.value !== snapshot.ocr_engine ||
      hudReviewUpdate(panel, snapshot).hud_review !== snapshot.hud_review;
    const unavailable = !snapshot.available_ocr.includes(engine.value);
    showHudReviewNote(panel, review.value || snapshot.hud_review || "full");
    setDirty(dirty);
    targets.disabled = engine.disabled = review.disabled = pending || stale;
    find("#api-annotations-save").disabled = pending || stale || !dirty || unavailable ||
      !Object.hasOwn(annotationTargets,targets.value);
    find("[data-vehicle-cost]").hidden = !["vehicles","people_vehicles"].includes(targets.value);
    find("[data-engine-missing]").hidden = !unavailable;
    find("#api-annotations-reload").hidden = !stale;
  }
  function renderOptions(next, draft = next) {
    snapshot = next;
    stale = false;
    panel.innerHTML = `<h3>新任务的默认标注</h3><p class="api-help">自动发现和自定义标注单独确定目标类别。普通 OCR 使用下方引擎，现有任务保留原设置。</p>
      ${annotationOptions(draft)}
      <p class="api-role-note" data-engine-missing hidden>请改选可用的 OCR 引擎。</p>
      <p class="api-help">本地 OCR 仅负责读取文字和定位文字框。HUD 字段归属与目标复核仍可能调用云端模型。</p>
      <p class="api-role-note" data-vehicle-cost hidden>检测车辆会额外调用模型，可能产生费用。</p>
      <p class="api-feedback" role="status" id="api-annotations-feedback" aria-live="polite" hidden></p>
      <div class="api-footer"><button class="btn secondary" id="api-annotations-reload" type="button" hidden>重新读取设置</button>
        <button type="button" class="btn lime" id="api-annotations-save" disabled>保存标注设置</button></div>`;
  }
  async function request(save = false, refresh = false) {
    if (pending || !panel.isConnected) return;
    let body;
    if (save) {
      if (!snapshot || find("#api-annotations-save").disabled) return;
      body = {targets:find("[data-targets]").value, ocr_engine:find("[data-ocr-engine]").value,
              ...hudReviewUpdate(panel, snapshot), revision:snapshot.revision};
      feedback("正在保存标注设置…");
    } else if (!refresh) {
      panel.innerHTML = '<p class="api-loading" role="status">正在读取标注设置…</p>';
      snapshot = null;
      setDirty(false);
    }
    pending = true;
    panel.setAttribute("aria-busy", "true");
    if (save || refresh) sync();
    try {
      const next = await requestApiSettings("/annotations", body);
      if (!panel.isConnected) return;
      if (refresh && dirty) {
        // A model install changes availability, not the user's draft or its revision.
        snapshot.available_ocr = next.available_ocr;
        renderOptions(snapshot, {...snapshot, targets:find("[data-targets]").value,
          ocr_engine:find("[data-ocr-engine]").value, ...hudReviewUpdate(panel, snapshot)});
      } else renderOptions(next);
      if (save) feedback("已保存，新建任务时生效。", "success");
    } catch (error) {
      if (!panel.isConnected) return;
      if (refresh) feedback(error.message, "error");
      else if (save) {
        stale = error.status === 409 && error.message !== "标注设置正在更新，请稍后重试。";
        feedback(stale ? "标注设置已在其他窗口更改，请重新读取。" : error.message, "error");
      } else {
        panel.innerHTML = `<p class="form-error" role="alert">${h(error.message)}</p>
          <button type="button" class="btn secondary" id="api-annotations-reload">重新读取设置</button>`;
      }
    } finally {
      pending = false;
      if (panel.isConnected) {
        panel.setAttribute("aria-busy", "false");
        if (snapshot) sync();
        if (refreshQueued && snapshot && !stale) {
          refreshQueued = false;
          return request(false, true);
        }
      }
    }
  }
  panel.onchange = () => {
    if (!snapshot || pending || stale) return;
    sync();
    feedback("");
  };
  panel.onclick = event => {
    const id = event.target.closest("button")?.id;
    if (id === "api-annotations-save") return request(true);
    if (id === "api-annotations-reload") return request();
  };
  return (refresh = false) => {
    if (!refresh) return snapshot ? undefined : request();
    if (pending) refreshQueued = true;
    else if (snapshot && !stale) return request(false, true);
  };
}
