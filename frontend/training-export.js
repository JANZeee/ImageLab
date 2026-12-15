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

const trainingText = (zh,en) => FrameI18n.locale === "en" ? en : zh;
function trainingSize(bytes) {
  const n = Number(bytes);
  if (!Number.isFinite(n) || n < 0) return "—";
  if (n < 1024) return n + " B";
  const unit = Math.min(3, Math.floor(Math.log(n) / Math.log(1024)));
  return (n / 1024 ** unit).toFixed(1) + " " + ["B","KiB","MiB","GiB"][unit];
}

function trainingPurposeName(id) {
  const names = {hud_ocr:"HUD / UI", detection:"Detection", segmentation:"Segmentation", depth:"Relative depth", edit_pairs:"Edit pairs"};
  return Object.hasOwn(names, id) ? trainingText(trainingPurposes[id][0],names[id]) : "—";
}

function trainingCapacity(data) {
  if (!data.registry || !data.accepted) return "";
  const t = trainingText, {counts, frozen} = data.registry;
  return `<div class="tr-plan" data-i18n-skip><div><b>${trainingSize(data.asset_bytes)}</b>
    <span>${t("分卷","Volumes")} ${data.volumes.length} · ${t("每卷素材上限","Asset limit per volume")} ${trainingSize(data.volume_limit)}</span></div>
    <div><span>${t("训练","Train")} <b>${h(counts.train)}</b>　${t("验证","Validation")} <b>${h(counts.val)}</b>　${t("测试","Test")} <b>${h(counts.test)}</b></span>
    <span>${t("沿用原分区","Previously assigned")} ${h(frozen)}</span></div></div>`;
}

function trainingDownloads(id,parts,key) {
  if (!parts?.length) return "";
  return `<div class="tr-links">${parts.map(p=>`<a download class="text-btn" title="SHA-256 · ${h(p.sha256)}"
    href="${h(packUrl("/api/training/jobs/"+id+"/"+p.number+".zip",key))}">${icon("download")}${trainingText("分卷","Part")} ${h(p.number)} · ${trainingSize(p.size)}</a>`).join("")}</div>`;
}

function trainingJobCard(job,key) {
  const t = trainingText;
  const messages = {pending:["排队中","Queued"], checking:["复查样本","Checking samples"], packing:["打包中","Packing"],
    verifying:["核验分卷","Verifying"], ready:["已校验","Verified"], stale:["请重新预检","Run preflight again"],
    failed:["导出失败","Export failed"], cancelled:["已取消","Cancelled"], cancelling:["正在取消","Cancelling"]};
  const progress = ["queued","running"].includes(job.state);
  const code = progress ? job.stage : job.state;
  const msg = messages[code] ? t(...messages[code]) : jobName(code) || t("等待资源","Waiting for resources");
  const action = progress ? "cancel" : ["failed","cancelled"].includes(job.state) ? "retry" : "";
  const version = job.state==="ready" && job.release ? " · v"+h(job.release.revision) : "";
  return `<article class="tr-job" data-i18n-skip data-state="${h(job.state)}">
    <div class="tr-top"><strong>${trainingPurposeName(job.purpose)}${version}</strong>
      <code>${h(job.id.slice(0,8))}</code><span>${msg}${job.total ? ` · ${h(job.done)}/${h(job.total)}` : ""}</span>
      ${action ? `<button class="text-btn" type="button" data-export-id="${h(job.id)}" data-export-action="${action}">${action==="cancel" ? t("取消","Cancel") : t("重试","Retry")}</button>` : ""}</div>
    ${progress && job.total ? `<progress max="${h(job.total)}" value="${h(job.done)}" aria-label="${msg}"></progress>` : ""}
    ${job.error ? `<p>${h(t(job.error,job.state==="stale" ? "Samples or splits changed. Run preflight again." : "Check disk space and source files, then retry."))}</p>` : ""}
    ${job.state==="ready" ? trainingDownloads(job.id,job.parts,key) : ""}</article>`;
}

function trainingHistory(rows,key) {
  const t = trainingText;
  return rows.map(row=>`<article class="tr-job" data-i18n-skip><div class="tr-top">
    <strong>v${h(row.revision)} · ${trainingPurposeName(row.purpose)}</strong>
    <span>${h(row.accepted)} ${t("份样本","samples")}</span>
    <a class="text-btn" download href="${h(packUrl("/api/training/releases/"+row.revision+".json",key))}">${t("清单","Manifest")} JSON</a>
    </div>${trainingDownloads(row.preflight_id,row.parts,key)}</article>`).join("");
}

