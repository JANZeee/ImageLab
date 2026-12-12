"use strict";

FrameI18n.add({
  "此版本尚无自动标注":"This version has no automatic annotations yet",
  "标注此版本":"Annotate this version",
  "用 Gemini 重读文字":"Read text again with Gemini",
  "复核文字框位置":"Verify text box positions", "旧文字框尚未经过局部像素复读。":"These older boxes have not been checked against pixel crops.",
  "局部复读待确认":"Unconfirmed in crops",
  "OCR 框":"OCR boxes", "此图暂无文字框":"No text boxes for this frame yet",
  "待复核的候选框":"Candidate boxes for review",
  "自动标注":"Automatic annotations", "正在自动标注…":"Annotating automatically…", "标注已完成":"Annotations ready",
  "部分标注待复核":"Annotations need review", "OCR 词框":"OCR word boxes", "HUD 数字":"HUD numbers",
  "自动标注未完成":"Automatic annotation failed",
  "更新人物框":"Update player boxes",
  "Player 框":"Player boxes", "下载图片和标注":"Download image and annotations", "重试自动标注":"Retry annotations",
  "框已核对":"Box verified", "人物覆盖待复核，暂缓 YOLO 导出。":"Review player coverage before using a YOLO export.",
});

let frameLabelFocus = null;

function visibleTextBoxes(words, width, height) {
  const result = [];
  const seen = new Set();
  for (const row of words) {
    const box = row.bbox_xyxy;
    if (!Array.isArray(box) || box.length !== 4 || !box.every(Number.isInteger)) continue;
    const [x,y,r,b] = box;
    if (x < 0 || y < 0 || r > width || b > height || x >= r || y >= b) continue;
    const text = row.text;
    if (!text || seen.has(box.join(","))) continue;
    seen.add(box.join(","));
    result.push({text, bbox_xyxy:box});
  }
  return result;
}

function frameAnnotationPanel(c) {
  if (!state.config.frame_annotations_available || !c?.after_sha256) return "";
  return `<details class="inspector-fold" data-frame-annotations hidden open>
    <summary>自动标注${icon("chevron")}</summary><div data-frame-annotation-content aria-live="polite"></div>
  </details>`;
}

