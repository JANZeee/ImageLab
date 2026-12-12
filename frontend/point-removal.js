"use strict";

// Clicks select a pixel. Rectangle edges separately use half-open coordinates.
function removalPixelAt(event, bounds, width, height) {
  const rect = bounds.getBoundingClientRect();
  const pixel = (position, origin, span, count) =>
    Math.max(0, Math.min(count - 1, Math.floor((position - origin) * count / span)));
  return [pixel(event.clientX, rect.left, rect.width, width), pixel(event.clientY, rect.top, rect.height, height)];
}

async function readRemovalPixels(url, width, height) {
  const image = new Image();
  image.src = url;
  await image.decode();
  if (image.naturalWidth !== width || image.naturalHeight !== height)
    throw new Error("蒙版尺寸与输入图像不一致。");
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d", {willReadFrequently: true});
  ctx.drawImage(image, 0, 0);
  const {data} = ctx.getImageData(0, 0, width, height);
  const pixels = new Uint8Array(width * height);
  for (let i = 0; i < pixels.length; i++) {
    const j = 4 * i;
    const luma = (19595 * data[j] + 38470 * data[j+1] + 7471 * data[j+2] + 32768) >> 16;
    pixels[i] = luma * data[j+3] >= 128 * 255;
  }
  return pixels;
}

// The model mask stays immutable. Replaying source-space strokes restores it on undo
// and applies the user's adjustments to either the person or the person plus shadow.
class PointRemovalMask {
  constructor(width, height, subject, shadow) {
    this.width = width;
    this.height = height;
    this.base = subject.map((on, i) => on ? 1 : (shadow?.[i] ? 2 : 0));
    this.hasShadow = this.base.includes(2);
    this.includeShadow = this.hasShadow;
    this.strokes = [];
    this.rebuild();
  }

  rebuild() {
    this.pixels = this.base.map(value => value === 2 && !this.includeShadow ? 0 : value);
    this.count = this.pixels.reduce((n, value) => n + Number(value !== 0), 0);
    for (const stroke of this.strokes) {
      stroke.points.forEach((point, i) => this.segment(stroke, stroke.points[Math.max(0, i-1)], point));
    }
  }

  segment(stroke, from, to) {
    const [a, b] = from, [x, y] = to, radius = stroke.diameter / 2;
    const left = Math.max(0, Math.ceil(Math.min(a, x) - radius));
    const top = Math.max(0, Math.ceil(Math.min(b, y) - radius));
    const right = Math.min(this.width - 1, Math.floor(Math.max(a, x) + radius));
    const bottom = Math.min(this.height - 1, Math.floor(Math.max(b, y) + radius));
    const dx = x - a, dy = y - b, lengthSquared = dx * dx + dy * dy;
    for (let iy = top; iy <= bottom; iy++) {
      for (let ix = left; ix <= right; ix++) {
        const t = lengthSquared ? Math.max(0, Math.min(1, ((ix-a)*dx + (iy-b)*dy) / lengthSquared)) : 0;
        if ((ix - a - t*dx)**2 + (iy - b - t*dy)**2 > radius**2) continue;
        const i = iy * this.width + ix;
        const value = stroke.tool === "erase" ? 0 : (this.base[i] === 2 && this.includeShadow ? 2 : 1);
        this.count += Number(value !== 0) - Number(this.pixels[i] !== 0);
        this.pixels[i] = value;
      }
    }
    return [left, top, right + 1, bottom + 1];
  }

  startStroke(tool, diameter, point) {
    const stroke = {tool, diameter, points: [point]};
    this.strokes.push(stroke);
    return this.segment(stroke, point, point);
  }

  extendStroke(point) {
    const stroke = this.strokes.at(-1), last = stroke.points.at(-1);
    if (last[0] === point[0] && last[1] === point[1]) return null;
    stroke.points.push(point);
    return this.segment(stroke, last, point);
  }

  png() {
    const canvas = document.createElement("canvas");
    canvas.width = this.width;
    canvas.height = this.height;
    const ctx = canvas.getContext("2d");
    const image = ctx.createImageData(this.width, this.height);
    for (let i = 0; i < this.pixels.length; i++) {
      const j = 4 * i, value = this.pixels[i] ? 255 : 0;
      image.data[j] = image.data[j+1] = image.data[j+2] = value;
      image.data[j+3] = 255;
    }
    ctx.putImageData(image, 0, 0);
    return canvas.toDataURL("image/png");
  }
}

