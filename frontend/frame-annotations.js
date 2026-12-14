"use strict";

FrameI18n.add({
  "验收清单":"Acceptance checklist","逐项通过":"Checks passed","画面需修复":"Image needs repair",
  "标签需复核":"Check annotations","证据不足":"Review needed","多视图支持":"Confirmed across views",
  "文字冲突":"Text conflicts","目标未确认":"Unconfirmed targets","标签框已收紧":"Boxes refined",
  "数字归属或位置未确认":"Value, field or position unconfirmed","同一控件有多个读数":"Conflicting widget values",
  "目标数量未核实":"Count unconfirmed","缺少同位置的文字证据":"No matching OCR at this location",
  "清单仅覆盖部分指令，请核对原文。":"The checklist covers part of this prompt. Check the full brief.",
  "本地未确认":"Not confirmed locally","多视图冲突":"Conflicting views",

  "可能漏标人物":"People may be missing", "可能漏标车辆":"Vehicles may be missing", "预设人物未确认":"Unconfirmed planned body",
  "人物候选待核对":"Check person proposals", "车辆候选待核对":"Check vehicle proposals", "角色归属不明":"Unknown role",
  "同一位置角色变化":"Role changed at the same location", "重复目标框":"Duplicate target box",
  "任务标注规则":"Task labels", "重标本任务全部版本":"Relabel all versions",
  "已关联":"Linked", "身份待确认":"Uncertain links", "上版未匹配":"Previous only",
  "本版目标":"Targets", "旧版标注，尚未应用任务规则。":"Legacy labels. Task rules have not been applied.",
  "调整类别只改变目标标注。应用后会处理此任务的全部图片，缺少的模型结果可能产生 API 费用。":"The target selection controls object labels. Applying processes all images in this task. Missing model results can incur API charges.",
  "仅文字识别和文字框在本机运行。HUD 语义和目标复核仍可能调用云端。":"Text and box extraction run locally. HUD semantics and object review can still use cloud models.",
  "本地 OCR 未完成，未转用云端。请检查本地模型或切换引擎。":"Local OCR failed. No cloud fallback was used. Check the local model or change engines.",
  "处理任务标注中…":"Applying task labels…", "目标待复核，暂缓导出目标 YOLO。":"Target coverage needs review. Target YOLO export is on hold.",
  "当前任务未启用目标检测":"Object detection is off for this task",
  "位置冲突":"Uncertain match","新目标":"New","未启用":"Off", "车辆":"Vehicle",
  "显示编辑候选框":"Show edit proposals", "标注规则已变更，请重新标注。":"Annotation rules have changed. Relabel this task.",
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
  "预设框匹配":"Planned box matches", "对比预设与成图":"Compare planned and actual", "关闭框对比":"Hide box comparison",
  "青色虚线为预设，橙色实线为已核对的人物。":"Cyan dashes show targets. Orange outlines show verified people.",
  "位置匹配":"Matched", "位置偏移":"Offset", "类别不符":"Wrong class", "未确认人物":"Unconfirmed",
  "未匹配到预设框的人物":"People outside the plan", "全部人物":"All people", "仅玩家":"Players only",
  "人物标注待复核，暂停导出人物 YOLO。":"People labels need review before YOLO export.",
});

let frameLabelFocus = null;

function frameLayoutPanel(players, supported) {
  const layout = players.layout_check;
  if (!layout?.checks?.length) return "";
  const names = {matched:"位置匹配",offset:"位置偏移",wrong_category:"类别不符",unconfirmed:"未确认人物"};
  const counts = supported.filter(row=>row.category === "player").length;
  const complete = players.coverage === "supported" && !players.recovery?.error &&
    !layout.checks.some(row=>row.status === "unconfirmed") &&
    players.objects.every(row=>row.status === "supported" || row.category === "non_player");
  const playerExport = complete && counts && !supported.some(row=>row.category === "person");
  return `<details data-layout-check class="hud-evidence" open>
    <summary><span>预设框匹配</span> ${layout.matched}/${layout.checks.length}</summary>
    <button type="button" class="btn secondary" data-layout-toggle aria-pressed="false">对比预设与成图</button>
    <p class="fine">青色虚线为预设，橙色实线为已核对的人物。</p>
    <ol class="pubg-evidence">${layout.checks.map((row,index)=>`<li data-layout-row class="fine">
      <b>#${index+1}</b> · <span>${h(names[row.status] || names.unconfirmed)}</span> · IoU ${Number.isFinite(row.iou) ? h(row.iou) : "—"}
      <small data-i18n-skip>${h(row.expected_category)}${row.category ? " → "+h(row.category) : ""}</small></li>`).join("")}</ol>
    ${layout.unmatched_ids?.length ? `<p class="fine"><span>未匹配到预设框的人物</span> ${layout.unmatched_ids.length}</p>` : ""}
    <p class="fine">YOLO · <span>全部人物</span> ${complete ? supported.length : "—"} · <span>仅玩家</span> ${playerExport ? counts : "—"}</p>
    ${complete ? "" : '<p class="fine">人物标注待复核，暂停导出人物 YOLO。</p>'}
  </details>`;
}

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