async function bindFrameAnnotations(c) {
  const panel = $("[data-frame-annotations]");
  if (!c || !panel) return;
  const output = $("[data-frame-annotation-content]", panel);
  const badge = $("[data-frame-annotation-status]");
  const key = packId;
  const query = new URLSearchParams({case_id:c.id, after_sha256:c.after_sha256});
  const route = "/api/frame-annotations";
  const setStatus = text => { if (badge) badge.textContent = text ? FrameI18n.t(text) : ""; };
  const retryButton = '<button type="button" class="text-btn" data-frame-retry>重试自动标注</button>';

  function bindRetry() {
    const button = $("[data-frame-retry]", output);
    if (button) button.onclick = async () => {
      button.disabled = true;
      try {
        await post(route+"/retry", {case_id:c.id, after_sha256:c.after_sha256});
        if (panel.isConnected) {
          const dense = $("[data-perception-result]");
          if (dense && dense.dataset.status !== "processing") bindPerception(c);
          await read();
        }
      } catch (error) {
        if (!panel.isConnected) return;
        output.insertAdjacentHTML("beforeend", `<p role="alert">${h(error.message)}</p>`);
        button.disabled = false;
      }
    };
  }

  async function syncHud(report) {
    const reading = report.ocr?.hud;
    if (!reading || (FrameExport.hudReport(c) && c.hud_readings.created_at === reading.created_at)) return;
    try {
      const saved = await api(packUrl("/api/annotations/hud/" + encodeURIComponent(c.id), key), undefined, false);
      if (!panel.isConnected || !FrameExport.hudReport({...c, hud_readings:saved})) return;
      c.hud_readings = saved;
      delete c.hud_readings_error;
      const hud = $("[data-hud-panel]");
      if (hud) hud.outerHTML = hudPanel(c);
    } catch { /* The automatic annotation card still shows the verified fields. */ }
  }

  function show(report) {
    panel.hidden = false;
    const numeric = report.ocr?.numeric_checks || [];
    const players = report.players?.objects || [];
    const words = report.ocr?.words || [];
    const verified = report.ocr?.verified_hud_numbers || [];
    const supported = players.filter(row => row.status === "supported");
    const hasGeometry = Boolean(report.ocr?.word_geometry);
    const upgradePlayers = report.player_stability_upgrade_available;
    c.textBoxes = visibleTextBoxes(hasGeometry ? words : [], c.width, c.height);
    const rows = [
      ...numeric.map(row => ({label:row.claim[4] || row.claim[0], value:row.claim[2], owner:row.visible_owner || row.claim[1],
                             box:row.claim[3], supported:row.status === "supported", evidence:row.evidence})),
      ...players.map(row => ({label:row.id, value:row.category, box:row.bbox_xyxy,
                             supported:row.status === "supported", evidence:row.evidence})),
    ];
    const list = supportedOnly => rows.map((row, i) => row.supported === supportedOnly ? `<li>
      <button type="button" class="text-btn" data-frame-box="${i}" data-i18n-skip>${h(row.label)} · ${h(row.value)}${row.owner ? " · "+h(row.owner) : ""}</button>
      <small>${row.supported ? "框已核对" : "待复核"} <code>${h(row.box?.join(", ") || "")}</code></small>
      <p class="fine" data-i18n-skip>${h(row.evidence || "")}</p></li>` : "").join("");
    if (report.players && !report.players.error) {
      c.reviewedPlayers = supported;
    }
    renderOverlay();
    setStatus(report.status === "ready" ? "标注已完成" : "部分标注待复核");
    const oldOcr = report.ocr?.word_source === "windows_ocr";
    const ocrModel = oldOcr ? "Windows OCR" : report.ocr?.word_model;
    output.innerHTML = `<p class="fine"><span>OCR 词框</span> ${c.textBoxes.length}${ocrModel ? ` (<span data-i18n-skip>${h(ocrModel)}</span>)` : ""} · <span>HUD 数字</span> ${verified.length}/${numeric.length} · <span>Player 框</span> ${supported.length}/${players.length}</p>
      ${hasGeometry ? (report.ocr?.unresolved_words?.length ? `<p class="fine"><span>局部复读待确认</span> · ${report.ocr.unresolved_words.length}</p>` : "") : '<p class="fine">旧文字框尚未经过局部像素复读。</p>'}
      <a class="btn secondary" download href="${h(packUrl(route+"/export.zip?"+query))}">${icon("download")}<span>下载图片和标注</span></a>
      ${report.players?.coverage && (report.players.coverage !== "supported" ||
        players.some(row => row.status !== "supported" && row.category !== "non_player"))
        ? '<p class="fine">人物覆盖待复核，暂缓 YOLO 导出。</p>' : ""}
      ${Object.values(report.errors || {}).map(error => `<p role="status" class="fine">${h(error)}</p>`).join("")}
      ${report.status === "partial" ? retryButton : upgradePlayers ? '<button type="button" class="text-btn" data-frame-retry>更新人物框</button>' : !hasGeometry ? '<button type="button" class="text-btn" data-frame-retry>复核文字框位置</button>' : ""}
      <ul class="pubg-evidence">${list(true)}</ul>
      ${rows.some(row => !row.supported) ? `<details><summary>待复核的候选框</summary><ul class="pubg-evidence">${list(false)}</ul></details>` : ""}`;
    for (const button of output.querySelectorAll("[data-frame-box]")) {
      button.onclick = () => {
        const row = rows[Number(button.dataset.frameBox)];
        frameLabelFocus = {id:c.id, sha:c.after_sha256, bbox_xyxy:row.box, label:row.value,
                           layer:Number(button.dataset.frameBox) < numeric.length ? "ocr" : "player"};
        state.mode = "after";
        bindViewer();
      };
    }
    if (report.status === "partial" || upgradePlayers || !hasGeometry) bindRetry();
  }

  async function read() {
    try {
      const {report} = await api(route+"?"+query);
      if (!panel.isConnected || report.case_id !== c.id || report.image_sha256 !== c.after_sha256) return;
      if (report.status === "processing") {
        panel.hidden = false;
        output.textContent = FrameI18n.t("正在自动标注…");
        setStatus("正在自动标注…");
        setTimeout(() => { if (panel.isConnected) read(); }, 1600);
      } else if (report.status === "ready" || report.status === "partial") {
        show(report);
        void syncHud(report);
      } else if (report.status === "failed") {
        panel.hidden = false;
        setStatus("自动标注未完成");
        output.innerHTML = Object.values(report.errors || {}).map(error => `<p role="status">${h(error)}</p>`).join("") + retryButton;
        bindRetry();
      } else if (report.status === "not_started") {
        panel.hidden=false;
        setStatus("此版本尚无自动标注");
        output.innerHTML = `<p role="status">${h(c.frame_annotations_error || FrameI18n.t("此版本尚无自动标注"))}</p>
          <button type="button" class="text-btn" data-frame-retry>标注此版本</button>`;
        bindRetry();
      }
    } catch (error) {
      if (!panel.isConnected) return;
      panel.hidden = false;
      output.innerHTML = `<p role="alert">${h(error.message)}</p><button class="text-btn" type="button">重新读取</button>`;
      output.querySelector("button").onclick = read;
    }
  }
  await read();
}
