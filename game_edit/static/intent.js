"use strict";

function intentBars(c) {
  return objectList(c).filter((o) => ["health_bar", "energy_bar"].includes(o.category));
}

function intentBarName(bar) {
  return bar.category === "energy_bar" ? "能量条" : "血条";
}

function intentCrop(c, bar) {
  if (!Number.isFinite(c.width) || !Number.isFinite(c.height) || !bar ||
      !Array.isArray(bar.bbox_xyxy) || bar.bbox_xyxy.length !== 4 || !bar.bbox_xyxy.every(Number.isFinite)) return "";
  const [x, y, right, bottom] = bar.bbox_xyxy;
  const width = right - x, height = bottom - y;
  if (width <= 0 || height <= 0) return "";
  const margin = Math.max(8, height);
  const left = Math.max(0, x - margin), top = Math.max(0, y - margin);
  const w = Math.min(c.width, right + margin) - left;
  const ht = Math.min(c.height, bottom + margin) - top;
  return `<figure class="intent-crop"><svg viewBox="${left} ${top} ${w} ${ht}" role="img" aria-label="当前成图中的${intentBarName(bar)}局部"><image href="${h(mediaUrl(c.after_url))}" width="${c.width}" height="${c.height}"/></svg><figcaption>成图局部 · ${h(bar.id)}</figcaption></figure>`;
}

function openIntentEditor(c, tabs, sources, syncUploadField) {
  const bars = intentBars(c);
  const objects = objectList(c);
  const owners = objects.filter((candidate) => bars.some((bar) => bar.owner_id === candidate.id));
  const options = [
    new Option("由指令指定", ""),
    ...owners.map((owner) => new Option(`所属对象 · ${owner.category} · ${owner.id}`, owner.id)),
    ...bars.map((bar) => new Option(`${intentBarName(bar)} · ${bar.id}`, bar.id)),
  ];
  const sample = bars.length ? null : state.cases.find((candidate) => intentBars(candidate).length);
  const sampleLink = sample ? `<button type="button" class="text-btn" data-intent-example="${h(sample.id)}">打开可编辑样本</button>` : "";
  const empty = bars.length ? "" : `<div class="intent-empty"><p class="form-help">这张成图没有已标注的血条。执行时会从像素中查找已知纯色样式。</p><div class="row">${sampleLink}<button type="button" class="text-btn" data-edit-tab="hud">添加本地 HUD</button></div></div>`;
  const modelOption = `<option value="gemini">Gemini 视觉规划${state.config.gemini_available ? "" : "（未配置）"}</option>`;
  modal("修改已有血条", `${tabs}<form id="intent-editor">${sources}${empty}
    <label id="intent-target-label">目标对象<select name="target_id"></select></label>
    <div class="intent-preview"></div>
    <label>指令解析方式<select name="engine">${modelOption}<option value="rules">本地规则</option></select></label>
    <label>编辑指令<textarea class="input" name="instruction" maxlength="500" required></textarea></label>
    <p class="form-help" id="intent-hint"></p>
    ${modelProgress("已提交截图与指令，正在等待 Gemini 返回编辑计划")}
    ${formEnd("修改并校验")}<button type="button" class="text-btn" id="recheck-intent" hidden>载入最新目标并保留指令</button></form>`);
  const form = $("#intent-editor");
  form.dataset.caseId = c.id;
  form.dataset.afterSha256 = c.after_sha256 || "";
  form.dataset.annotationRevision = c.label_revision || "";
  const select = form.elements.target_id, instruction = form.elements.instruction;
  select.replaceChildren(...options);
  if (bars.length === 1) {
    select.value = owners.find((o) => o.id === bars[0].owner_id)?.id || bars[0].id;
  }
  let previewVersion = 0;
  async function updateTarget() {
    const version = ++previewVersion;
    const upload = form.elements.frame.value === "upload";
    syncUploadField(form);
    $("#intent-target-label", form).hidden = upload || !bars.length;
    const noTargets = $(".intent-empty", form);
    if (noTargets) noTargets.hidden = upload;
    select.disabled = upload || !bars.length;
    const matches = select.value ? bars.filter((bar) => bar.id === select.value || bar.owner_id === select.value) : bars;
    const bar = !upload && matches.length === 1 ? matches[0] : null;
    const selectedOwner = owners.find((owner) => owner.id === select.value && owner.id === bar?.owner_id);
    const isCharacter = selectedOwner && ["robot", "character", "player", "npc", "enemy", "角色", "机器人", "玩家"].includes(selectedOwner.category);
    const example = bar?.category === "energy_bar" ? "把能量条改为65%" :
      isCharacter ? "把选中角色的血量改为65%" : "把血量改为65%";
    const preview = $(".intent-preview", form);
    preview.replaceChildren();
    preview.hidden = false;
    if (bar) preview.innerHTML = intentCrop(c, bar);
    else if (!upload && bars.length) preview.textContent = "选择一个目标以预览当前成图局部，也可在指令中填写具体对象 ID。";
    $("#intent-hint", form).textContent = upload || !bars.length
      ? "支持已知纯色条形样式。存在多条时可输入“把最左侧的血量改为65%”。仅凭像素定位的条形暂不关联角色。"
      : "基于当前成图修改填充量，保存时重新读取像素并核对边框和背景。";
    FrameI18n.setExample(instruction, (bar || upload || !bars.length) ? example : "");
    instruction.placeholder = example;
    if (!bar && (upload || !bars.length)) {
      const file = form.elements.source_image.files[0];
      if (upload && !file) { preview.hidden = true; return; }
      try {
        const image = new Image();
        image.src = upload ? await asDataURL(validateUpload(file)) : mediaUrl(c.after_url);
        await image.decode();
        if (version !== previewVersion || !form.isConnected) return;
        image.alt = "待查找血条的画面";
        image.className = "intent-source";
        preview.replaceChildren(image);
        formError("");
      } catch (error) {
        if (version === previewVersion && form.isConnected) formError(error.message);
      }
    }
  }
  select.onchange = updateTarget;
  form.elements.engine.onchange = () => {
    const useGemini = form.elements.engine.value === "gemini";
    const submit = $("[type=submit]", form);
    submit.textContent = useGemini ? "运行视觉模型并编辑" : "修改并校验";
    submit.disabled = useGemini && !state.config.gemini_available;
  };
  form.elements.engine.onchange();
  form.elements.frame.onchange = updateTarget;
  form.elements.source_image.onchange = updateTarget;
  updateTarget();
}

