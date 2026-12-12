"use strict";

const diagnosticWords = {
  visual_error: ["画面错误", "Image error"], annotation_error: ["标注错误", "Annotation error"],
  mixed_error: ["画面与标注均有错误", "Image and annotation errors"], needs_review: ["需要人工核验", "Evidence needs review"],
  pass: ["自动检查通过", "Automated checks passed"], aspect_distortion: ["人物宽高比形变", "Distorted aspect ratio"],
  matte_fringe: ["轮廓有抠像残色", "Chroma-key fringe"], protected_pixels_changed: ["保护区发生变化", "Protected pixels changed"],
  exact_box_missed: ["可见人物与冻结框不符", "Visible extent misses the frozen box"],
  outside_planned_envelope: ["人物超出放置区", "Person exceeds placement area"], bottom_anchor_missed: ["脚底偏离锚点", "Foot anchor missed"],
  missing_label: ["缺少标注", "Missing annotation"], visible_bbox_mismatch: ["标注框偏离可见人物", "Label box differs from visible extent"],
  object_id_mismatch: ["对象 ID 不符", "Object ID mismatch"], category_mismatch: ["类别不符", "Category mismatch"],
  image_binding_mismatch: ["标签与图像版本不匹配", "Annotation bound to a different frame"],
  object_not_visible: ["无法定位可见人物", "No visible person located"], insufficient_support: ["轮廓证据不足", "Insufficient support"],
  layer_provenance_unverified: ["素材与成图无法核对", "Layer provenance unverified"],
  no_change: ["无需修改", "No change needed"], defer: ["转人工复核", "Deferred for review"],
  repair_annotation: ["修正标注", "Corrected annotation"], refit_at_anchor: ["保持脚底位置并恢复人物比例", "Restored proportions at the foot anchor"],
  decontaminate_matte: ["清理轮廓残色", "Cleaned chroma-key fringe"], rejected: ["候选修复未通过", "Candidate repair rejected"],
};
FrameI18n.add(Object.fromEntries([
  ...Object.values(diagnosticWords),
  ["人物诊断", "Inspect person"], ["核对成图、冻结框和标签", "Compare the image, frozen plan and labels"],
  ["布局约束", "Placement constraint"], ["严格匹配冻结框", "Match the frozen box exactly"],
  ["允许在框内等比缩放，脚底居中", "Fit within the box at the bottom centre"],
  ["运行诊断", "Run diagnostics"], ["执行一次局部修复", "Apply one local repair"],
  ["正在核验…", "Inspecting…"], ["画面", "Image"], ["标注", "Annotation"], ["证据", "Evidence"], ["未发现异常", "No issues found"],
  ["冻结框", "Frozen box"], ["可见框", "Visible box"], ["宽高比偏差", "Aspect ratio error"],
  ["轮廓残色像素", "Key-coloured edge pixels"], ["不可测", "Unavailable"],
  ["接地、投影、身份及自然度仍需目视确认。", "Visually check ground contact, cast shadow, identity and naturalness."],
  ["修复动作", "Repair action"], ["实际变化像素", "Changed pixels"], ["对象外变化像素", "Changed pixels outside object"],
  ["修复验收", "Repair checks"], ["人物对象", "Person instance"],
  ["Gemini 复查", "Gemini recheck"], ["重新核验成图", "Inspect the saved result"], ["正在复查成图…", "Rechecking the saved image…"],
  ["复查记录", "Recheck receipt"], ["初审记录", "Review receipt"],
  ["工具栏与状态栏", "Toolbars and status bar"], ["HUD 文字", "HUD text"],
  ["箱底接地", "Crate-to-floor contact"], ["接触阴影", "Contact shadow"],
  ["指定文字", "Requested text"], ["画面读数", "Visible text"], ["未读清", "Unreadable"],
  ["不适用", "Not applicable"],
  ["模型判定", "Model verdict"], ["综合结论", "Overall verdict"],
  ["标签已有更新，此处保留审查时的对象记录。", "The annotations have changed since these object checks."],
  ["这些验收结果对应修复时的标签。当前标签已另行修订。", "These checks apply to the original repair. The annotations have since been revised."],
  ["按脚底区域等比放置","Fit the actor to the ground region"], ["计划放置区","Planned envelope"],
  ["实测脚点","Measured foot point"], ["允许落脚区域","Allowed foot region"], ["身高范围","Height range"],
  ["可见身高","Visible height"], ["最小身高（px）","Minimum height (px)"], ["最大身高（px）","Maximum height (px)"],
  ["请核对落脚区域和身高范围。","Check the foot region and height range."],
  ["请先画出有效的人物放置区。","Draw a valid placement envelope first."],
  ["注册原生血条量测","Register a native health bar"], ["血条内部采样区域","Interior track sample"],
  ["允许修改的范围","Allowed edit region"], ["每个区域需要四个非负整数坐标。","Enter four nonnegative integer coordinates per region."],
  ["请在指令中写明起止血量，例如“将血条从100%改为65%”。下方坐标使用原图像素，依次为左、上、右、下。","State both percentages, for example “Set health from 100% to 65%”. Enter left, top, right and bottom coordinates in source pixels."],
  ["血条像素读数","Health bar pixel readout"], ["预期血量","Requested health"], ["实测血量","Measured health"],
  ["填充列数","Filled columns"], ["血条样式","HUD integrity"], ["场景保真","Scene preservation"],
  ["量测未确认","Measurement unverified"], ["数值来源","Measurement source"], ["原生像素","Native pixels"],
  ["上下沿偏移（px）","Top and bottom edge offset (px)"], ["血条位置校验","Track position check"],
  ["核验并修复品红底色溢出","Check and repair magenta backing spill"],
  ["恢复受底色污染的边缘","Recover edges affected by the backing colour"],
]));
diagnosticWords.recover_reserved_matte = ["恢复受底色污染的边缘", "Recover edges affected by the backing colour"];

