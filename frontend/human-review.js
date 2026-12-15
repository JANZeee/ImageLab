"use strict";

FrameI18n.add({
  "人工审核": "Human review", "待人工审核": "Pending review", "已批准收录": "Approved for inclusion", "需重新审核": "Review out of date",
  "不收录": "Excluded", "收录决定": "Dataset decision", "逐条审核标签": "Review labels",
  "屏幕内容": "On-screen reading", "屏幕区域": "Screen region", "保存审核": "Save review",
  "审核已保存。": "Review saved.", "原始标注": "Original annotation", "保留原标注": "Keep original",
  "修改标签": "Edit label", "删除标签": "Remove label", "审核备注": "Review note", "当前无标签。": "No labels on this frame.",
  "在新标签页查看原图": "Open full-resolution image", "选择收录状态，核对成图标签": "Choose inclusion and review image labels",
  "实际成图": "Final image", "选中行对应区域": "Region for selected label", "正在读取审核记录…": "Loading review…",
  "读取最新记录": "Load latest review", "读取失败，重试": "Retry loading", "标签处理方式": "Label action",
  "可见性": "Visibility", "可读": "Observed", "无法辨认": "Unreadable", "未显示": "Not visible",
  "左上": "Top left", "上方中央": "Top center", "右上": "Top right", "左侧中央": "Middle left",
  "画面中央": "Center", "右侧中央": "Middle right", "左下": "Bottom left", "下方中央": "Bottom center", "右下": "Bottom right",
  "选择区域": "Select region", "证据类型": "Evidence", "文字": "Text", "图标": "Icon", "无证据": "No evidence",
  "所属对象": "Parent object", "无关联": "None", "关联玩家": "Player", "标签属性（JSON）": "Attributes (JSON)",
  "边界框坐标必须是成图范围内的整数，并包含有效面积。": "Enter integer coordinates within the frame and a box of positive area.",
  "请输入有效的对象类别。": "Enter a valid object class.", "属性必须是 JSON 对象。": "Attributes must be a JSON object.",
  "请选择此标签的屏幕区域。": "Select the screen region for this label.",
  "请输入清晰可读的内容，或将可见性设为无法辨认。": "Enter a legible reading, or mark this label unreadable.",
  "已选标签": "Selected label", "这些原始标注已发生变更，请根据当前成图重新审核。": "The source annotations have changed. Review the current frame again.",
  "成图、源标签或审核版本已更新，请重新加载后保存。": "The image, source labels or review have changed. Load the latest review before saving.",
  "正在保存审核…": "Saving review…", "只在审核中移除": "Removed from this review",
  "图标名称": "Icon name", "有未保存的审核修改。": "There are unsaved review changes.",
  "HUD 类别": "HUD field",
  "请等待成图加载完成。": "Wait for the final image to finish loading.",
  "无法载入这张成图。": "Could not load the final image.", "操作": "Action", "可见": "Visible",
});

const humanReviewStatuses = {pending:"待人工审核", approved:"已批准收录", rejected:"不收录"};
const humanReviewActions = {keep:"保留原标注", edit:"修改标签", delete:"删除标签"};
const humanReviewVisibility = {observed:"可读", unreadable:"无法辨认", not_visible:"未显示"};
const humanReviewText = new Set(["active_weapon", "map_location", "team_name_left", "team_name_right", "squad_member",
  "speed_unit", "rival_distance", "pursuit_status", "pursuit_objective"]);
const humanReviewIcons = new Set(["minimap", "compass", "crosshair", "health_bar", "squad_roster", "heat_indicator", "nitro_gauge"]);

function humanReviewOptions(items, selected) {
  return Object.entries(items).map(([val, name]) => `<option value="${h(val)}"${val === selected ? " selected" : ""}>${h(name)}</option>`).join("");
}

