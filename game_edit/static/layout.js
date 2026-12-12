"use strict";

function layoutPath(id, suffix = "") {
  return "/api/layouts/" + encodeURIComponent(id) + suffix;
}
function layoutLink(id, caseId) {
  const url = new URL(packUrl("/"), location.origin);
  if (caseId) url.searchParams.set("case", caseId);
  url.searchParams.set("layout", id);
  url.hash = "workspace";
  return url.pathname + url.search + url.hash;
}
function layoutCaseReport(c) {
  if (!c.layout_plan_id) return "";
  const report = c.layout_verification || {};
  const objects = Array.isArray(report.objects) ? report.objects : [];
  return `<section class="layout-report"><h3 class="minor-title">生成前的人物布局</h3>
    ${report.status === "pass" ? `<p class="fine">像素校验通过${Number.isInteger(report.outside_changed_pixels) ? ` · 框外改变 ${report.outside_changed_pixels} 像素` : ""}</p>` : ""}
    ${objects.map(o => `<div class="layout-verified-row"><b>${h(o.id)}</b> <code>[${h((o.bbox_xyxy || o.planned_bbox_xyxy || []).join(", "))})</code>
      ${o.actor_geometry ? `<small><span>计划放置区</span> <code>${h(o.planned_bbox_xyxy.join(", "))}</code>
      <span>实测脚点</span> <code>${h((o.actor_geometry.foot_center_xy || []).join(", "))}</code>
      <span>可见身高</span> <code>${h(o.actor_geometry.visible_height_px)} px</code></small>` : ""}</div>`).join("")}
    <a class="text-btn" href="${h(layoutLink(c.layout_plan_id, c.id))}">${icon("box")}查看冻结布局与标注</a></section>`;
}
function layoutEditorMarkup(c) {
  return `<fieldset id="layout-editor" class="layout-editor">
    <div class="layout-top"><label>已冻结布局<select id="layout-history"><option value="">选择已保存的布局…</option></select></label></div>
    <section id="layout-draft">
      <div class="layout-grid"><div class="layout-images">
        <label>输入画面<select id="layout-frame">${c ? `<option value="after">${editFrameLabel(c)}</option>${singleFrameLabel(c) ? "" : '<option value="before">原图（编辑前）</option>'}` : ""}${getTask() ? "" : '<option value="upload">上传新截图</option>'}</select></label>
        <p class="fine" id="layout-case-name"></p>
        <label id="layout-upload-field" hidden>背景截图<input type="file" id="layout-upload" class="input" accept="image/png,image/jpeg,image/webp"></label>
        <div class="layout-stage"><canvas id="layout-canvas" hidden aria-label="输入画面，拖动以画出人物目标框"></canvas><span class="fine" id="layout-source-hint"></span></div>
        <div class="layout-caption"><span id="layout-size" class="mono"></span><span>在图上拖动，画出每个人物的边界。</span></div>
      </div><div class="layout-controls">
        <label>编辑指令<textarea id="layout-instruction" class="input" maxlength="2000"></textarea></label>
        <details class="layout-proposal"><summary>让 Gemini 建议位置</summary>
          <label>建议人数<input id="layout-proposal-count" class="input" type="number" value="2" min="1" max="6" step="1" required></label>
          <button type="button" id="layout-propose" class="btn secondary">根据输入画面建议位置</button>
          <p class="fine">${state.config.gemini_available ? "使用空白布局开始。模型返回后可调整每个框。" : "请先配置 Gemini API Key。"}</p></details>
        <div class="object-head"><h3 class="minor-title" id="layout-count">人物目标框 · 0 人</h3><button type="button" class="text-btn" id="layout-add">＋ 输入坐标</button></div>
        <p class="fine">最多 6 人，人物框可相邻。以原始像素填写 [左，上，右，下)，右边和下边不包含在框内。</p>
        <div id="layout-objects"></div>
        <p id="layout-validation" class="form-help" aria-live="polite"></p>
        <button type="button" id="layout-freeze" class="btn lime">${icon("check")}冻结布局并查看标注</button>
      </div></div>
    </section>
    <section id="layout-frozen" hidden></section>
    <p id="layout-status" class="fine" role="status"></p>
    <p class="form-error" role="alert" hidden></p>
  </fieldset>`;
}
function layoutFrozenMarkup(plan) {
  const path = layoutPath(plan.plan_id);
  const frameName = {before:"编辑前原图", after:"编辑后成图", upload:"上传截图"}[plan.source_frame] || "输入画面";
  const sourceName = state.cases.find(c => c.id === plan.source_case_id)?.title;
  return `<div class="layout-grid"><div class="layout-images">
    <h3 class="minor-title">冻结布局预览</h3>
    <p class="fine">${h(frameName)}${sourceName ? ` · ${h(sourceName)}` : ""}</p>
    <img class="layout-frozen-preview" src="${h(packUrl(path + "/preview.png"))}" alt="在原始背景上绘制的生成前人物目标框">
    <div class="layout-caption"><span class="mono">${h(plan.canvas_size.join(" × "))} px</span><span>${h(plan.objects.length)} 个人物</span></div>
    <div class="people-actions"><a class="text-btn" href="${h(packUrl(path))}" download="layout.json">${icon("download")}下载布局 JSON</a>
    <a class="text-btn" href="${h(packUrl(path + "/preview.png"))}" download="layout-preview.png">下载标框图</a>
    <a class="text-btn" href="${h(layoutLink(plan.plan_id, plan.source_case_id))}" target="_blank" rel="noopener">布局链接</a></div>
    <details class="source-note"><summary>布局与来源标识</summary><div>ID <code>${h(plan.plan_id)}</code></div>
    <div>布局 SHA-256 <code>${h(plan.plan_sha256)}</code></div><div>输入 SHA-256 <code>${h(plan.source_sha256)}</code></div>
    <a href="${h(packUrl(path + "/source.png"))}" download="source.png">下载输入画面</a></details>
    </div><div class="layout-controls"><div class="object-head"><h3 class="minor-title">生成前标注</h3><button type="button" class="text-btn" id="layout-revise">${icon("edit")}编辑副本</button></div>
    <p class="instruction" data-i18n-skip>${h(plan.instruction)}</p>
    <ul class="layout-labels">${plan.objects.map(o => `<li><b data-i18n-skip>${h(o.id)}</b><span data-i18n-skip>${h(o.category)}</span>
      <code>[${h(o.bbox_xyxy.join(", "))}) px</code>${o.description ? `<small data-i18n-skip>${h(o.description)}</small>` : ""}
      ${o.actor_geometry ? `<small><span>允许落脚区域</span> <code>${h(o.actor_geometry.foot_region_xyxy.join(", "))}</code>
      <span>身高范围</span> <code>${h(o.actor_geometry.height_range_px.join("–"))} px</code></small>` : ""}</li>`).join("")}</ul>
    <label>人物素材来源<select id="layout-provider"><option value="gemini">Gemini 生成人物素材图${state.config.gemini_available ? "" : "（未配置）"}</option>
      <option value="assets">本地透明 PNG</option></select></label>
    <div id="layout-assets">${plan.objects.map(o => `<label>${h(o.id)} · 透明 PNG<input type="file" class="input" data-asset-for="${h(o.id)}" accept="image/png"></label>`).join("")}</div>
    <p id="layout-model-note" class="form-help" hidden><span>使用已保存的素材图，或调用一次图像模型生成所有人物的透明素材，再按冻结框合成。</span> <code data-i18n-skip>${h(state.config.agents?.edit || state.config.gemini_image_model || "Gemini")}</code></p>
    <label id="layout-contact-option" class="check"><input id="layout-contact" type="checkbox" checked><span>为站立人物添加脚底接触阴影</span></label>
    <button type="button" id="layout-render" class="btn lime" disabled>${icon("play")}<span>按冻结布局生成</span></button>
    <button type="button" id="layout-new-sheet" class="text-btn" hidden>重新请求一张人物素材图（额外调用模型）</button></div></div>`;
}
function setLayoutQuery(id) {
  const url = new URL(location.href);
  if (id) {
    url.searchParams.set("layout", id);
    url.hash = "workspace";
  } else url.searchParams.delete("layout");
  history.replaceState(null, "", url);
}
function openLayoutEditor(initialCase, initialPlanId) {
  const taskCaseIds = getTask()?.case_ids;
  modal("人物布局", layoutEditorMarkup(initialCase));
  const editor = $("#layout-editor"), find = selector => $(selector, editor);
  const frame = find("#layout-frame"), upload = find("#layout-upload");
  const instruction = find("#layout-instruction"), canvas = find("#layout-canvas");
  FrameI18n.setExample(instruction, "在指定位置添加人物，匹配场景的光照与透视。");
  const draft = find("#layout-draft"), frozen = find("#layout-frozen");
  const historyPicker = find("#layout-history"), status = find("#layout-status");
  let sourceCase = initialCase, frozenPlan = null, source = null, sourceVersion = 0;
  let uploadedUrl = "", sourceHash = "", snapshotId = "", objects = [], nextId = 1, drag = null;
  const current = () => editor.isConnected && dialog.open;
  function showError(error) {
    if (current()) formError(error ? error.message || String(error) : "");
  }
  async function work(message, action) {
    if (busy) return;
    busy = editor.disabled = true;
    status.textContent = message;
    showError();
    try {
      await action();
    } catch (error) {
      showError(error);
    } finally {
      busy = editor.disabled = false;
      status.textContent = "";
    }
  }
  function sourcePayload() {
    if (!source) throw new Error("请先选择输入画面。");
    if (frame.value !== "upload") return {frame: frame.value, case_id: sourceCase.id};
    return snapshotId ? {frame:"upload", source_plan_id:snapshotId}
      : {frame:"upload", source_image:uploadedUrl};
  }
  async function refreshHistory() {
    try {
      const {plans} = await api("/api/layouts");
      if (!current()) return;
      const sorted = plans.filter(plan => !taskCaseIds || taskCaseIds.includes(plan.source_case_id)).sort((a, b) =>
        Number(b.source_case_id === sourceCase?.id) - Number(a.source_case_id === sourceCase?.id));
      historyPicker.replaceChildren(new Option("选择已保存的布局…", ""),
        ...sorted.map(p => {
          const scene = state.cases.find(c => c.id === p.source_case_id)?.title || p.source_case_id || "上传截图";
          return new Option(`${scene} · ${p.instruction || ""} · ${p.plan_id.slice(0, 8)}`, p.plan_id);
        }));
      historyPicker.value = frozenPlan?.plan_id || "";
    } catch (error) {
      if (current()) historyPicker.replaceChildren(new Option("暂时无法读取已保存的布局", ""));
    }
  }
  function validBox(o) {
    if (!source) return false;
    const [x1,y1,x2,y2] = o.bbox_xyxy;
    return [x1,y1,x2,y2].every(Number.isInteger) && x1 >= 0 && y1 >= 0 &&
      x1 < x2 && y1 < y2 && x2 <= source.naturalWidth && y2 <= source.naturalHeight;
  }
  function validPlacement(o) {
    if (!o.actor_geometry) return true;
    const {foot_region_xyxy: foot, height_range_px: heights} = o.actor_geometry;
    const [l,t,r,b] = o.bbox_xyxy;
    return validBox({bbox_xyxy:foot}) && heights.every(Number.isInteger) &&
      heights[0] >= 1 && heights[0] <= heights[1] && heights[1] <= source.naturalHeight &&
      Math.max(l,foot[0]) < Math.min(r,foot[2]) && Math.max(t,foot[1]) < Math.min(b,foot[3]);
  }
  function draw() {
    if (!source) return;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(source, 0, 0, canvas.width, canvas.height);
    const scaleX = canvas.width / source.naturalWidth, scaleY = canvas.height / source.naturalHeight;
    const font = Math.max(11, canvas.width / 70);
    ctx.font = `bold ${font}px system-ui`;
    function rect(box, label, colour) {
      const [x1,y1,x2,y2] = box;
      const left = x1 * scaleX, top = y1 * scaleY;
      ctx.lineWidth = Math.max(2, canvas.width / 420);
      ctx.strokeStyle = colour;
      ctx.strokeRect(left, top, (x2-x1) * scaleX, (y2-y1) * scaleY);
      ctx.fillStyle = colour;
      const width = ctx.measureText(label).width + 8;
      const x = Math.max(0, Math.min(left, canvas.width - width));
      const y = top >= font + 5 ? top - font - 5 : top;
      ctx.fillRect(x, y, width, font + 5);
      ctx.fillStyle = "#172111";
      ctx.fillText(label, x + 4, y + font);
    }
    objects.filter(validBox).forEach(o => {
      rect(o.bbox_xyxy, o.id, "#adff54");
      if (o.actor_geometry && validPlacement(o)) rect(o.actor_geometry.foot_region_xyxy, "↓", "#76dbef");
    });
    if (drag) rect(dragBox(), drag.id, "#76dbef");
  }
  function updateDraft() {
    const incomplete = source && objects.find(o => !validBox(o));
    const overlap = !incomplete && objects.find((o, i) => objects.slice(0, i).some(other => {
      const [l,t,r,b] = o.bbox_xyxy, [x,y,x2,y2] = other.bbox_xyxy;
      return Math.max(l,x) < Math.min(r,x2) && Math.max(t,y) < Math.min(b,y2);
    }));
    const hint = !instruction.value.trim() ? "请填写编辑指令。"
      : incomplete ? `请为 ${incomplete.id} 填写画面范围内的四个整数，左小于右，上小于下。`
      : overlap ? `${overlap.id} 与其他人物框重叠，请调整边界。`
      : source && objects.some(o => !validPlacement(o)) ? "请核对落脚区域和身高范围。" : "";
    find("#layout-validation").textContent = hint;
    find("#layout-count").textContent = `人物目标框 · ${objects.length} 人`;
    find("#layout-add").disabled = !source || objects.length >= 6;
    find("#layout-freeze").disabled = !source || !objects.length || Boolean(hint);
    find("#layout-propose").disabled = !state.config.gemini_available || !source || objects.length > 0 || !instruction.value.trim() ||
      !find("#layout-proposal-count").validity.valid;
    draw();
  }
  function showObjects() {
    const labels = ["左 X₁", "上 Y₁", "右 X₂", "下 Y₂"];
    find("#layout-objects").innerHTML = objects.map((o, i) => `<section class="layout-person" data-index="${i}">
      <div class="object-head"><b>${h(o.id)}</b><button type="button" class="text-btn" data-remove aria-label="移除 ${h(o.id)}">移除</button></div>
      <div class="box-inputs">${labels.map((label,j) => `<label>${label}<input type="number" class="input" data-coordinate="${j}" min="0" step="1" value="${o.bbox_xyxy[j] ?? ""}"></label>`).join("")}</div>
      <label class="check"><input type="checkbox" data-grounded ${o.actor_geometry ? "checked" : ""}><span>按脚底区域等比放置</span></label>
      ${o.actor_geometry ? `<div><span class="fine">允许落脚区域</span><div class="box-inputs">${labels.map((label,j) => `<label>${label}<input class="input" type="number" min="0" step="1" data-constraint="foot_region_xyxy" data-pos="${j}" value="${o.actor_geometry.foot_region_xyxy[j] ?? ""}"></label>`).join("")}</div>
        <div class="box-inputs">${["最小身高（px）","最大身高（px）"].map((label,j) => `<label>${label}<input class="input" type="number" min="1" step="1" data-constraint="height_range_px" data-pos="${j}" value="${o.actor_geometry.height_range_px[j] ?? ""}"></label>`).join("")}</div></div>` : ""}
      <label>人物外观（可选）<input class="input" data-description maxlength="500" placeholder="服饰、姿态或朝向" value="${h(o.description)}"></label>
      </section>`).join("");
    updateDraft();
  }
  async function loadSource(fromSnapshot = false) {
    const generation = ++sourceVersion;
    source = drag = null;
    showError();
    canvas.hidden = true;
    const hint = find("#layout-source-hint");
    hint.hidden = false;
    hint.textContent = "正在载入画面…";
    find("#layout-size").textContent = "";
    const isUpload = frame.value === "upload";
    find("#layout-upload-field").hidden = !isUpload;
    find("#layout-case-name").textContent = !isUpload && sourceCase ? sourceCase.title : "";
    if (!fromSnapshot) {
      objects = [];
      nextId = 1;
      sourceHash = snapshotId = uploadedUrl = "";
    }
    showObjects();
    try {
      let url = fromSnapshot && packUrl(layoutPath(snapshotId, "/source.png"));
      if (!url && isUpload) {
        if (!upload.files[0]) { hint.textContent = "请选择背景截图。"; return; }
        url = await asDataURL(validateUpload(upload.files[0]));
        if (generation !== sourceVersion) return;
        uploadedUrl = url;
      } else if (!url) {
        url = mediaUrl(frame.value === "before" ? sourceCase.before_url : sourceCase.after_url);
      }
      const image = new Image();
      image.src = url;
      await image.decode();
      if (generation !== sourceVersion || !current()) return;
      if (image.naturalWidth * image.naturalHeight > 16_000_000) throw new Error("图片最多 1600 万像素。");
      source = image;
      const scale = Math.min(1, 1400 / Math.max(image.naturalWidth, image.naturalHeight));
      canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
      canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
      canvas.hidden = false;
      hint.hidden = true;
      find("#layout-size").textContent = `${image.naturalWidth} × ${image.naturalHeight} px`;
      updateDraft();
    } catch (error) {
      if (generation === sourceVersion && current()) {
        hint.textContent = "无法显示输入画面。";
        showError(error);
      }
    }
  }
  function nextPersonId() {
    if (frame.value === "after" && sourceCase) {
      const reserved = new Set(objectList(sourceCase).map(o => o.id));
      while (reserved.has(`people-${nextId}`)) nextId++;
    }
    return `people-${nextId}`;
  }
  function assignObjects(rows) {
    objects = rows.map(o => ({id:o.id, category:"people", bbox_xyxy:[...o.bbox_xyxy], description:o.description || "",
      ...(o.actor_geometry ? {actor_geometry:structuredClone(o.actor_geometry)} : {})}));
    nextId = Math.max(0, ...objects.map(o => Number(/^people-(\d+)$/.exec(o.id)?.[1]) || 0)) + 1;
    showObjects();
  }
  function startPerson(bbox) {
    draftChanged = true;
    const o = {id:nextPersonId(), category:"people", bbox_xyxy:bbox, description:""};
    nextId++;
    objects.push(o);
    showObjects();
    return o;
  }
  function point(event) {
    const b = canvas.getBoundingClientRect();
    return [Math.max(0, Math.min(source.naturalWidth, Math.round((event.clientX - b.left) * source.naturalWidth / b.width))),
      Math.max(0, Math.min(source.naturalHeight, Math.round((event.clientY - b.top) * source.naturalHeight / b.height)))];
  }
  function dragBox() {
    const [x1,y1] = drag.start, [x2,y2] = drag.end;
    return [Math.min(x1,x2),Math.min(y1,y2),Math.max(x1,x2),Math.max(y1,y2)];
  }
  canvas.onpointerdown = event => {
    if (!source || drag || event.button !== 0) return;
    const empty = objects.find(o => o.bbox_xyxy.every(v => v === null));
    if (!empty && objects.length >= 6) {
      showError(new Error("每个布局最多可放置六个人物。"));
      return;
    }
    const start = point(event);
    drag = {pointer:event.pointerId, start, end:start, id:empty?.id || nextPersonId(), empty};
    canvas.setPointerCapture(event.pointerId);
  };
  canvas.onpointermove = event => {
    if (drag?.pointer !== event.pointerId) return;
    drag.end = point(event);
    draw();
  };
  canvas.onpointercancel = () => { drag = null; draw(); };
  canvas.onpointerup = event => {
    if (drag?.pointer !== event.pointerId) return;
    drag.end = point(event);
    const box = dragBox(), empty = drag.empty;
    drag = null;
    if (box[0] < box[2] && box[1] < box[3]) {
      if (empty) { empty.bbox_xyxy = box; draftChanged = true; showObjects(); }
      else startPerson(box);
    } else draw();
  };
  find("#layout-add").onclick = () => {
    startPerson([null,null,null,null]);
    find(".layout-person:last-child input").focus();
  };
  find("#layout-objects").oninput = event => {
    const el = event.target, o = objects[el.closest("[data-index]").dataset.index];
    draftChanged = true;
    if (el.hasAttribute("data-grounded")) {
      if (!el.checked) delete o.actor_geometry;
      else if (validBox(o)) {
        const [l,t,r,b] = o.bbox_xyxy, inset = Math.floor((r-l)/4);
        o.actor_geometry = {foot_region_xyxy:[l+inset,b-Math.max(1,Math.ceil((b-t)/8)),r-inset,b],
          height_range_px:[Math.max(1,Math.floor((b-t)*0.75)),b-t],protected_boxes:[]};
      } else {
        el.checked = false;
        showError(new Error("请先画出有效的人物放置区。"));
        return;
      }
      showError();
      showObjects();
      return;
    }
    if (el.hasAttribute("data-constraint"))
      o.actor_geometry[el.dataset.constraint][Number(el.dataset.pos)] = Number.isFinite(el.valueAsNumber) ? el.valueAsNumber : null;
    if (el.hasAttribute("data-coordinate"))
      o.bbox_xyxy[Number(el.dataset.coordinate)] = Number.isFinite(el.valueAsNumber) ? el.valueAsNumber : null;
    if (el.hasAttribute("data-description")) o.description = el.value;
    updateDraft();
  };
  find("#layout-objects").onclick = event => {
    const remove = event.target.closest("[data-remove]");
    if (remove) {
      objects.splice(Number(remove.closest("[data-index]").dataset.index), 1);
      draftChanged = true;
      showObjects();
    }
  };
  function draftPayload() {
    return {...sourcePayload(), instruction:instruction.value.trim(), ...(sourceHash ? {source_sha256:sourceHash} : {})};
  }
  find("#layout-propose").onclick = () => work("Gemini 正在查看输入画面…", async () => {
    const count = find("#layout-proposal-count");
    if (!count.reportValidity()) return;
    const {proposal} = await post("/api/layouts/propose", {...draftPayload(), count:count.valueAsNumber});
    if (proposal.canvas_size[0] !== source.naturalWidth || proposal.canvas_size[1] !== source.naturalHeight)
      throw new Error("建议坐标与当前输入尺寸不匹配。");
    sourceHash = proposal.source_sha256;
    instruction.value = proposal.instruction || instruction.value;
    // Suggestions are draft slots. Reserve identifiers already used by the source scene.
    nextId = 1;
    const suggestions = proposal.objects.map(o => {
      const id = nextPersonId();
      nextId++;
      return {...o, id};
    });
    assignObjects(suggestions);
    draftChanged = true;
  });
  find("#layout-freeze").onclick = () => work("正在保存生成前布局…", async () => {
    const {plan} = await post("/api/layouts", {...draftPayload(), objects});
    displayFrozen(plan);
    await refreshHistory();
  });
  function displayFrozen(plan) {
    ++sourceVersion;
    draftChanged = false;
    frozenPlan = plan;
    draft.hidden = true;
    frozen.hidden = false;
    frozen.innerHTML = layoutFrozenMarkup(plan);
    setLayoutQuery(plan.plan_id);
    historyPicker.value = plan.plan_id;
    find("#layout-revise").onclick = () => {
      const parentId = plan.source_case_id || plan.source_origin?.parent_case_id;
      sourceCase = state.cases.find(c => c.id === parentId) || initialCase;
      frame.value = plan.source_frame || plan.source_origin?.parent_frame || "upload";
      if (frame.value !== "upload" && sourceCase?.id !== parentId) {
        // A published snapshot can still supply its original pixels after its source case is removed.
        frame.value = "upload";
      }
      upload.value = "";
      uploadedUrl = "";
      snapshotId = plan.plan_id;
      sourceHash = plan.source_sha256;
      FrameI18n.fillSavedValue(instruction, plan.instruction || "");
      assignObjects(plan.objects);
      frozenPlan = null;
      historyPicker.value = "";
      setLayoutQuery(null);
      frozen.hidden = true;
      frozen.replaceChildren();
      draft.hidden = false;
      loadSource(true);
    };
    const provider = find("#layout-provider"), generate = find("#layout-render");
    const assets = find("#layout-assets"), newSheet = find("#layout-new-sheet");
    let savedSheet = false;
    function updateRender() {
      const local = provider.value === "assets";
      assets.hidden = !local;
      find("#layout-contact-option").hidden = local;
      find("#layout-model-note").hidden = local || savedSheet;
      newSheet.hidden = local || !savedSheet;
      $("span", generate).textContent = !local && savedSheet ? "在本地重新解析已保存的素材图" : "按冻结布局生成";
      generate.disabled = local && $$("input", assets).some(input => !input.files.length);
    }
    provider.onchange = updateRender;
    assets.onchange = updateRender;
    updateRender();
    generate.onclick = () => work("正在按冻结布局渲染并校验像素…", () => submitRender(false));
    newSheet.onclick = () => work("正在请求新的素材图并渲染…", () => submitRender(true));
    async function submitRender(requestNewSheet) {
      const payload = {plan_sha256:plan.plan_sha256, provider:provider.value};
      if (provider.value === "gemini" && find("#layout-contact").checked) payload.ground_contact = {};
      if (requestNewSheet && provider.value === "gemini") payload.new_sheet = true;
      if (provider.value === "assets") {
        payload.assets = {};
        for (const input of $$("input", assets)) {
          const file = validateUpload(input.files[0]);
          if (file.type !== "image/png") throw new Error("每个人物都需要带透明背景的 PNG 素材。");
          payload.assets[input.dataset.assetFor] = await asDataURL(file);
        }
      }
      let saved;
      try {
        const result = await post(layoutPath(plan.plan_id, "/render"), payload);
        saved = result.case;
      } catch (error) {
        if (payload.provider === "gemini" && error.message.includes("素材图已保存")) {
          savedSheet = true;
          updateRender();
        }
        throw error;
      }
      state.cases = [saved, ...state.cases.filter(c => c.id !== saved.id)];
      try { await refresh(); } catch { /* The render response includes the published case. */ }
      dialog.close();
      selectCase(saved.id);
      state.mode = "after";
      state.boxes = true;
      bindViewer();
      toast("成图与冻结布局已保存");
    }
  }
  async function openSaved(id) {
    await work("正在读取冻结布局…", async () => {
      const result = await api(layoutPath(id));
      const plan = result.plan || result;
      if (taskCaseIds && !taskCaseIds.includes(plan.source_case_id)) throw new Error("此布局不属于当前任务。");
      displayFrozen(plan);
    });
    if (current()) historyPicker.value = frozenPlan?.plan_id || "";
  }
  historyPicker.onchange = () => {
    if (historyPicker.value && mayDiscardDraft()) openSaved(historyPicker.value);
    else historyPicker.value = frozenPlan?.plan_id || "";
  };
  let previousFrame = frame.value;
  frame.onchange = () => {
    if (objects.length && !mayDiscardDraft()) {
      frame.value = previousFrame;
      return;
    }
    previousFrame = frame.value;
    loadSource();
  };
  upload.onchange = () => loadSource();
  instruction.oninput = updateDraft;
  find("#layout-proposal-count").oninput = updateDraft;
  const onClose = () => {
    if (dialog.open && current()) return;
    dialog.removeEventListener("close", onClose);
    if (!dialog.open) setLayoutQuery(null);
  };
  dialog.addEventListener("close", onClose);
  if (initialPlanId) {
    loadSource();
    openSaved(initialPlanId);
  } else {
    setLayoutQuery(null);
    loadSource();
  }
  refreshHistory();
}