function hudTrace(item) {
  const ev = item.focus?.pixel_evidence;
  if (!ev || !["native_bar","registered_bar"].includes(item.focus.kind)) return "";
  const row = (name,value) => `<dt>${h(name)}</dt><dd>${h(String(value))}</dd>`;
  const edges = ev.vertical_registration;
  return `<div><b>血条像素读数</b><dl class="meta-list">
    ${row("预期血量",Number.isFinite(ev.requested_percent) ? ev.requested_percent+"%" : "—")}
    ${row("实测血量",Number.isFinite(ev.observed_percent) ? Number(ev.observed_percent.toFixed(1))+"%" : "—")}
    ${Number.isInteger(ev.filled_pixels) ? row("填充列数",ev.filled_pixels+" / "+ev.capacity_pixels) : ""}
    ${edges?.status ? row("血条位置校验",edges.status) : ""}
    ${Array.isArray(edges?.offset_y_px) ? row("上下沿偏移（px）",edges.offset_y_px.join(", ")) : ""}
    ${item.hud_checks?.hud_integrity ? row("血条样式",item.hud_checks.hud_integrity) : ""}
    ${item.checks?.scene_preserved ? row("场景保真",item.checks.scene_preserved) : ""}
    </dl>${ev.reason ? `<p class="fine">${h(ev.reason)}</p>` : ""}</div>`;
}

function sceneCheckTrace(checks) {
  if (!checks) return "";
  const names = {hud_layout: "工具栏与状态栏", hud_text: "HUD 文字", crate_contact: "箱底接地", crate_shadow: "接触阴影"};
  const states = {pass: "通过", fail: "未通过", needs_review: "待复核", not_applicable: "不适用"};
  return Object.entries(names).flatMap(([key, name]) => {
    const check = checks[key];
    if (!check) return [];
    const readings = (check.readings || []).map(row => {
      const requested = row.requested ? `<span>指定文字</span> <code>${h(row.requested)}</code> · ` : "";
      const observed = row.observed ? `<code>${h(row.observed)}</code>` : "<span>未读清</span>";
      return `<p class="fine">${requested}<span>画面读数</span> ${observed}</p>`;
    }).join("");
    return [`<div class="review-check"><strong>${name}</strong> <span class="pill">${h(states[check.status] || check.status)}</span><p class="fine">${h(check.evidence)}</p>${readings}</div>`];
  }).join("");
}

function semanticTrace(c) {
  return [["semantic_review", "初审记录"], ["semantic_recheck", "复查记录"]].map(([key, title]) => {
    const item = c[key];
    return item ? `<details class="inspector-fold"><summary>${title}</summary>
      <span>综合结论</span> <span class="pill">${h(item.status)}</span> <code>${h(item.model)}</code>
      ${item.model_status && item.model_status !== item.status ? `<p class="fine"><span>模型判定</span> <code>${h(item.model_status)}</code></p>` : ""}
      ${hudTrace(item)}
      ${sceneCheckTrace(item.scene_checks)}
      ${item.geometry_labels_current === false ? '<p class="fine">标签已有更新，此处保留审查时的对象记录。</p>' : ""}
      ${(item.reasons || []).map(reason => `<p class="fine">${h(reason)}</p>`).join("")}</details>` : "";
  }).join("");
}

async function recheckSavedCase(c) {
  modal("Gemini 复查", '<div id="case-recheck-status" role="status">正在复查成图…</div>');
  const status = $("#case-recheck-status");
  busy = true;
  try {
    const result = await post("/api/reviews/recheck", {case_id: c.id, after_sha256: c.after_sha256});
    await refresh();
    if (status.isConnected) status.innerHTML = semanticTrace(result.case);
  } catch (error) {
    if (status.isConnected) status.textContent = error.message;
  } finally {
    busy = false;
  }
}