function humanReviewButton(c) {
  const status = c.human_review?.status;
  const summary = c.human_review?.stale ? "需重新审核" : humanReviewStatuses[status] || "选择收录状态，核对成图标签";
  return `<button type="button" class="studio-action review-entry" data-act="human-review"><span class="tool-icon">${icon("check")}</span>
    <span class="tool-copy"><strong>人工审核</strong><small>${h(summary)}</small></span>${icon("right")}</button>`;
}

function humanReviewCardStatus(c) {
  const record = c.human_review;
  if (!record || !humanReviewStatuses[record.status]) return "";
  const status = record.stale ? "stale" : record.status;
  const label = record.stale ? "需重新审核" : humanReviewStatuses[status];
  return `<small class="review-card-status" data-review-state="${h(status)}">${h(label)}</small>`;
}

function reviewReadingNumber(key, raw, type, unit) {
  let value = raw.normalize("NFKC").trim().replaceAll("−", "-");
  if (type === "timer" || (!type && (key === "round_timer" || key === "race_timer"))) {
    const match = /^(\d{1,3}):([0-5]\d)(?::([0-5]\d))?(?:\.(\d{1,3}))?$/.exec(value);
    if (match) {
      const seconds = match.slice(1, 4).filter(v => v !== undefined).reduce((s, part) => s * 60 + Number(part), 0);
      return match[4] ? Number(seconds + "." + match[4]) : seconds;
    }
    value = value.replace(/\s*(sec|s|秒)$/i, "");
    if (type === "timer") return /^\d+(?:\.\d+)?$/.test(value) ? Number(value) : null;
    if (!/^\d{1,3}$/.test(value)) return null;
  }
  if (type === "ratio") {
    const pair = /^(\d+)\s*\/\s*(\d+)$/.exec(value);
    if (!pair || +pair[2] === 0 || (["lap", "race_position"].includes(key) && +pair[1] > +pair[2])) return null;
    return Number(pair[1]);
  }
  if (type === "number") {
    const suffix = unit?.normalize("NFKC").trim();
    if (suffix && /\D/.test(suffix) && value.toLowerCase().endsWith(suffix.toLowerCase()))
      value = value.slice(0, -suffix.length).trim();
    value = value.replace(/^\p{Sc}\s*|\s*[\p{Sc}%]$/gu, "");
    return /^[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$/.test(value) ? Number(value.replaceAll(",", "")) : null;
  }
  if (["lap", "race_position"].includes(key) && value.includes("/")) {
    const pair = /^(\d{1,3})\s*\/\s*(\d{1,3})$/.exec(value);
    return pair && +pair[1] > 0 && +pair[1] <= +pair[2] ? +pair[1] : null;
  }
  if (key === "drift_bonus") value = value.replace(/^\+/, "");
  if (key === "money") value = value.replace(/^[$€£¥₽]\s*|\s*[$€£¥₽]$/g, "");
  if (key === "round_number") value = value.replace(/^(?:round\s*|第\s*)(\d+)(?:\s*回合)?$/i, "$1");
  if (key === "alive_total" || key === "local_kills") {
    const words = key === "alive_total" ? "alive|存活|剩余人数" : "kills?|击杀";
    value = value.replace(new RegExp(`^(?:${words})\\s*[:：]?\\s*|\\s*(?:${words})$`, "ig"), "");
  }
  return /^(?:\d{1,9}|\d{1,3}(?:,\d{3}){1,2})$/.test(value) ? Number(value.replaceAll(",", "")) : null;
}

function humanReviewHudValue(source, status, region, evidence, reading) {
  const value = {...source, status, raw_text:"", value:null, region:null, evidence_type:null};
  if (status === "not_visible") return value;
  const text = reading.trim();
  value.region = region || null;
  value.evidence_type = evidence || null;
  value.raw_text = evidence === "text" ? text : "";
  if (status === "unreadable") return value;
  if (!region) throw new Error("请选择此标签的屏幕区域。");
  const type = source.field_type;
  if (type === "component" || (!type && humanReviewIcons.has(source.key))) {
    value.evidence_type = "icon";
    value.raw_text = "";
    value.value = true;
  } else if (!type && evidence === "icon" && source.key === "active_weapon") {
    value.value = text || null;
  } else if (evidence === "text") {
    const isText = type === "text" || type === "native_text" || (!type && humanReviewText.has(source.key));
    value.value = isText ? text || null : reviewReadingNumber(source.key, text, type, source.unit);
  }
  if (value.value === null) throw new Error("请输入清晰可读的内容，或将可见性设为无法辨认。");
  return value;
}

function humanReviewLabelName(row, value = row.source) {
  return row.kind === "object" ? value.category : hudName(value, hudKeyLabel(value.key));
}

function humanReviewLabelSummary(row, value) {
  if (row.kind === "object") return `${value.category}   [${value.bbox_xyxy?.join(", ") || "—"}]`;
  if (value.status !== "observed") return FrameI18n.t(humanReviewVisibility[value.status] || "无法辨认");
  if (value.value === true) return FrameI18n.t("可见");
  return String(value.raw_text || (value.value ?? "—"));
}

function humanReviewRow(row, index) {
  const name = humanReviewLabelName(row);
  const key = row.kind === "hud" ? row.source.key : row.source.id;
  return `<div class="review-row" data-review-row="${index}" data-review-key="${h(key)}" data-action="${h(row.action)}">
    <div class="review-row-head"><button type="button" class="review-locate" data-locate aria-label="${h(name)}">
      <strong${row.kind === "object" ? " data-i18n-skip" : ""}>${row.kind === "hud" ? hudNameMarkup(row.source, hudKeyLabel(key)) : h(name)}</strong>
      ${row.kind === "hud" && row.value.owner ? `<small data-i18n-skip>${h(row.value.owner)}</small>` : ""}
      <small data-reading-summary${row.kind === "hud" && row.value.status !== "observed" ? "" : " data-i18n-skip"}>${h(humanReviewLabelSummary(row, row.value))}</small></button>
      <select class="input" data-role="action" aria-label="标签处理方式">${humanReviewOptions(humanReviewActions, row.action)}</select></div>
    <div data-row-edit></div></div>`;
}

function humanReviewFields(row, objects) {
  const v = row.value;
  const label = (text, el) => `<label><span>${text}</span>${el}</label>`;
  const input = (field, value, opts = "") => `<input class="input" data-field="${field}" value="${h(value)}" ${opts}>`;
  const select = (field, values, selected) => `<select class="input" data-field="${field}">${humanReviewOptions(values, selected)}</select>`;
  let fields;
  if (row.kind === "object") {
    const owners = objects.filter(obj => obj.source.id !== row.source.id);
    fields = label("对象类别", input("category", v.category, 'maxlength="160"')) +
      `<div class="review-coords">${["左 X", "上 Y", "右 X", "下 Y"].map((title, i) =>
        label(title, input("box" + i, v.bbox_xyxy?.[i] ?? "", 'type="number" step="1"'))).join("")}</div>` +
      (owners.length || v.owner_id ? label("所属对象", `<select class="input" data-field="owner"><option value="">无关联</option>${owners.map(obj =>
        `<option value="${h(obj.source.id)}"${obj.source.id === v.owner_id ? " selected" : ""} data-i18n-skip>${h(obj.source.id)}</option>`).join("")}</select>`) : "") +
      (v.attributes !== undefined ? label("标签属性（JSON）", `<textarea class="input" data-field="attributes" rows="2" data-i18n-skip>${h(JSON.stringify(v.attributes))}</textarea>`) : "");
  } else {
    const reading = v.raw_text || (typeof v.value === "boolean" ? "" : v.value ?? "");
    const ownerFields = ["player_score", "player_kills", "player_deaths", "player_assists"];
    const marker = ["rival_distance", "drift_bonus"].includes(v.key);
    const choices = Object.fromEntries([...hudLabels].filter(([key]) =>
      v.owner ? (v.key === "squad_member" || marker ? key === v.key : ownerFields.includes(key)) : (!ownerFields.includes(key) && key !== "squad_member")));
    const keyEditor = v.field_type || !Object.hasOwn(choices, v.key)
      ? input("key", v.key, 'maxlength="48" spellcheck="false" required') : select("key", choices, v.key);
    fields = label("HUD 类别", keyEditor) +
      `<div class="review-grid">${label("可见性", select("visibility", humanReviewVisibility, v.status))}${label("屏幕区域", select("region", hudRegions, v.region || row.source.region || ""))}</div>` +
      label("证据类型", select("evidence", {"":"无证据", text:"文字", icon:"图标"}, v.evidence_type || "")) +
      label(!v.field_type && v.evidence_type === "icon" && v.key === "active_weapon" ? "图标名称" : "屏幕内容", input("reading", reading, 'maxlength="160"')) +
      (v.field_type && v.field_type !== "native_text" ? label("所属实例", input("owner", v.owner || "", 'maxlength="160"')) :
        v.owner ? `<small><span>${marker ? "标记实例" : "关联玩家"}</span> · <span data-i18n-skip>${h(v.owner)}</span></small>` : "");
  }
  return `<div class="review-fields">${fields}<details><summary>原始标注</summary><pre data-i18n-skip>${h(JSON.stringify(row.source, null, 2))}</pre></details></div>`;
}

function synchronizeHudControls(el, row) {
  if (row.kind !== "hud") return;
  const field = key => el.querySelector(`[data-field="${key}"]`);
  const status = field("visibility").value, hidden = status === "not_visible";
  const key = field("key").value, type = row.source.field_type;
  const icon = type === "component" || (!type && humanReviewIcons.has(key)), weapon = !type && key === "active_weapon";
  const evidence = field("evidence");
  if (status === "observed" && icon) evidence.value = "icon";
  else if (status === "observed" && (!weapon || !evidence.value)) evidence.value = "text";
  for (const option of evidence.options) {
    option.disabled = status === "observed" && (!option.value || (option.value === "text" && icon) || (option.value === "icon" && !icon && !weapon));
  }
  field("region").disabled = hidden || Boolean(type && row.source.region_id && row.source.region);
  evidence.disabled = hidden || (status === "observed" && !weapon);
  const reading = field("reading");
  reading.disabled = hidden || (status === "observed" && icon) || (status === "unreadable" && evidence.value !== "text");
  reading.closest("label").querySelector("span").textContent = weapon && evidence.value === "icon" ? "图标名称" : "屏幕内容";
}

function humanReviewEditedValue(el, row, review) {
  const field = key => el.querySelector(`[data-field="${key}"]`);
  if (row.kind === "hud") {
    const source = {...row.source, key:field("key").value.trim()};
    if (field("owner")) {
      const owner = field("owner").value.trim();
      if (owner) source.owner = owner;
      else delete source.owner;
    }
    return humanReviewHudValue(source, field("visibility").value, field("region").value, field("evidence").value, field("reading").value);
  }
  const category = field("category").value.trim();
  if (!category) throw new Error("请输入有效的对象类别。");
  const box = [0,1,2,3].map(i => field("box" + i).valueAsNumber);
  if (!box.every(Number.isSafeInteger) || box[0] < 0 || box[1] < 0 || box[2] > review.width || box[3] > review.height ||
      box[0] >= box[2] || box[1] >= box[3]) throw new Error("边界框坐标必须是成图范围内的整数，并包含有效面积。");
  const v = {...row.source, category, bbox_xyxy:box};
  if (field("owner")) {
    if (field("owner").value) v.owner_id = field("owner").value;
    else if ("owner_id" in v) v.owner_id = null;
  }
  if (field("attributes")) {
    let attrs;
    try { attrs = JSON.parse(field("attributes").value); } catch { attrs = null; }
    if (!attrs || typeof attrs !== "object" || Array.isArray(attrs)) throw new Error("属性必须是 JSON 对象。");
    v.attributes = attrs;
  }
  return v;
}

function markHumanReviewRegion(root, el, row, review) {
  const action = el.querySelector("[data-role=action]").value;
  const overlay = root.querySelector(".review-overlay rect");
  const locationText = root.querySelector("[data-highlighted-label]");
  if (action === "delete") {
    if (el.classList.contains("selected")) {
      el.classList.remove("selected");
      overlay.setAttribute("visibility", "hidden");
      locationText.textContent = "";
    }
    return;
  }
  root.querySelector("[data-review-row].selected")?.classList.remove("selected");
  el.classList.add("selected");
  let box = row.source.bbox_xyxy;
  const editing = action === "edit";
  let label = row.kind === "hud" ? hudName(row.source, hudKeyLabel(editing ? el.querySelector("[data-field=key]").value : row.source.key)) :
    editing ? el.querySelector("[data-field=category]").value : row.source.category;
  if (row.kind === "object" && editing) box = [0,1,2,3].map(i => el.querySelector(`[data-field=box${i}]`).valueAsNumber);
  if (row.kind === "hud") {
    const v = editing ? row.value : row.source;
    const status = editing ? el.querySelector("[data-field=visibility]").value : v.status;
    const region = editing ? el.querySelector("[data-field=region]").value : v.region;
    const i = Object.keys(hudRegions).indexOf(region) - 1;
    if (i >= 0 && status !== "not_visible") {
      label = FrameI18n.t(label) + " · " + FrameI18n.t(hudRegions[region]);
      const left = (i % 3) * review.width / 3;
      const top = Math.floor(i / 3) * review.height / 3;
      if (!box || region !== row.source.region) box = [left, top, left + review.width / 3, top + review.height / 3];
    } else box = null;
  }
  if (!Array.isArray(box) || !box.every(Number.isFinite) || box[0] >= box[2] || box[1] >= box[3]) {
    overlay.setAttribute("visibility", "hidden");
    locationText.textContent = "";
    return;
  }
  locationText.textContent = label;
  for (const [key, value] of Object.entries({x:box[0], y:box[1], width:box[2]-box[0], height:box[3]-box[1]})) overlay.setAttribute(key, value);
  overlay.setAttribute("visibility", "visible");
}

async function humanReviewModal(c) {
  if (!c) return;
  const pack = packId;
  modal("人工审核", '<div id="human-review"><p data-loading role="status">正在读取审核记录…</p></div>');
  const root = $("#human-review", dialog);
  const current = () => dialog.open && root.isConnected && pack === packId && getCase()?.id === c.id;
  let review;
  try {
    ({review} = await api("/api/human-review/" + encodeURIComponent(c.id)));
    if (!current()) return;
    if (review.case_id !== c.id || review.after_sha256 !== c.after_sha256 || review.width !== c.width || review.height !== c.height) {
      throw new Error("成图、源标签或审核版本已更新，请重新加载后保存。");
    }
  } catch (err) {
    if (!current()) return;
    root.innerHTML = `<p class="form-error" role="alert">${h(err.message)}</p><button type="button" class="btn secondary" data-retry>读取失败，重试</button>`;
    root.querySelector("[data-retry]").onclick = () => humanReviewModal(getCase());
    return;
  }
  const imageUrl = h(mediaUrl(c.after_url));
  const objects = review.labels.filter(r => r.kind === "object");
  root.innerHTML = `<div class="review-workspace">
    <section class="review-preview"><div class="review-caption"><h3>实际成图</h3><span class="mono">${review.width} × ${review.height}</span></div>
      <div class="review-studio"><div class="review-image"><img src="${imageUrl}" alt="实际成图" width="${review.width}" height="${review.height}">
        <svg class="review-overlay" viewBox="0 0 ${review.width} ${review.height}" aria-label="选中行对应区域"><rect visibility="hidden"/></svg>
      </div></div><div class="review-caption"><strong data-i18n-skip>${h(c.title || c.id)}</strong><a href="${imageUrl}" target="_blank" rel="noopener">在新标签页查看原图</a></div>
      <p class="review-highlighted" data-highlighted-label></p>
    </section>
    <section class="review-controls"><div class="review-decision"><label><span>收录决定</span><select class="input" name="review-status">${humanReviewOptions(humanReviewStatuses, review.status)}</select></label>
      <label><span>审核备注</span><input class="input" name="review-note" maxlength="500" value="${h(review.note)}"></label></div>
      ${review.stale ? '<p class="form-help" role="status">这些原始标注已发生变更，请根据当前成图重新审核。</p>' : ""}
      <h3 class="review-list-title"><span>逐条审核标签</span><span class="count">${review.labels.length}</span></h3>
      <div class="review-list">${review.labels.map(humanReviewRow).join("") || '<p class="form-help">当前无标签。</p>'}</div>
    </section></div><div class="review-toolbar"><span data-review-feedback role="status"></span>
      <button type="button" class="btn secondary" data-review-reload hidden>读取最新记录</button>
      <button type="button" class="btn lime" data-review-save disabled>${icon("check")}保存审核</button></div>`;
  const save = root.querySelector("[data-review-save]"), reload = root.querySelector("[data-review-reload]");
  const feedback = root.querySelector("[data-review-feedback]"), img = root.querySelector(".review-image img");
  const statusSelect = root.querySelector("[name=review-status]");
  const rows = [...root.querySelectorAll("[data-review-row]")];
  let conflict = false, brokenImage = false;
  function enableSave() {
    save.disabled = busy || conflict || brokenImage || !img.complete || !img.naturalWidth;
  }
  function imageReady() {
    brokenImage = img.naturalWidth !== review.width || img.naturalHeight !== review.height;
    if (brokenImage) feedback.textContent = "无法载入这张成图。";
    enableSave();
  }
  img.addEventListener("load", imageReady);
  img.addEventListener("error", imageReady);
  if (img.complete) imageReady();
  const renderEditor = (el, row) => {
    const action = el.querySelector("[data-role=action]").value;
    el.dataset.action = action;
    const edit = el.querySelector("[data-row-edit]");
    edit.innerHTML = action === "edit" ? humanReviewFields(row, objects) : "";
    if (action === "edit") synchronizeHudControls(el, row);
    const value = action === "edit" ? row.value : row.source;
    el.querySelector(".review-locate strong").innerHTML = row.kind === "hud" ? hudNameMarkup(value, hudKeyLabel(value.key)) : h(value.category);
    el.querySelector("[data-reading-summary]").textContent = action === "delete" ? "只在审核中移除" :
      humanReviewLabelSummary(row, action === "keep" ? row.source : row.value);
    if (action === "delete") el.querySelector("[data-reading-summary]").removeAttribute("data-i18n-skip");
  };
  rows.forEach((el, i) => renderEditor(el, review.labels[i]));
  function dirty() {
    draftChanged = true;
    if (!brokenImage && !conflict) feedback.textContent = "有未保存的审核修改。";
  }
  function previewEditedRow(el, row) {
    try {
      const edited = humanReviewEditedValue(el, row, review);
      el.querySelector(".review-locate strong").innerHTML = row.kind === "hud" ? hudNameMarkup(edited, hudKeyLabel(edited.key)) : h(edited.category);
      el.querySelector("[data-reading-summary]").textContent = humanReviewLabelSummary(row, edited);
    } catch { /* Keep the previous preview while a number or box is incomplete. */ }
  }
  root.addEventListener("input", event => {
    dirty();
    const el = event.target.closest("[data-review-row]");
    if (!el || !event.target.matches("input[data-field],textarea[data-field]")) return;
    const row = review.labels[Number(el.dataset.reviewRow)];
    previewEditedRow(el, row);
    markHumanReviewRegion(root, el, row, review);
  });
  root.addEventListener("change", event => {
    const el = event.target.closest("[data-review-row]");
    dirty();
    if (!el) return;
    const row = review.labels[Number(el.dataset.reviewRow)];
    if (event.target.matches("[data-role=action]")) renderEditor(el, row);
    if (row.kind === "hud" && event.target.matches("[data-field=visibility],[data-field=evidence],[data-field=key]")) synchronizeHudControls(el, row);
    if (event.target.matches("[data-field]")) previewEditedRow(el, row);
    markHumanReviewRegion(root, el, row, review);
  });
  root.addEventListener("click", event => {
    const el = event.target.closest("[data-review-row]");
    if (el) markHumanReviewRegion(root, el, review.labels[Number(el.dataset.reviewRow)], review);
  });
  root.addEventListener("focusin", event => {
    const el = event.target.closest("[data-review-row]");
    if (el) markHumanReviewRegion(root, el, review.labels[Number(el.dataset.reviewRow)], review);
  });
  reload.onclick = async () => {
    if (!mayDiscardDraft()) return;
    reload.disabled = true;
    try {
      const catalog = await api("/api/cases", {cache:"no-store"});
      if (!current()) return;
      const latest = catalog.cases.find(item => item.id === c.id);
      if (!latest) throw new Error("成图、源标签或审核版本已更新，请重新加载后保存。");
      state.cases = catalog.cases;
      await humanReviewModal(latest);
    } catch (err) {
      if (current()) feedback.textContent = err.message;
    } finally {
      reload.disabled = false;
    }
  };
  save.onclick = async () => {
    if (busy || conflict || save.disabled) return;
    let payload;
    try {
      const labels = rows.map((el, i) => {
        const row = review.labels[i], action = el.querySelector("[data-role=action]").value;
        if (action !== "edit") return {id:row.id, action};
        try { return {id:row.id, action, value:humanReviewEditedValue(el, row, review)}; }
        catch (err) {
          el.querySelector("[data-field]")?.focus();
          throw new Error(`${FrameI18n.t(humanReviewLabelName(row))} · ${FrameI18n.t(err.message)}`);
        }
      });
      payload = {case_id:c.id, after_sha256:review.after_sha256, source_digest:review.source_digest, base_revision:review.revision,
        status:statusSelect.value, note:root.querySelector("[name=review-note]").value.trim(), labels};
    } catch (err) {
      feedback.textContent = err.message;
      return;
    }
    busy = true;
    enableSave();
    const controls = root.querySelector(".review-controls");
    controls.inert = true;
    feedback.textContent = "正在保存审核…";
    try {
      const result = await post("/api/human-review", payload);
      if (!current()) return;
      const saved = result.review;
      if (saved.case_id !== c.id || saved.after_sha256 !== review.after_sha256 || saved.revision <= review.revision) {
        throw new Error("成图、源标签或审核版本已更新，请重新加载后保存。");
      }
      const active = getCase();
      active.human_review = {status:saved.status, stale:saved.stale, revision:saved.revision, updated_at:saved.updated_at};
      if (typeof BatchStudio !== "undefined") BatchStudio.reviewChanged(c.id);
      draftChanged = false;
      dialog.close();
      render();
      toast("审核已保存。");
    } catch (err) {
      if (!current()) return;
      feedback.textContent = err.message;
      if (err.status === 409) {
        conflict = true;
        reload.hidden = false;
      }
    } finally {
      controls.inert = false;
      busy = false;
      enableSave();
    }
  };
}
