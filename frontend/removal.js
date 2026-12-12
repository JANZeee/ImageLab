"use strict";

// The mask uses source-image pixels and half-open boxes, including at the right and bottom edges.
function removalBoxValid(box, width, height) {
  return Array.isArray(box) && box.length === 4 && box.every(Number.isInteger) &&
    box[0] >= 0 && box[1] >= 0 && box[0] < box[2] && box[1] < box[3] &&
    box[2] <= width && box[3] <= height;
}

function removalOwnedBoxes(objects, id) {
  const selected = new Set([id]);
  for (let previous = 0; previous !== selected.size;) {
    previous = selected.size;
    for (const object of objects) {
      if (selected.has(object.owner_id)) selected.add(object.id);
    }
  }
  return objects.filter(object => selected.has(object.id)).map(object => object.bbox_xyxy);
}

// Square dilation in two sliding-window passes. A PNG mask can have disconnected islands.
function paintRemovalMask(canvas, mask, padding, pointMode = false, dirty) {
  const {width, height} = canvas;
  const [x0, y0, x1, y1] = dirty || [0, 0, width, height];
  const left = Math.max(0, x0-padding), right = Math.min(width, x1+padding);
  const top = Math.max(0, y0-padding), bottom = Math.min(height, y1+padding);
  const w = right-left, h = bottom-top;
  const firstRow = Math.max(0, top-padding), lastRow = Math.min(height, bottom+padding);
  const ctx = canvas.getContext("2d");
  const overlay = ctx.createImageData(w, h);
  const person = [118,219,239,155], shadow = [255,168,68,160], border = [224,229,228,140];
  let rows;
  if (padding) {
    rows = new Uint8Array((lastRow-firstRow) * w);
    for (let y = firstRow; y < lastRow; y++) {
      const offset = y * width;
      let count = 0;
      for (let x = Math.max(0, left-padding); x < Math.min(left+padding, width); x++) count += mask[offset+x];
      for (let x = left; x < right; x++) {
        if (x + padding < width) count += mask[offset+x+padding];
        rows[(y-firstRow)*w+x-left] = count > 0;
        if (x >= padding) count -= mask[offset+x-padding];
      }
    }
  }
  const columns = new Uint16Array(w);
  for (let y = firstRow; y < bottom + padding; y++) {
    const outY = y-padding;
    for (let x = left; x < right; x++) {
      const column = x-left;
      if (padding && y < lastRow) columns[column] += rows[(y-firstRow)*w+column];
      if (outY >= top) {
        const value = mask[outY*width+x];
        if (value || columns[column]) {
          const colour = !pointMode || value === 1 ? person : value === 2 ? shadow : border;
          overlay.data.set(colour, ((outY-top)*w+column)*4);
        }
      }
      if (padding && outY-padding >= firstRow) columns[column] -= rows[(outY-padding-firstRow)*w+column];
    }
  }
  ctx.putImageData(overlay, left, top);
}

function hasRemovalEditor(config) {
  return Object.hasOwn(config, "gemini_removal_available");
}

function canRefineRemoval(c) {
  return Boolean(c?.removal?.draw_reusable && c.removal.input_annotations_sha256 && c.mask_url);
}

function removalSourceLinks(c) {
  if (!c.removal) return "";
  const available = (id) => id && id !== c.id && state.cases.some(item => item.id === id);
  const links = [];
  if (available(c.parent_case_id)) {
    links.push(`<button type="button" class="text-btn" data-case="${h(c.parent_case_id)}">${icon("left")}打开移除前的案例</button>`);
  }
  const root = c.generation_origin?.case_id;
  if (root !== c.parent_case_id && available(root)) {
    links.push(`<button type="button" class="text-btn" data-case="${h(root)}">${icon("scene")}打开生成底图</button>`);
  }
  return links.length ? `<div class="removal-sources">${links.join("")}</div>` : "";
}

const pendingRestores = new Set();
async function restoreInsertion(c, button) {
  if (!c?.restore_target_id || pendingRestores.has(c.id)) return;
  pendingRestores.add(c.id);
  button.disabled = true;
  try {
    const {case: saved} = await post("/api/edits/remove", {
      provider: "restore_source", frame: "after", case_id: c.id, target_id: c.restore_target_id,
      after_sha256: c.after_sha256, annotation_revision: c.label_revision || null,
    });
    if (!saved?.id) throw new Error("服务返回了无效的数据，请刷新后重试。");
    state.cases = [saved, ...state.cases.filter(item => item.id !== saved.id)];
    if (state.activeId === c.id && state.route === "workspace") selectCase(saved.id);
    else render();
    toast("移除结果已保存，可点击「滑动对比」查看变化。");
  } catch (error) {
    toast(error.message);
  } finally {
    pendingRestores.delete(c.id);
    button.disabled = false;
    if (state.activeId === c.id && state.route === "workspace") render();
  }
}