function diagnosticText(key) {
  return diagnosticWords[key]?.[0] || key;
}

function diagnosticDetails(result, receipt) {
  const row = (name, value) => `<dt>${h(name)}</dt><dd>${h(String(value))}</dd>`;
  const issues = values => values.length ? values.map(key => `<span>${h(diagnosticText(key))}</span>`).join(" · ") : "未发现异常";
  const problem = (name, values) => `<dt>${name}</dt><dd>${issues(values)}</dd>`;
  const ev = result.evidence;
  return `<p><strong>${h(diagnosticText(result.classification))}</strong></p>
    <dl class="meta-list">${problem("画面", result.visual_errors)}${problem("标注", result.annotation_errors)}
    ${result.evidence_issues.length ? problem("证据", result.evidence_issues) : ""}
    ${row("冻结框", ev.planned_bbox_xyxy.join(", "))}${row("可见框", ev.visible_bbox_xyxy?.join(", ") ?? "不可测")}
    ${row("宽高比偏差", ev.aspect_ratio_relative_error == null ? "不可测" : (ev.aspect_ratio_relative_error * 100).toFixed(2) + "%")}
    ${row("轮廓残色像素", ev.magenta_edge_pixels ?? "不可测")}
    ${receipt ? row("修复动作", diagnosticText(receipt.action)) + row("实际变化像素", receipt.changed_pixels) +
      row("对象外变化像素", receipt.outside_object_changed_pixels) : ""}</dl>
    <p class="fine">接地、投影、身份及自然度仍需目视确认。</p>`;
}

function objectRepairSummary(c) {
  if (!c.object_repair) return "";
  const revision = c.label_revision ? '<p class="fine">这些验收结果对应修复时的标签。当前标签已另行修订。</p>' : "";
  return `<details class="inspector-fold" open><summary>修复验收</summary>${revision}${diagnosticDetails(c.object_repair.after, c.object_repair)}</details>`;
}

function openObjectDiagnostics(c) {
  const ids = c.layout_verification.objects.map(o => o.id);
  modal("人物诊断", `<section id="object-diagnostic"><label>人物对象<select class="input" name="target">
    ${ids.map(id => `<option value="${h(id)}">${h(id)}</option>`).join("")}</select></label>
    <label>布局约束<select name="policy" class="input"><option value="exact">严格匹配冻结框</option>
    <option value="envelope">允许在框内等比缩放，脚底居中</option></select></label>
    ${c.editor_provider === "gemini" && c.layout_appearance_sheet?.sha256 ? '<label class="check"><input type="checkbox" name="matte"><span>核验并修复品红底色溢出</span></label>' : ""}
    <div data-result role="status" aria-live="polite"></div><div class="dialog-foot">
    <button type="button" class="btn secondary" data-diagnose>运行诊断</button>
    <button type="button" class="btn lime" data-repair disabled>执行一次局部修复</button></div></section>`);
  const panel = $("#object-diagnostic"), status = panel.querySelector("[data-result]");
  const [target, policy] = panel.querySelectorAll("select");
  const matte = panel.querySelector('[name="matte"]');
  const inspect = panel.querySelector("[data-diagnose]"), repair = panel.querySelector("[data-repair]");
  let actionable = false;
  panel.onchange = () => { actionable = false; repair.disabled = true; status.replaceChildren(); };
  async function run(apply) {
    if (busy || (apply && !actionable)) return;
    busy = true;
    [inspect, repair, target, policy, matte].filter(Boolean).forEach(el => { el.disabled = true; });
    status.textContent = "正在核验…";
    try {
      const result = await post("/api/objects/" + (apply ? "repair" : "diagnose"), {
        case_id: c.id, after_sha256: c.after_sha256, label_revision: c.label_revision ?? null,
        object_id: target.value, policy: policy.value,
        ...(matte?.checked ? {matte_policy:"reserved_spill"} : {}),
      });
      if (!dialog.open || !panel.isConnected) return;
      if (result.case) {
        await refresh();
        selectCase(result.case.id);
        dialog.close();
        return;
      }
      const diagnosis = result.diagnostic || result.receipt.after;
      status.innerHTML = diagnosticDetails(diagnosis, result.receipt);
      actionable = !apply && !["needs_review", "pass"].includes(diagnosis.classification);
    } catch (error) {
      status.textContent = error.message;
      actionable = false;
    } finally {
      busy = false;
      [inspect, target, policy, matte].filter(Boolean).forEach(el => { el.disabled = false; });
      repair.disabled = !actionable;
    }
  }
  inspect.onclick = () => run(false);
  repair.onclick = () => run(true);
}
