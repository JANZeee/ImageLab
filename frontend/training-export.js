"use strict";

const trainingPurposes = {
  hud_ocr: ["HUD / UI 读数", "导出通过核对的文字、数值、控件归属和像素坐标。"],
  detection: ["目标检测", "导出已核对的对象框或已确认的无目标样本。"],
  segmentation: ["分割", "检查分割图与成图是否对应，以及可用的分割复核证据。"],
  depth: ["相对深度", "检查页面是否适合估计深度，以及深度图与成图是否对应。"],
  edit_pairs: ["图像编辑对", "导出编辑前后图、编辑指令及各自的标注状态。"],
};

function trainingFieldList(fields, record) {
  if (!fields.length || !record) return "";
  const marks = fields.map((f, i) => {
    const box = f.bbox_xyxy;
    if (!Array.isArray(box) || box.length !== 4 || !box.every(Number.isFinite)) return "";
    const [x, y, r, b] = box;
    return `<rect data-field-box="${i}" x="${x}" y="${y}" width="${Math.max(0, r-x)}" height="${Math.max(0, b-y)}"><title>${h(f.control || f.owner || f.key)} · ${h(f.raw_text)}</title></rect>`;
  }).join("");
  return `<div class="training-frame"><img loading="lazy" src="${h(mediaUrl(record.after_url))}" alt="对应成图上的字段位置">
    <svg viewBox="0 0 ${h(record.width)} ${h(record.height)}" preserveAspectRatio="none" aria-hidden="true">${marks}</svg></div>
    <dl class="training-fields">${fields.map((f, i) => `<div><dt><button type="button" class="text-btn" data-pick-field="${i}" aria-pressed="false" data-i18n-skip>${h(f.control || f.owner || f.key)}</button>${(f.control || f.owner) && f.key ? `<small data-i18n-skip>${h(f.key)}</small>` : ""}</dt>
      <dd data-i18n-skip><b>${h(f.raw_text ?? f.value)}</b> <code>${h((f.bbox_xyxy || []).join(", "))}</code></dd></div>`).join("")}</dl>`;
}

function trainingRow(row, record, key) {
  const url = packUrl("/?case=" + encodeURIComponent(row.case_id) + "#workspace", key);
  const labelState = {labeled: "已核对目标框", confirmed_empty: "已核对为空", unlabeled: "未标注"};
  const visual = {pass: "通过", needs_review: "需复核", unreviewed: "尚未复核", fail: "未通过", error: "复核未完成"};
  const pairPreview = row.instruction && record ? `<div class="training-pair">${[
    [record.before_url, "编辑前", row.before_object_state], [record.after_url, "编辑后", row.after_object_state]
  ].map(([src, label, state]) => `<figure><img src="${h(mediaUrl(src))}" alt="" loading="lazy">
      <figcaption><b>${label}</b><span>${h(labelState[state] || state)}</span></figcaption></figure>`).join("")}</div>
      <p class="fine" data-i18n-skip>${h(row.instruction)}</p>
      ${row.visual_status ? `<p class="training-quality"><b>画面复核</b> · <span>${h(visual[row.visual_status] || row.visual_status)}</span></p>` : ""}` : "";
  const dense = row.dense_review;
  const legend = (dense?.legend || []).filter(item => item.name && Array.isArray(item.color_rgb) &&
    item.color_rgb.length === 3 && item.color_rgb.every(v => Number.isInteger(v) && v >= 0 && v <= 255));
  const densePreview = dense && record && dense.image_sha256 === record.after_sha256 ? `
    <div class="training-dense" data-review-case="${h(row.case_id)}">
    <div class="training-pair">${[[mediaUrl(record.after_url), "成图"], [packUrl(dense.preview_url, key), "待核对感知图"]]
      .map(([src, title]) => `<figure><a href="${h(src)}" target="_blank" rel="noopener"><img src="${h(src)}" alt="${title}" loading="lazy"></a><figcaption>${title}</figcaption></figure>`).join("")}</div>
    <p class="fine">${dense.purpose === "depth" ? "对照成图，检查远近顺序和有效区域。" : "对照成图，检查类别、边界及遮挡区域。"}</p>
    ${legend.length ? `<ul class="training-legend" aria-label="分割类别">${legend.map(item => `<li><i style="background:rgb(${item.color_rgb.join(",")})" aria-hidden="true"></i><span data-i18n-skip>${h(item.name)}</span></li>`).join("")}</ul>` : ""}
    ${typeof dense.approved === "boolean" ? `<p class="fine">${dense.approved ? "此感知图已人工核对通过。" : "此感知图已标记为不通过。"}</p>` : ""}
    <div class="dense-decisions"><button type="button" class="btn secondary" data-dense-vote="yes" disabled>核对通过</button>
    <button type="button" class="btn secondary" data-dense-vote="no" disabled>记录不通过</button></div></div>` : "";
  return `<details class="training-row"><summary><span data-i18n-skip>${h(record?.title || row.case_id)}</span>
    <span class="${row.eligible ? "training-pass" : "training-skip"}">${row.eligible ? "可收录" : "未收录"}</span></summary>
    ${(row.reasons || []).map(reason => `<p class="fine">${h(reason)}</p>`).join("")}
    ${row.split ? `<p class="fine"><span>数据划分</span> <code>${h(row.split)}</code></p>` : ""}
    ${row.object_state ? `<p class="fine"><span>${h(labelState[row.object_state])}</span> · ${h(row.object_count)}</p>` : ""}
    ${pairPreview}
    ${densePreview}
    ${trainingFieldList(row.fields || [], record)}
    <a class="text-btn" href="${h(url)}" target="_blank" rel="noopener">打开对应成图 ↗</a></details>`;
}