function openRemovalEditor(c, tabs, sources, syncUploadField, reuseDraw = false) {
  reuseDraw = reuseDraw && canRefineRemoval(c);
  const coordinates = ["左 X", "上 Y", "右 X", "下 Y"].map((label, i) =>
    `<label>${label}<input class="input" type="number" name="edge${i}" min="0" step="1" required></label>`).join("");
  modal(reuseDraw ? "调整上次选区" : "移除对象", `${tabs}<form id="removal-editor">
    <div class="removal-grid">
      <figure class="removal-preview">
        <div class="removal-stage">
          <p class="fine" id="removal-load" role="status">正在读取截图…</p>
          <div class="removal-bounds" hidden>
            <img alt="用于移除对象的输入画面" draggable="false">
            <canvas hidden aria-hidden="true"></canvas>
            <svg preserveAspectRatio="none" aria-label="拖动绘制移除区域"></svg>
          </div>
        </div>
        <figcaption><span class="removal-key" id="removal-area-key"><i></i>修复区域</span>
          <span id="removal-point-key" hidden><span class="removal-key"><i></i>人物</span><span class="removal-key shadow"><i></i>投影</span><span class="removal-key padding" hidden><i></i>扩展区域</span></span>
          <code id="removal-size"></code></figcaption>
      </figure>
      <div class="removal-controls">
        ${sources}
        <p class="form-help"><span>云端修复模型</span> · <code data-i18n-skip>${h((reuseDraw && c.removal.model) || state.config.agents?.removal || state.config.gemini_image_model || "Gemini")}</code></p>
        ${state.config.gemini_removal_available || reuseDraw ? "" : '<p class="form-help removal-setup"><button type="button" class="text-btn" data-act="api-settings">打开 API 与模型设置</button></p>'}
        <label>删除指令（可选）<textarea class="input" name="instruction" rows="2" maxlength="2000" placeholder="描述要删除的对象和需要保留的细节"></textarea></label>
        <label>模型参考范围<select name="context_mode">
          <option value="auto">自动（有指令时参考整图）</option>
          <option value="local">局部放大与蒙版</option>
          <option value="full">整幅截图</option>
        </select></label>
        <label>移除区域<select name="region"></select></label>
        ${pointRemovalControls()}
        <div id="removal-manual"><p class="fine">在画面上拖出矩形，或输入原图像素坐标。</p><div class="box-inputs">${coordinates}</div></div>
        <p class="form-help" id="removal-owned" hidden>蒙版包含此对象及其关联对象。</p>
        <div id="removal-file" hidden><label>蒙版 PNG<input class="input" type="file" name="mask_image" accept="image/png"></label>
          <p class="fine">蒙版须与输入图像同尺寸。白色标出要移除的像素，黑色或透明区域保留。</p></div>
        <label>蒙版向外扩展（px）<input class="input" type="number" name="padding_px" min="0" max="32" step="1" value="0" required></label>
        ${reuseDraw ? '<label class="check-option"><input name="match_boundary" type="checkbox">匹配选区边缘色调</label>' : ""}
      </div>
    </div>
    ${modelProgress(reuseDraw ? "正在合成调整后的选区…" : "正在修复所选区域…")}${formEnd(reuseDraw ? "保存调整结果" : "移除并保存")}
    <button type="button" class="text-btn" id="reload-removal" hidden>重新载入输入图像与标注</button>
  </form>`);
  const form = $("#removal-editor");
  if (c) {
    form.dataset.caseId = c.id;
    form.dataset.beforeSha256 = c.before_sha256 || "";
    form.dataset.afterSha256 = c.after_sha256 || "";
    form.dataset.annotationRevision = c.label_revision || "";
  }
  const fields = form.elements;
  fields.context_mode.onchange = () => { fields.instruction.required = fields.context_mode.value === "full"; };
  const submit = $('[type=submit]', form);
  const bounds = $(".removal-bounds", form);
  const overlay = $("svg", bounds);
  const canvas = $("canvas", bounds);
  const loader = $("#removal-load", form);
  const inputs = $$("#removal-manual input", form);
  let picture = null, maskPixels = null, savedObjects = [], sourceVersion = 0, maskVersion = 0;
  let drag = null, manualPadding = "0";
  fields.frame.value = reuseDraw ? "before" : c ? "after" : "upload";
  if (reuseDraw) {
    form.dataset.reuseDraw = "true";
    form.dataset.featherPx = String(c.removal.feather_px ?? 0);
    fields.frame.disabled = true;
    fields.instruction.value = c.instruction;
    fields.instruction.readOnly = true;
    fields.context_mode.value = "full";
    fields.context_mode.disabled = true;
    fields.match_boundary.checked = c.removal.boundary_color_mode !== "model";
  }
  const pointEditor = new PointRemovalEditor(form, overlay, canvas, () => picture, paint);
  form.pointRemoval = pointEditor;
  form.addEventListener("keydown", event => {
    if (fields.region.value === "point" && event.target.tagName === "INPUT" && event.key === "Enter")
      event.preventDefault();
  });

  function selectedBoxes() {
    if (fields.region.value.startsWith("id:")) return removalOwnedBoxes(savedObjects, fields.region.value.slice(3));
    return fields.region.value === "box" ? [inputs.map(input => input.valueAsNumber)] : [];
  }

  function paint() {
    const inpaintReady = reuseDraw || state.config.gemini_removal_available === true;
    const boxMode = fields.region.value === "box", maskMode = fields.region.value === "mask";
    const pointMode = fields.region.value === "point";
    const boxes = selectedBoxes();
    const padding = fields.padding_px.valueAsNumber;
    const validPadding = Number.isInteger(padding) && padding >= 0 && padding <= 32;
    const width = picture?.naturalWidth, height = picture?.naturalHeight;
    const validBoxes = boxes.length > 0 && boxes.every(box => removalBoxValid(box, width, height));
    $("#removal-manual", form).hidden = !boxMode;
    inputs.forEach(input => { input.disabled = !boxMode; });
    $("#removal-file", form).hidden = !maskMode;
    $("#removal-point", form).hidden = !pointMode;
    $("#removal-area-key", form).hidden = pointMode;
    $("#removal-point-key", form).hidden = !pointMode;
    $("#removal-point-key .padding", form).hidden = !validPadding || !padding;
    $("#removal-owned", form).hidden = boxes.length < 2;
    fields.mask_image.disabled = !maskMode;
    fields.mask_image.required = maskMode;
    overlay.style.cursor = maskMode ? "default" : "crosshair";
    overlay.setAttribute("aria-label", pointMode ? "点选人物或调整蒙版" : "拖动绘制移除区域");
    if (pointMode) {
      const valid = pointEditor.render(validPadding ? padding : null);
      submit.disabled = !inpaintReady || !picture || !valid || !validPadding || busy;
      return;
    }
    submit.disabled = !inpaintReady || busy || !picture || !validPadding || (maskMode ? !maskPixels : !validBoxes);
    canvas.hidden = !maskMode || !maskPixels || !validPadding;
    if (!canvas.hidden) paintRemovalMask(canvas, maskPixels, padding);
    const rect = ([x, y, right, bottom]) => `<rect x="${x}" y="${y}" width="${right - x}" height="${bottom - y}"/>`;
    const padded = validBoxes && validPadding ? boxes.map(([x, y, r, b]) =>
      [Math.max(0, x-padding), Math.max(0, y-padding), Math.min(width, r+padding), Math.min(height, b+padding)]) : [];
    overlay.innerHTML = validBoxes
      ? `<g class="removal-mask">${padded.map(rect).join("")}</g><g class="removal-edges">${boxes.map(rect).join("")}</g>` : "";
  }

  async function loadMask() {
    const version = ++maskVersion;
    maskPixels = null;
    formError("");
    paint();
    const file = fields.mask_image.files[0];
    if (!picture || !file || fields.region.value !== "mask") return;
    try {
      if (file.type !== "image/png") throw new Error("请选择 PNG 蒙版。");
      const binary = await readRemovalPixels(await asDataURL(validateUpload(file)), picture.naturalWidth, picture.naturalHeight);
      if (version !== maskVersion || !form.isConnected) return;
      if (!binary.includes(0) || !binary.includes(1)) throw new Error("蒙版须包含要移除和要保留的像素。");
      maskPixels = binary;
      paint();
    } catch (error) {
      if (version === maskVersion && form.isConnected) formError(error.name === "EncodingError" ? "图片无法读取。" : error.message);
    }
  }

  async function loadSource() {
    const version = ++sourceVersion;
    ++maskVersion;
    pointEditor.reset();
    picture = maskPixels = drag = null;
    savedObjects = [];
    fields.mask_image.value = "";
    $("#reload-removal", form).hidden = true;
    inputs.forEach(input => { input.value = ""; });
    syncUploadField(form);
    formError("");
    bounds.hidden = true;
    loader.hidden = false;
    $("#removal-size", form).textContent = "";
    const frame = fields.frame.value;
    fields.region.replaceChildren(new Option("绘制矩形", "box"), new Option("上传蒙版 PNG", "mask"));
    if (state.config.point_removal_model || reuseDraw) {
      fields.region.prepend(new Option(reuseDraw ? "调整上次选区" : "点选人物与投影", "point"));
      fields.region.value = reuseDraw || state.config.point_removal_available ? "point" : "box";
    }
    if (reuseDraw) fields.region.disabled = true;
    syncPadding();
    paint();
    if (frame === "upload" && !fields.source_image.files.length) {
      loader.textContent = "选择一张截图以框定移除区域。";
      return;
    }
    loader.textContent = "正在读取截图…";
    try {
      const image = new Image();
      image.src = frame === "upload" ? await asDataURL(validateUpload(fields.source_image.files[0]))
        : mediaUrl(frame === "after" ? c.after_url : c.before_url);
      await image.decode();
      if (version !== sourceVersion || !form.isConnected) return;
      const w = image.naturalWidth, ht = image.naturalHeight;
      if (w * ht > 16_000_000) throw new Error("图片最多 1600 万像素。");
      picture = image;
      if (reuseDraw) {
        const saved = await readRemovalPixels(mediaUrl(c.mask_url), w, ht);
        if (version !== sourceVersion || !form.isConnected) return;
        if (!saved.includes(1) || !saved.includes(0)) throw new Error("无法读取已保存的选区。");
        pointEditor.mask = new PointRemovalMask(w, ht, saved);
        pointEditor.tool = "add";
      }
      const candidate = value => ["vlm_estimate", "model_detection"].includes(value);
      if (frame === "after" && (c.has_object_reference ?? c.ground_truth) === true && !candidate(c.annotation_source)) {
        savedObjects = objectList(c).filter(object => object.id && !candidate(object.source) &&
          !candidate(object.bbox_source) && removalBoxValid(object.bbox_xyxy, w, ht));
        for (const object of savedObjects) {
          const option = new Option(`${object.category} · ${object.id}`, "id:" + object.id);
          option.dataset.i18nSkip = "";
          fields.region.add(option);
        }
        if (savedObjects.length && fields.region.value !== "point") fields.region.value = "id:" + savedObjects[0].id;
      }
      const previousImage = $("img", bounds);
      image.alt = "用于移除对象的输入画面";
      image.draggable = false;
      previousImage.replaceWith(image);
      overlay.setAttribute("viewBox", `0 0 ${w} ${ht}`);
      canvas.width = w;
      canvas.height = ht;
      inputs.forEach((input, i) => { input.max = i % 2 ? ht : w; });
      $("#removal-size", form).textContent = `${w} × ${ht} px`;
      loader.hidden = true;
      bounds.hidden = false;
      paint();
    } catch (error) {
      if (version === sourceVersion && form.isConnected) {
        formError(error.name === "EncodingError" ? "无法读取图片。" : error.message);
        loader.textContent = "请选择可解码的单帧截图。";
      }
    }
  }

  function point(event) {
    const b = overlay.getBoundingClientRect();
    const clamp = (n, max) => Math.max(0, Math.min(max, Math.round(n)));
    return [clamp((event.clientX - b.left) * picture.naturalWidth / b.width, picture.naturalWidth),
      clamp((event.clientY - b.top) * picture.naturalHeight / b.height, picture.naturalHeight)];
  }
  function dragTo(event) {
    draftChanged = true;
    const [x, y] = point(event), [a, b] = drag.start;
    fields.region.value = "box";
    [Math.min(a, x), Math.min(b, y), Math.max(a, x), Math.max(b, y)]
      .forEach((value, i) => { inputs[i].value = value; });
    paint();
  }
  overlay.onpointerdown = event => {
    if (busy || !picture || fields.region.value === "mask" || drag || event.button !== 0) return;
    if (fields.region.value === "point") { pointEditor.pointerDown(event); return; }
    drag = {id: event.pointerId, start: point(event)};
    overlay.setPointerCapture(event.pointerId);
    formError("");
  };
  overlay.onpointermove = event => {
    if (!busy && picture && fields.region.value === "point") pointEditor.pointerMove(event);
    if (drag?.id === event.pointerId) dragTo(event);
  };
  overlay.onpointerup = event => {
    if (pointEditor.pointerId === event.pointerId) {
      pointEditor.pointerMove(event);
      pointEditor.pointerId = null;
      return;
    }
    if (drag?.id !== event.pointerId) return;
    dragTo(event);
    drag = null;
  };
  overlay.onlostpointercapture = () => { drag = null; pointEditor.pointerId = null; };
  overlay.onpointerleave = () => { $(".removal-tip", overlay)?.setAttribute("visibility", "hidden"); };
  fields.frame.onchange = fields.source_image.onchange = loadSource;
  function syncPadding() {
    fields.padding_px.value = fields.region.value === "point" ? (pointEditor.userPadding ?? "0") : manualPadding;
  }
  fields.region.onchange = () => { pointEditor.reset(); drag = null; syncPadding(); loadMask(); };
  fields.mask_image.onchange = loadMask;
  fields.padding_px.oninput = () => {
    if (fields.region.value === "point") pointEditor.userPadding = fields.padding_px.value;
    else manualPadding = fields.padding_px.value;
    paint();
  };
  for (const input of inputs) input.oninput = paint;
  $("#reload-removal", form).onclick = async () => {
    try {
      await refresh();
      if (form.isConnected && dialog.open) editModal("remove", reuseDraw);
    } catch (error) { formError(error.message); }
  };
  loadSource();
}