function pointRemovalControls() {
  return `<div id="removal-point" hidden>
    <p class="form-help" id="removal-point-status" role="status"></p>
    <div id="removal-adjust" hidden>
      <label class="check-option"><input type="checkbox" name="include_shadow" checked>包含投影</label>
      <div class="segmented removal-tools" role="group" aria-label="蒙版工具">
        <button type="button" class="mode active" data-mask-tool="pick" aria-pressed="true">点选人物</button>
        <button type="button" class="mode" data-mask-tool="add" aria-pressed="false">画笔添加</button>
        <button type="button" class="mode" data-mask-tool="erase" aria-pressed="false">画笔擦除</button>
      </div>
      <label class="removal-brush" hidden>画笔直径（原图 px）<input type="range" name="brush_size" min="1" max="100" value="9"><output>9</output></label>
      <div class="removal-history"><button type="button" class="text-btn" id="removal-undo">撤销一笔</button><button type="button" class="text-btn" id="removal-reset">重置画笔</button></div>
    </div>
  </div>`;
}

class PointRemovalEditor {
  constructor(form, overlay, canvas, getPicture, paint) {
    this.form = form;
    this.overlay = overlay;
    this.canvas = canvas;
    this.getPicture = getPicture;
    this.paint = paint;
    this.version = 0;
    this.reset();
    for (const button of $$("[data-mask-tool]", form))
      button.onclick = () => { this.tool = button.dataset.maskTool; paint(); };
    form.elements.include_shadow.onchange = () => {
      this.mask.includeShadow = form.elements.include_shadow.checked;
      this.mask.rebuild();
      paint();
    };
    form.elements.brush_size.oninput = () => {
      $(".removal-brush output", form).textContent = form.elements.brush_size.value;
    };
    $("#removal-undo", form).onclick = () => {
      this.mask.strokes.pop();
      this.mask.rebuild();
      paint();
    };
    $("#removal-reset", form).onclick = () => {
      this.mask.strokes.length = 0;
      this.mask.rebuild();
      paint();
    };
  }

  reset() {
    ++this.version;
    this.proposal = this.mask = this.pointerId = this.point = null;
    this.coarse = this.uncertainShadow = false;
    this.loading = false;
    this.tool = "pick";
  }

  async propose(point) {
    this.reset();
    const version = this.version, form = this.form, image = this.getPicture();
    const current = () => this.version === version && form.isConnected && dialog.open;
    this.loading = true;
    this.point = point;
    formError("");
    this.paint();
    try {
      const source = removalSourcePayload(form);
      const instruction = form.elements.instruction?.value.trim();
      if (instruction) source.instruction = instruction;
      const {proposal} = await post("/api/edits/remove/propose", {...source, point_xy: point});
      if (!current()) return;
      const sha = source[source.frame + "_sha256"];
      if (!proposal?.proposal_id || !proposal.source_sha256 || (sha && sha !== proposal.source_sha256) ||
          point.some((value, i) => value !== proposal.point_xy?.[i]) ||
          !["none", "proposed"].includes(proposal.shadow_status) ||
          !proposal.subject_mask?.startsWith("data:image/png;base64,") ||
          (proposal.shadow_status !== "none" && !proposal.shadow_mask?.startsWith("data:image/png;base64,")))
        throw new Error("点选蒙版与当前输入不匹配，请重新点选。");
      const {naturalWidth: w, naturalHeight: h} = image;
      const [subject, shadow] = await Promise.all([readRemovalPixels(proposal.subject_mask, w, h),
        proposal.shadow_status === "none" ? null : readRemovalPixels(proposal.shadow_mask, w, h)]);
      if (!current()) return;
      if (!subject[point[1] * w + point[0]] || !subject.includes(0))
        throw new Error("未选中人物，请在人物内部重新点选。");
      this.mask = new PointRemovalMask(w, h, subject, shadow);
      this.proposal = {point_xy: point, source_sha256: proposal.source_sha256, proposal_id: proposal.proposal_id};
      this.coarse = proposal.needs_manual_refinement === true;
      this.uncertainShadow = proposal.shadow_details?.decision && !["none", "clear"].includes(proposal.shadow_details.decision);
      if (this.coarse) this.tool = "erase";
      $("#reload-removal", form).hidden = true;
      const margin = proposal.recommended_padding_px;
      if (this.userPadding === undefined && Number.isInteger(margin) && margin >= 0 && margin <= 32)
        form.elements.padding_px.value = margin;
    } catch (error) {
      if (current()) {
        this.point = null;
        this.tool = "add";
        if (error.status === 409) $("#reload-removal", form).hidden = false;
        formError(error instanceof TypeError ? "无法连接本地工作台，请检查服务后重试。" :
          error.name === "EncodingError" ? "点选蒙版无法读取，请重新点选。" : error.message);
      }
    } finally {
      if (current()) { this.loading = false; this.paint(); }
    }
  }