function trainingExportModal(initialScope, selection = null) {
  const key = packId, active = getCase(), task = getTask();
  const records = new Map((selection?.records || state.cases).map(c => [c.id, c]));
  const scopes = selection ? {batch: selection.approved ? "本批已审核通过" : "本批全部成图"} :
    {case: "当前成图", task: "当前任务的全部版本", pack: "当前数据包"};
  const sources = selection ? {batch: [...selection.ids]} :
    {case: active ? [active.id] : [], task: task?.case_ids || [], pack: [...records.keys()]};
  const options = Object.entries(scopes).filter(([id]) => sources[id].length)
    .map(([id, name]) => `<option value="${id}" ${id === initialScope ? "selected" : ""}>${name}</option>`).join("");
  modal("训练集导出", `<section class="training-export"><div class="training-pickers">
    <label>训练用途<select id="training-purpose">${Object.entries(trainingPurposes).map(([id,[name]]) => `<option value="${id}">${name}</option>`).join("")}</select></label>
    <label>样本范围<select id="training-scope" ${selection ? "disabled" : ""}>${options}</select></label></div>
    <p class="form-help" id="training-help"></p><div id="training-results"></div>
    <p id="training-status" role="status" aria-live="polite"></p>
    <div id="training-current" aria-live="polite"></div>
    <div class="dialog-foot"><button type="button" id="training-check" class="btn secondary">运行预检</button>
    <button type="button" id="training-download" class="btn lime" disabled data-i18n-skip>${icon("download")}${trainingText("后台导出","Start export")}</button></div>
    <details class="tr-history" hidden data-i18n-skip><summary>${trainingText("最近发布","Recent releases")}</summary><div></div></details></section>`);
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
  const jobView = $("#training-current",panel), history = $(".tr-history",panel);
  let historySeq = 0;
  async function loadHistory() {
    const seq = ++historySeq;
    try {
      const data = await api("/api/training/releases", {cache:"no-store"});
      if (seq!==historySeq || !panel.isConnected || key!==packId) return;
      history.hidden = !data.history?.length;
      $("div",history).innerHTML = trainingHistory(data.history||[],key);
    } catch { /* A history lookup must not prevent a new preflight. */ }
  }
  loadHistory();
  const current = token => serial === token && packId === key && dialog.open && panel.isConnected;
  const request = () => !selection && scope.value === "pack" ? {purpose: purpose.value, scope: "pack"} :
    {purpose: purpose.value, case_ids: selection ? sources.batch : sources[scope.value] || [],
      ...(selection?.approved ? {require_approved:true} : {})};
  function reset() {
    serial++;
    receipt = null;
    reviews.clear();
    save.disabled = true;
    help.textContent = trainingPurposes[purpose.value][1];
    if (selection?.approved && purpose.value==="edit_pairs") {
      const notice=document.createElement("strong");
      notice.textContent="仅限人工审核时，编辑前后的两张图均须通过审核。";
      help.append(" ",notice);
    }
    status.className = "";
    status.textContent = options ? "" : "此范围内没有样本。";
    result.replaceChildren();
    jobView.replaceChildren();
    check.disabled = !options;
  }
  function renderRows(data) {
    for (const row of data.rows) if (row.dense_review) reviews.set(row.case_id, row.dense_review);
    result.innerHTML = `<div class="training-counts"><span>可收录</span><strong>${h(data.accepted)}</strong><span>未收录</span><strong>${h(data.excluded)}</strong></div>
      ${trainingCapacity(data)}<div class="training-rows"></div><button type="button" class="text-btn training-more" hidden>显示更多样本</button>`;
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
  async function track(start) {
    const token = ++serial;
    save.disabled = true;
    status.className = "";
    status.textContent = trainingText("关闭窗口后，可在任务中心查看导出进度。","You can close this window and follow the export in Task center.");
    jobView.replaceChildren();
    try {
      let job = await start();
      while (current(token)) {
        jobView.innerHTML = trainingJobCard(job,key);
        if (!["queued","running","cancelling"].includes(job.state)) {
          status.textContent = "";
          if (job.state==="ready") loadHistory();
          return;
        }
        await new Promise(resolve=>setTimeout(resolve,1000));
        if (!current(token)) return;
        job = await api("/api/training/jobs/"+job.id,{cache:"no-store"});
      }
    } catch (error) {
      if (current(token)) {
        status.className = "form-error";
        status.textContent = error.message + " " + trainingText("请到任务中心查看最新状态。","Check the latest status in Task center.");
      }
    }
  }
  save.onclick = () => {
    if (receipt && !save.disabled) return track(()=>post("/api/training/jobs",receipt));
  };
  jobView.onclick = event => {
    const item = event.target.closest("[data-export-action]");
    if (item) return track(()=>post("/api/training/jobs/control",{id:item.dataset.exportId,action:item.dataset.exportAction}));
  };
}