function removalSourcePayload(form) {
  const fields = form.elements, frame = fields.frame.value;
  const payload = {frame};
  if (frame === "upload") payload.source_image = $("img", form).src;
  else {
    payload.case_id = form.dataset.caseId;
    payload[frame + "_sha256"] = form.dataset[frame + "Sha256"] || undefined;
    if (frame === "after") payload.annotation_revision = form.dataset.annotationRevision || null;
  }
  return payload;
}

async function submitRemovalEditor(form) {
  const fields = form.elements;
  const payload = {...removalSourcePayload(form), provider: "gemini", padding_px: fields.padding_px.valueAsNumber};
  const instruction = fields.instruction?.value.trim();
  if (instruction) payload.instruction = instruction;
  if (form.dataset.reuseDraw === "true") {
    payload.reuse_draw = true;
    payload.feather_px = Number(form.dataset.featherPx || 0);
    if (fields.match_boundary) payload.boundary_color_mode = fields.match_boundary.checked ? "source_match" : "model";
  }
  if (fields.context_mode && fields.context_mode.value !== "auto") payload.context_mode = fields.context_mode.value;
  if (fields.region.value.startsWith("id:")) payload.target_id = fields.region.value.slice(3);
  else if (fields.region.value === "point") Object.assign(payload, form.pointRemoval.payload());
  else if (fields.region.value === "mask") payload.mask_image = await asDataURL(validateUpload(fields.mask_image.files[0]));
  else payload.bbox_xyxy = [0, 1, 2, 3].map(i => fields["edge" + i].valueAsNumber);
  try {
    return await postModelEdit(form, "/api/edits/remove", payload);
  } catch (error) {
    if (error.status === 409) {
      $("#reload-removal", form).hidden = false;
      if (fields.region.value === "point") form.pointRemoval.reset();
    }
    if (error instanceof TypeError) throw new Error("无法连接本地工作台，请检查服务后重试。");
    throw error;
  }
}