async function submitIntentEditor(form) {
  const useGemini = form.elements.engine.value === "gemini";
  let payload;
  if (form.elements.frame.value === "upload") {
    payload = {
      frame: "upload", instruction: form.elements.instruction.value,
      source_image: await asDataURL(validateUpload(form.elements.source_image.files[0])),
    };
  } else {
    payload = {
      case_id: form.dataset.caseId,
      instruction: form.elements.instruction.value,
      annotation_revision: form.dataset.annotationRevision || null,
    };
    if (form.dataset.afterSha256) payload.after_sha256 = form.dataset.afterSha256;
    if (form.elements.target_id.value) payload.target_id = form.elements.target_id.value;
  }
  if (!useGemini) return post("/api/edits/intent", payload);
  return postModelEdit(form, "/api/edits/intent/gemini", payload);
}

function intentVerification(c) {
  const v = c.verification, plan = c.intent_plan;
  if (!v || !plan || plan.operation !== "set_bar_percent") return "";
  const coords = (box) => Array.isArray(box) && box.length === 4 ? `[${box.join(", ")})` : "—";
  const pct = (value) => Number.isFinite(value) ? `${Number(value.toFixed(2))}%` : "—";
  const lines = [
    ["目标对象", plan.target_id], ["所属对象", plan.owner_id || "未关联"],
    ["指令目标", pct(plan.requested_percent)], ["像素读回", pct(v.observed_percent)],
    ["填充像素", `${v.filled_pixels} / ${v.capacity_pixels} 列`],
    ["完整目标框", coords(v.bbox_xyxy)], ["实际变化框", v.changed_bbox_xyxy ? coords(v.changed_bbox_xyxy) : "无像素变化"],
    ["填充区外", v.outside_fill_unchanged === true ? "像素一致" : "需核对"],
  ];
  const rounding = Number.isFinite(v.observed_percent) && Math.abs(plan.requested_percent - v.observed_percent) > .005
    ? '<p class="fine">填充宽度取整到像素列，实际比例由成图读回。</p>' : "";
  const inference = c.model_inference;
  let modelReport = "";
  if (inference) {
    const target = { health: "血量", energy: "能量" }[inference.target_kind] || "数值";
    const seconds = Number.isFinite(inference.elapsed_ms) ? `${(inference.elapsed_ms / 1000).toFixed(1)} s` : "—";
    modelReport = `<div class="model-report"><div class="minor-title">模型推理</div><dl class="meta-list"><dt>视觉模型</dt><dd>${h(inference.model)}</dd><dt>返回计划</dt><dd>${h(target)} → ${pct(inference.requested_percent)}</dd><dt>模型耗时</dt><dd>${seconds}</dd></dl></div>`;
  }
  return `<div class="divider"></div><section class="intent-report">${modelReport}<div class="minor-title">成图校验 <span class="pill${v.status === "pass" ? " lime" : ""}">${v.status === "pass" ? "通过" : "待核对"}</span></div><dl class="meta-list">${lines.map(([label, value]) => `<dt>${label}</dt><dd>${h(value)}</dd>`).join("")}</dl>${rounding}</section>`;
}