  render(padding) {
    const {form, mask} = this, reusing = form.dataset?.reuseDraw === "true";
    const available = !reusing && state.config.point_removal_available;
    if (!available && this.tool === "pick") this.tool = "add";
    const status = this.loading ? "Gemini 正在分割点选人物和投影…" :
      reusing ? "画笔调整上次的最终蒙版。保存时复用原始生成图，无需再次调用模型。" :
      !available ? "配置 Gemini 密钥即可点选人物。也可用画笔绘制选区。" :
      !this.proposal ? "点选人物以请求 Gemini 预览，或直接用画笔绘制选区。" :
      this.coarse ? "仅有人物粗框。请用画笔校正边缘并核对投影后再移除。" :
      this.uncertainShadow ? "人物已选中。投影待人工核对，可用画笔补选。" :
      mask.hasShadow ? "检查人物与投影。可用画笔调整，或再次点选人物。" : "未找到明确投影。可用画笔补充选区，或再次点选人物。";
    const statusEl = $("#removal-point-status", form);
    if (statusEl.dataset.message !== status) { statusEl.dataset.message = status; statusEl.textContent = status; }
    $("#removal-adjust", form).hidden = !this.getPicture();
    form.elements.include_shadow.checked = Boolean(mask?.includeShadow);
    form.elements.include_shadow.disabled = !mask?.hasShadow;
    for (const button of $$("[data-mask-tool]", form)) {
      const active = button.dataset.maskTool === this.tool;
      button.disabled = button.dataset.maskTool === "pick" ? !available : this.loading;
      button.setAttribute("aria-pressed", String(active));
      button.classList.toggle("active", active);
    }
    $(".removal-brush", form).hidden = this.tool === "pick";
    $("#removal-undo", form).disabled = $("#removal-reset", form).disabled = !mask?.strokes.length;
    this.canvas.hidden = !mask || padding === null;
    if (!this.canvas.hidden) paintRemovalMask(this.canvas, mask.pixels, padding, true);
    this.overlay.innerHTML = (this.point
      ? `<circle class="removal-picked" cx="${this.point[0]+0.5}" cy="${this.point[1]+0.5}" r="2"/>` : "")
      + '<circle class="removal-tip" visibility="hidden"/>';
    return Boolean(mask && mask.count > 0 && mask.count < mask.pixels.length && !this.loading);
  }

  location(event) {
    const image = this.getPicture();
    return removalPixelAt(event, image, image.naturalWidth, image.naturalHeight);
  }

  pointerDown(event) {
    if (this.pointerId !== null) return;
    const point = this.location(event);
    if (this.tool === "pick") {
      if (state.config.point_removal_available) this.propose(point);
      return;
    }
    if (this.loading) return;
    if (!this.mask) {
      if (this.tool !== "add") return;
      const {naturalWidth: w, naturalHeight: h} = this.getPicture();
      this.mask = new PointRemovalMask(w, h, new Uint8Array(w * h));
      formError("");
      this.paint();
    }
    this.pointerId = event.pointerId;
    this.overlay.setPointerCapture(event.pointerId);
    const dirty = this.mask.startStroke(this.tool, Number(this.form.elements.brush_size.value), point);
    this.updateStroke(dirty);
  }

  updateStroke(dirty) {
    if (!dirty) return;
    const padding = this.form.elements.padding_px.valueAsNumber;
    if (!Number.isInteger(padding) || padding < 0 || padding > 32) return;
    paintRemovalMask(this.canvas, this.mask.pixels, padding, true, dirty);
    const inpaintReady = this.form.dataset?.reuseDraw === "true" || state.config.gemini_removal_available === true;
    this.form.querySelector("[type=submit]").disabled = !inpaintReady || !this.mask.count || this.mask.count === this.mask.pixels.length;
    $("#removal-undo", this.form).disabled = $("#removal-reset", this.form).disabled = false;
  }

  pointerMove(event) {
    if (!this.mask || this.tool === "pick") return;
    const point = this.location(event), tip = $(".removal-tip", this.overlay);
    if (tip) {
      tip.setAttribute("cx", point[0] + 0.5);
      tip.setAttribute("cy", point[1] + 0.5);
      tip.setAttribute("r", Number(this.form.elements.brush_size.value) / 2);
      tip.setAttribute("visibility", "visible");
    }
    if (event.pointerId === this.pointerId) this.updateStroke(this.mask.extendStroke(point));
  }

  payload() {
    if (!this.mask || !this.mask.count || this.mask.count === this.mask.pixels.length)
      throw new Error("请先确认有效的人物选区。");
    if (!this.proposal) return {mask_image: this.mask.png()};
    return {mask_image: this.mask.png(), point_selection: {...this.proposal,
      include_shadow: this.mask.includeShadow, adjusted: this.mask.strokes.length > 0}};
  }
}