function removalReport(c) {
  if (!c.removal || !c.pixel_checks) return "";
  const mask = mediaUrl(c.mask_url);
  const selection = mediaUrl(c.selection_url);
  const checks = c.pixel_checks;
  const rows = [c.removal.method === "restore_source" ? ["移除方式", "还原添加前的画面"] : ["修复模型", c.removal.model],
    ["蒙版像素", checks.allowed_pixels],
    ["已改变像素", checks.changed_pixels], ["蒙版外改变像素", checks.outside_changed_pixels]];
  if (Number.isInteger(c.removal.inference_calls)) rows.push(["本次修复出图次数", c.removal.inference_calls]);
  if (c.removal.context_mode) rows.push(["模型参考范围", c.removal.context_mode === "full" ? "整幅截图" : "局部放大与蒙版"]);
  return `<section class="intent-report"><div class="minor-title">移除校验</div>
    <dl class="meta-list">${rows.map(([label, value]) => `<dt>${label}</dt><dd>${h(value ?? "—")}</dd>`).join("")}</dl>
    ${mask ? `<a class="text-btn" href="${h(mask)}" download="removal-mask.png">${icon("download")}下载移除蒙版</a>` : ""}
    ${selection ? `<a class="text-btn" href="${h(selection)}" download="removal-selection.png">${icon("download")}下载扩展前的选区</a>` : ""}</section>`;
}
