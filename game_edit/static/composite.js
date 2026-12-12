"use strict";

function compositeAssetFile(input) {
  const file = validateUpload(input.files[0]);
  if (file.type !== "image/png")
    throw new Error("请选择带透明背景的 PNG 素材。");
  return file;
}

function openCompositeEditor(c, tabs, options, syncUploadField) {
  modal(
    "编辑样本",
    `${tabs}<form id="composite-editor">${options}
      <div class="field-row"><label>透明素材<input class="input" type="file" name="asset_image" accept="image/png" required></label>
      <label>对象类别<input class="input" name="category" maxlength="80" placeholder="例如 vehicle" required></label></div>
      <label>放置方式<select name="placement_mode"><option value="coordinates">画面点选与坐标</option><option value="intent">位置指令</option></select></label>
      <label data-placement-intent hidden>位置指令<input class="input" name="instruction" maxlength="240" placeholder="把上传的车辆素材放在右侧" disabled></label>
      <div class="hud-preview"><div class="hud-surface"><canvas aria-label="素材位置预览，点选画面设置素材图层左上角"></canvas></div>
      <span class="note" aria-live="polite"></span></div>
      <div class="field-row three"><label>横坐标 X<input class="input" type="number" name="x" step="1" min="0" required></label>
      <label>纵坐标 Y<input class="input" type="number" name="y" step="1" min="0" required></label>
      <label>图层宽度（px）<input class="input" type="number" name="width" step="1" min="1" required></label></div>
      ${formEnd("保存合成样本")}</form>`,
  );
  const form = $("#composite-editor");
  const fields = form.elements;
  const canvas = $("canvas", form);
  const note = $(".note", form);
  const submit = $("[type=submit]", form);
  let scene,
    sprite,
    version = 0,
    planVersion = 0,
    planTimer,
    previewPlan = null;

  function updatePlan() {
    const current = ++planVersion;
    clearTimeout(planTimer);
    previewPlan = null;
    const useIntent = fields.placement_mode.value === "intent";
    form.querySelector("[data-placement-intent]").hidden = !useIntent;
    fields.instruction.disabled = !useIntent;
    fields.instruction.required = useIntent;
    fields.x.readOnly = fields.y.readOnly = useIntent;
    paint();
    if (!useIntent || !scene || !sprite || !fields.instruction.value.trim() || !fields.category.value.trim()) return;
    planTimer = setTimeout(async () => {
      try {
        const {plan} = await post("/api/edits/composite/plan", {
          instruction: fields.instruction.value, category: fields.category.value,
          width: fields.width.valueAsNumber, canvas_size: [scene.naturalWidth, scene.naturalHeight],
          asset_size: [sprite.naturalWidth, sprite.naturalHeight],
        });
        if (current !== planVersion || !form.isConnected) return;
        previewPlan = plan;
        fields.x.value = plan.x;
        fields.y.value = plan.y;
        paint();
      } catch (err) {
        if (current === planVersion && form.isConnected) note.textContent = err.message;
      }
    }, 180);
  }

  function paint() {
    submit.disabled = true;
    if (!scene) return;
    const ctx = canvas.getContext("2d");
    ctx.setTransform(
      canvas.width / scene.naturalWidth,
      0,
      0,
      canvas.height / scene.naturalHeight,
      0,
      0,
    );
    ctx.clearRect(0, 0, scene.naturalWidth, scene.naturalHeight);
    ctx.drawImage(scene, 0, 0);
    if (!sprite) {
      note.textContent = "选择透明 PNG 素材后，可点击画面设置位置。";
      return;
    }
    const useIntent = fields.placement_mode.value === "intent";
    if (useIntent && !previewPlan) {
      note.textContent = "填写类别和位置指令后，查看素材放置预览。";
      return;
    }
    const x = fields.x.valueAsNumber,
      y = fields.y.valueAsNumber,
      width = fields.width.valueAsNumber;
    const height = Math.max(
      1,
      Math.round((sprite.naturalHeight * width) / sprite.naturalWidth),
    );
    fields.x.max = Math.max(0, scene.naturalWidth - width);
    fields.y.max = Math.max(0, scene.naturalHeight - height);
    if (
      ![x, y, width].every(Number.isInteger) ||
      width < 1 ||
      x < 0 ||
      y < 0 ||
      x + width > scene.naturalWidth ||
      y + height > scene.naturalHeight
    ) {
      note.textContent = "请调整位置和宽度，将整个素材图层放在画面内。";
      return;
    }
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(sprite, x, y, width, height);
    note.textContent = useIntent ? `图层左上角 (${x}, ${y}) · ${width} × ${height} 像素。边缘留白最多为画布的 5%。`
      : `${width} × ${height} 像素 · 点击画面设置素材图层左上角。`;
    submit.disabled = false;
  }

  async function loadImage(url) {
    const image = new Image();
    image.src = url;
    await image.decode();
    if (image.naturalWidth * image.naturalHeight > 16_000_000)
      throw new Error("每张图片最多 1600 万像素。");
    return image;
  }

  async function load() {
    const request = ++version;
    ++planVersion;
    clearTimeout(planTimer);
    previewPlan = null;
    scene = sprite = null;
    submit.disabled = true;
    canvas.hidden = true;
    formError("");
    syncUploadField(form);
    try {
      const upload = fields.frame.value === "upload";
      if (upload && !fields.source_image.files[0]) {
        note.textContent = "请选择背景截图。";
        return;
      }
      const sceneUrl = upload
        ? await asDataURL(validateUpload(fields.source_image.files[0]))
        : mediaUrl(
            fields.frame.value === "before" ? c.before_url : c.after_url,
          );
      const asset = fields.asset_image.files[0];
      const [background, foreground] = await Promise.all([
        loadImage(sceneUrl),
        asset
          ? asDataURL(compositeAssetFile(fields.asset_image)).then(loadImage)
          : null,
      ]);
      if (request !== version || !form.isConnected) return;
      scene = background;
      sprite = foreground;
      const scale = Math.min(
        1,
        1100 / Math.max(scene.naturalWidth, scene.naturalHeight),
      );
      canvas.width = Math.max(1, Math.round(scene.naturalWidth * scale));
      canvas.height = Math.max(1, Math.round(scene.naturalHeight * scale));
      canvas.hidden = false;
      if (sprite) {
        const maxWidth = Math.min(
          scene.naturalWidth,
          Math.floor(
            ((2 * scene.naturalHeight + 1) * sprite.naturalWidth - 1) /
              (2 * sprite.naturalHeight),
          ),
        );
        if (maxWidth < 1) throw new Error("此素材比例无法放入当前截图。");
        const width = Math.min(maxWidth, sprite.naturalWidth);
        fields.width.max = maxWidth;
        fields.width.value = width;
        fields.x.value = Math.floor((scene.naturalWidth - width) / 2);
        const height = Math.max(
          1,
          Math.round((sprite.naturalHeight * width) / sprite.naturalWidth),
        );
        fields.y.value = Math.floor((scene.naturalHeight - height) / 2);
      }
      updatePlan();
    } catch (err) {
      if (request === version && form.isConnected) {
        note.textContent = "请检查所选图片。";
        formError(err.message || "图片无法读取。");
      }
    }
  }

  canvas.onpointerdown = (event) => {
    if (fields.placement_mode.value === "intent") return;
    if (!scene || !sprite || !Number.isInteger(fields.width.valueAsNumber))
      return;
    const rect = canvas.getBoundingClientRect();
    fields.x.value = Math.max(
      0,
      Math.min(
        Number(fields.x.max),
        Math.round(
          ((event.clientX - rect.left) * scene.naturalWidth) / rect.width,
        ),
      ),
    );
    fields.y.value = Math.max(
      0,
      Math.min(
        Number(fields.y.max),
        Math.round(
          ((event.clientY - rect.top) * scene.naturalHeight) / rect.height,
        ),
      ),
    );
    paint();
  };
  for (const input of [fields.frame, fields.source_image, fields.asset_image])
    input.onchange = load;
  for (const input of [fields.x, fields.y]) input.oninput = paint;
  for (const input of [fields.width, fields.instruction, fields.category]) input.oninput = updatePlan;
  fields.placement_mode.onchange = updatePlan;
  load();
}

async function submitCompositeEditor(form, active) {
  const fields = form.elements;
  const payload = {
    frame: fields.frame.value,
    category: fields.category.value,
    asset_image: await asDataURL(compositeAssetFile(fields.asset_image)),
    width: fields.width.valueAsNumber,
    placement_mode: fields.placement_mode.value,
  };
  if (payload.placement_mode === "intent") payload.instruction = fields.instruction.value;
  else {
    payload.x = fields.x.valueAsNumber;
    payload.y = fields.y.valueAsNumber;
  }
  if (payload.frame === "upload")
    payload.source_image = await asDataURL(
      validateUpload(fields.source_image.files[0]),
    );
  else payload.case_id = active.id;
  return post("/api/edits/composite", payload);
}