function trainingExportModal(initialScope) {
  const key = packId, active = getCase(), task = getTask();
  const records = new Map(state.cases.map(c => [c.id, c]));
  const scopes = {case: "当前成图", task: "当前任务的全部版本", pack: "当前数据包"};
  const sources = {case: active ? [active.id] : [], task: task?.case_ids || [], pack: [...records.keys()]};
  const options = Object.entries(scopes).filter(([id]) => sources[id].length)
    .map(([id, name]) => `<option value="${id}" ${id === initialScope ? "selected" : ""}>${name}</option>`).join("");
  modal("训练集导出", `<section class="training-export"><div class="training-pickers">
    <label>训练用途<select id="training-purpose">${Object.entries(trainingPurposes).map(([id,[name]]) => `<option value="${id}">${name}</option>`).join("")}</select></label>
    <label>样本范围<select id="training-scope">${options}</select></label></div>
    <p class="form-help" id="training-help"></p><div id="training-results"></div>
    <p id="training-status" role="status" aria-live="polite"></p>
    <div class="dialog-foot"><button type="button" id="training-check" class="btn secondary">运行预检</button>
    <button type="button" id="training-download" class="btn lime" disabled>${icon("download")}下载训练包</button></div></section>`);
  const panel = $(".training-export", dialog);
  const purpose = $("#training-purpose", panel), scope = $("#training-scope", panel);
  const check = $("#training-check", panel), save = $("#training-download", panel);
  const help = $("#training-help", panel), status = $("#training-status", panel), result = $("#training-results", panel);
  result.addEventListener("load", event => {
    const area = event.target.closest(".training-dense");
    if (area && [...area.querySelectorAll("img")].every(img => img.complete && img.naturalWidth))
      area.querySelectorAll("button").forEach(button => { button.disabled = false; });
  }, true);
  result.addEventListener("click", async event => {
    const vote = event.target.closest("[data-dense-vote]");
    if (vote && !vote.disabled && receipt) {
      const token = serial;
      const cid = vote.closest("[data-review-case]").dataset.reviewCase;
      const data = reviews.get(cid);
      if (!data) return;
      vote.closest(".dense-decisions").querySelectorAll("button").forEach(b => { b.disabled = true; });
      try {
        await post("/api/training/dense-review", {case_id: cid, purpose: data.purpose, token: data.token, approved: vote.dataset.denseVote === "yes"});
        if (current(token)) await check.onclick();
      } catch (error) {
        if (current(token)) {
          result.replaceChildren(); receipt = null; save.disabled = true;
          status.className = "form-error"; status.textContent = error.message;
        }
      }
      return;
    }
    const choice = event.target.closest("[data-pick-field]");
    if (!choice) return;
    const row = choice.closest(".training-row");
    const active = choice.getAttribute("aria-pressed") !== "true";
    row.querySelectorAll("[data-field-box]").forEach(box => {
      box.style.display = active && box.dataset.fieldBox !== choice.dataset.pickField ? "none" : "";
    });
    row.querySelectorAll("[data-pick-field]").forEach(button =>
      button.setAttribute("aria-pressed", String(active && button === choice)));
  });
  let receipt = null, serial = 0;
  const reviews = new Map();
  const current = token => serial === token && packId === key && dialog.open && panel.isConnected;
  const request = () => scope.value === "pack" ? {purpose: purpose.value, scope: "pack"} :
    {purpose: purpose.value, case_ids: sources[scope.value] || []};
  function reset() {
    serial++;
    receipt = null;
    reviews.clear();
    save.disabled = true;
    help.textContent = trainingPurposes[purpose.value][1];
    status.className = "";
    status.textContent = options ? "" : "此范围内没有样本。";
    result.replaceChildren();
    check.disabled = !options;
  }
  function renderRows(data) {
    for (const row of data.rows) if (row.dense_review) reviews.set(row.case_id, row.dense_review);
    result.innerHTML = `<div class="training-counts"><span>可收录</span><strong>${h(data.accepted)}</strong><span>未收录</span><strong>${h(data.excluded)}</strong></div>
      <div class="training-rows"></div><button type="button" class="text-btn training-more" hidden>显示更多样本</button>`;
    const rows = $(".training-rows", result), more = $(".training-more", result);
    let shown = 0;
    function next() {
      const chunk = data.rows.slice(shown, shown + 16);
      rows.insertAdjacentHTML("beforeend", chunk.map(r => trainingRow(r, records.get(r.case_id), key)).join(""));
      shown += chunk.length;
      more.hidden = shown >= data.rows.length;
    }
    more.onclick = next;
    next();
  }
  scope.onchange = purpose.onchange = reset;
  reset();
  check.onclick = async () => {
    reset();
    const token = serial, selection = request();
    check.disabled = true;
    status.textContent = "正在核对样本与标注…";
    try {
      const data = await post("/api/training/preflight", selection);
      if (!current(token)) return;
      if (!Array.isArray(data.rows) || !data.preflight_id || data.purpose !== selection.purpose) throw new Error("预检结果无效，请重试。");
      receipt = {...selection, preflight_id: data.preflight_id};
      renderRows(data);
      save.disabled = !data.accepted;
      status.textContent = data.accepted ? "" : "没有符合此用途的样本，展开样本可查看原因。";
    } catch (error) {
      if (current(token)) { status.className = "form-error"; status.textContent = error.message; }
    } finally {
      if (current(token)) check.disabled = false;
    }
  };
  save.onclick = async () => {
    if (!receipt || save.disabled) return;
    const token = serial, snapshot = receipt;
    save.disabled = check.disabled = purpose.disabled = scope.disabled = true;
    status.className = "";
    status.textContent = "正在打包并读回校验…";
    try {
      const response = await fetch(packUrl("/api/training/export", key), {method: "POST",
        headers: {"Content-Type": "application/json"}, body: JSON.stringify(snapshot)});
      if (!response.ok) {
        if (response.status === 409 && current(token)) { receipt = null; result.replaceChildren(); }
        const error = await response.json().catch(() => null);
        throw new Error(error?.error || "导出失败，请重新预检。");
      }
      if (!(response.headers.get("Content-Type") || "").startsWith("application/zip")) throw new Error("服务返回了无效的数据，请刷新后重试。");
      const blob = await response.blob();
      if (!current(token)) return;
      downloadFile({blob, filename: `training-${snapshot.purpose}-${snapshot.preflight_id.slice(0,12)}.zip`});
      status.className = "export-success";
      status.textContent = "读回校验通过，训练包已开始下载。";
    } catch (error) {
      if (current(token)) { status.className = "form-error"; status.textContent = error.message; }
    } finally {
      if (current(token)) {
        save.disabled = !receipt;
        check.disabled = purpose.disabled = scope.disabled = false;
      }
    }
  };
}