function targetSummary(targets) {
  if (!targets) return "";
  if (!targets.classes?.length) return '<p class="fine">当前任务未启用目标检测</p>';
  const reasons = {people_coverage:"可能漏标人物", vehicle_coverage:"可能漏标车辆", unconfirmed_layout:"预设人物未确认",
    person_review:"人物候选待核对", vehicle_review:"车辆候选待核对", role_unknown:"角色归属不明",
    track_uncertain:"身份待确认", role_conflict:"同一位置角色变化", duplicate_box:"重复目标框"};
  const count = status => targets.objects.filter(row=>row.track_status===status).length;
  return `<div class="target-stats"><span><span>本版目标</span> <b>${targets.objects.length}</b></span>
    <span><span>已关联</span> ${count("matched")}</span><span><span>新目标</span> ${count("new")}</span>
    ${count("uncertain") ? `<span><span>身份待确认</span> ${count("uncertain")}</span>` : ""}
    ${targets.not_seen?.length ? `<span><span>上版未匹配</span> ${targets.not_seen.length}</span>` : ""}</div>
    ${(targets.review_reasons || []).map(reason=>`<span class="target-warning">${h(reasons[reason] || reason)}</span>`).join(" ")}
    ${!targets.yolo_available ? '<p class="fine">目标待复核，暂缓导出目标 YOLO。</p>' : ""}`;
}

function acceptancePanel(a) {
  if (!a?.checks?.length) return "";
  const route = {pass:"逐项通过", labels:"标签需复核", image:"画面需修复", review:"证据不足"};
  const reasons = {missing_owner_or_value:"数字归属或位置未确认", multiple_matches:"同一控件有多个读数",
    duplicate_owner:"同一控件有多个读数", count_unconfirmed:"目标数量未核实",no_text_confirmation:"缺少同位置的文字证据"};
  const {ocr={},targets={}} = a.signals || {};
  return `<details class="hud-evidence acceptance-summary"><summary><span>验收清单</span> ${Number(a.matched)}/${a.checks.length}
    · <span class="${a.route==="pass"?"is-good":"is-attention"}">${h(route[a.route]||route.review)}</span></summary>
    ${a.truncated ? '<p class="fine">清单仅覆盖部分指令，请核对原文。</p>' : ""}
    <ol class="pubg-evidence">${a.checks.map(row=>`<li><b>${h(route[row.route]||route.review)}</b>
      <span data-i18n-skip>${h(row.text)}</span>
      ${row.evidence?`<small data-i18n-skip>${h(row.evidence)}</small>`:""}
      ${reasons[row.reason]?`<small>${h(reasons[row.reason])}</small>`:""}</li>`).join("")}</ol>
    <p class="fine"><span>多视图支持</span> · OCR ${Number(ocr.supported||0)} · <span>目标</span> ${Number(targets.supported||0)}
      <br><span>文字冲突</span> ${Number(ocr.conflict||0)} · <span>目标未确认</span> ${Number(targets.unconfirmed||0)}
      ${a.geometry_updates?`<br><span>标签框已收紧</span> ${Number(a.geometry_updates)}`:""}</p></details>`;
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

  let policy;
  function options(report) {
    if (!policy) return "";
    return `<details class="task-label-options">
      <summary><span>任务标注规则</span> · <span>${h(annotationTargets[policy.targets])}</span></summary>
      ${report.annotation_policy ? "" : '<p class="fine">旧版标注，尚未应用任务规则。</p>'}
      ${annotationOptions(policy)}
      <p class="fine" data-local-note>仅文字识别和文字框在本机运行。HUD 语义和目标复核仍可能调用云端。</p>
      <p class="fine">调整类别只改变目标标注。应用后会处理此任务的全部图片，缺少的模型结果可能产生 API 费用。</p>
      <button type="button" data-apply-label-policy class="btn secondary">重标本任务全部版本</button>
      <p role="alert" class="fine" hidden></p>
    </details>`;
  }

  function bindOptions() {
    const area = $(".task-label-options", output);
    if (!area) return;
    const engine = $("[data-ocr-engine]",area), targets = $("[data-targets]",area);
    const button = $("[data-apply-label-policy]",area), error = $("[role=alert]",area);
    const sync = () => {
      $("[data-local-note]",area).hidden = engine.value === "vlm";
      button.disabled = !policy.available_ocr.includes(engine.value);
    };
    engine.onchange = sync;
    sync();
    button.onclick = async () => {
      button.disabled = targets.disabled = engine.disabled = true;
      error.hidden = true;
      try {
        await post(route+"/policy", {case_id:c.id, after_sha256:c.after_sha256, revision:policy.revision,
          targets:targets.value,ocr_engine:engine.value});
        if (!panel.isConnected) return;
        c.reviewedTargets = [];
        c.textBoxes = [];
        frameLabelFocus = null;
        renderOverlay();
        await read();
      } catch (err) {
        error.textContent = err.message;
        error.hidden = false;
        targets.disabled = engine.disabled = false;
        sync();
      }
    };
  }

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
    const layout = report.players?.layout_check?.checks?.length ? report.players.layout_check : null;
    const hasGeometry = Boolean(report.ocr?.word_geometry);
    const upgradePlayers = report.player_stability_upgrade_available;
    c.textBoxes = visibleTextBoxes(hasGeometry ? words : [], c.width, c.height);
    const targets = report.targets;
    c.reviewedTargets = targets?.objects;
    const sourceRows = targets ? targets.objects : players;
    const rows = [
      ...numeric.map(row => ({label:row.claim[4] || row.claim[0], value:row.claim[2], owner:row.visible_owner || row.claim[1],
                             box:report.ocr?.geometry_updates?.find(g=>String(g.before)===String(row.claim[3]))?.after || row.claim[3], supported:row.status === "supported", evidence:row.evidence})),
      ...sourceRows.map(row => ({label:row.track_id || row.id, value:row.category, box:row.bbox_xyxy,
                             track:row.track_status, role:row.observed_role, view:row.cross_view?.status,
                             supported:row.status === "supported", evidence:row.evidence})),
    ];
    const list = supportedOnly => rows.map((row, i) => row.supported === supportedOnly ? `<li>
      <button type="button" class="text-btn" data-frame-box="${i}" data-i18n-skip>${h(row.label)} · ${h(row.value)}${row.owner ? " · "+h(row.owner) : ""}</button>
      ${row.track ? `<small><span>${({new:"新目标",matched:"已关联",uncertain:"身份待确认"})[row.track]}</span>${row.role && row.role!==row.value ? " · "+h(row.role) : ""}</small>` : ""}
      ${row.view==="unconfirmed"?'<small>本地未确认</small>':row.view==="conflict"?'<small>多视图冲突</small>':""}
      <small>${row.supported ? "框已核对" : "待复核"} <code>${h(row.box?.join(", ") || "")}</code></small>
      <p class="fine" data-i18n-skip>${h(row.evidence || "")}</p></li>` : "").join("");
    if (report.players && !report.players.error) {
      c.reviewedPlayers = supported;
    }
    setStatus(report.status === "ready" && !targets?.review_reasons?.length ? "标注已完成" : "部分标注待复核");
    const oldOcr = report.ocr?.word_source === "windows_ocr";
    const ocrModel = oldOcr ? "Windows OCR" : report.ocr?.word_model;
    output.innerHTML = `${acceptancePanel(report.acceptance)}${options(report)}${targetSummary(targets)}
      ${targets && c.source_kind==="model_edit" && c.objects?.length && !c.has_object_reference
         ? '<label class="proposal-toggle"><input type="checkbox" data-show-proposals><span>显示编辑候选框</span></label>' : ""}
      <p class="fine"><span>OCR 词框</span> ${c.textBoxes.length}${ocrModel ? ` (<span data-i18n-skip>${h(ocrModel)}</span>)` : ""} · <span>HUD 数字</span> ${verified.length}/${numeric.length}${targets ? "" : ` · <span>${layout ? "人物框" : "Player 框"}</span> ${supported.length}/${players.length}`}</p>
      ${hasGeometry ? (report.ocr?.unresolved_words?.length ? `<p class="fine"><span>局部复读待确认</span> · ${report.ocr.unresolved_words.length}</p>` : "") : '<p class="fine">旧文字框尚未经过局部像素复读。</p>'}
      <a class="btn secondary" download href="${h(packUrl(route+"/export.zip?"+query))}">${icon("download")}<span>下载图片和标注</span></a>
      ${layout ? frameLayoutPanel(report.players, supported) : ""}
      ${!targets && !layout && report.players?.coverage && (report.players.coverage !== "supported" ||
        players.some(row => row.status !== "supported" && row.category !== "non_player"))
        ? '<p class="fine">人物覆盖待复核，暂缓 YOLO 导出。</p>' : ""}
      ${Object.values(report.errors || {}).map(error => `<p role="status" class="fine">${h(error)}</p>`).join("")}
      ${report.status === "partial" ? retryButton : upgradePlayers ? '<button type="button" class="text-btn" data-frame-retry>更新人物框</button>' : !hasGeometry ? '<button type="button" class="text-btn" data-frame-retry>复核文字框位置</button>' : ""}
      <ul class="pubg-evidence">${list(true)}</ul>
      ${rows.some(row => !row.supported) ? `<details><summary>待复核的候选框</summary><ul class="pubg-evidence">${list(false)}</ul></details>` : ""}`;
    bindOptions();
    const proposals = $("[data-show-proposals]",output);
    if (proposals) {
      proposals.checked = Boolean(c.showEditProposals);
      proposals.onchange = () => { c.showEditProposals = proposals.checked; renderOverlay(); };
    }
    if (layout) {
      const control = $("[data-layout-toggle]",output);
      // Scope the overlay to this result panel. Replacing a panel also clears its comparison.
      control.plan = {id:c.id, sha:c.after_sha256, checks:layout.checks};
      control.onclick = () => {
        const selected = control.getAttribute("aria-pressed") !== "true";
        control.setAttribute("aria-pressed", String(selected));
        control.textContent = selected ? "关闭框对比" : "对比预设与成图";
        if (selected) frameLabelFocus = null;
        if (selected && state.mode !== "after") {
          state.mode = "after";
          bindViewer();
        } else renderOverlay();
      };
    }
    renderOverlay();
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
      const {report,policy:currentPolicy} = await api(route+"?"+query);
      if (!panel.isConnected || report.case_id !== c.id || report.image_sha256 !== c.after_sha256) return;
      policy = currentPolicy;
      if (report.status === "processing") {
        if (policy) {
          c.reviewedTargets = [];
          c.textBoxes = [];
          frameLabelFocus = null;
        }
        panel.hidden = false;
        output.textContent = FrameI18n.t("正在自动标注…");
        renderOverlay();
        setStatus("正在自动标注…");
        setTimeout(() => { if (panel.isConnected) read(); }, 1600);
      } else if (report.status === "ready" || report.status === "partial") {
        show(report);
        void syncHud(report);
      } else if (report.status === "cancelled" && report.previous_status) {
        show({...report, status:"partial"});
        setStatus("标注已取消");
      } else if (report.status === "failed" || report.status === "cancelled") {
        panel.hidden = false;
        if (policy) {
          c.reviewedTargets = [];
          c.textBoxes = [];
          frameLabelFocus = null;
          renderOverlay();
        }
        setStatus(report.status === "cancelled" ? "标注已取消" : "自动标注未完成");
        output.innerHTML = options(report) + Object.values(report.errors || {}).map(error => `<p role="status">${h(error)}</p>`).join("") + retryButton;
        bindOptions();
        bindRetry();
      } else if (report.status === "not_started") {
        panel.hidden=false;
        setStatus("此版本尚无自动标注");
        output.innerHTML = `${options(report)}<p role="status">${h(c.frame_annotations_error || FrameI18n.t("此版本尚无自动标注"))}</p>
          <button type="button" class="text-btn" data-frame-retry>标注此版本</button>`;
        bindOptions();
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
