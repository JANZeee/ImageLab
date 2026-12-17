"use strict";

FrameI18n.add({
  "本地模型":"Local models",
  "模型管理器":"Model manager",
  "可用推理后端":"Available runtimes",
  "推理后端不可用":"No runtime available",
  "当前后端":"Current runtime",
  "尚未加载":"Not loaded",
  "模型就绪":"Ready",
  "文件异常":"Invalid files",
  "状态未知":"Unknown status",
  "默认模型":"Default model",
  "已注册模型":"Registered models",
  "安装缺失模型":"Install missing",
  "安装默认模型":"Install default",
  "重新安装":"Reinstall",
  "请检查外部模型路径":"Check external model path",
  "校验全部":"Verify all",
  "校验文件":"Verify files",
  "文件与自定义模型":"Files and custom models",
  "本地适配器":"Local adapter",
  "添加兼容模型":"Add compatible model",
  "仅使用可信来源的模型。输入和输出格式必须与此适配器一致。":
    "Use trusted models with the same input and output format as this adapter.",
  "显示名称":"Display name",
  "本机 ONNX 文件路径":"Local ONNX file path",
  "本机 PP-OCR 文件夹路径":"Local PP-OCR folder path",
  "目录需包含以下文件":"Required files in this folder",
  "SHA-256（可选）":"SHA-256 (optional)",
  "64 位十六进制校验值":"64 hexadecimal characters",
  "验证并启用":"Validate and activate",
  "导入离线模型包":"Import offline models",
  "本机 ZIP 文件路径":"Local ZIP file path",
  "导入模型包":"Import package",
  "粘贴本机绝对路径":"Paste an absolute local path",
  "只接受本机绝对路径。":"Enter an absolute path on this computer.",
  "请填写显示名称。":"Enter a display name.",
  "校验值须为 64 位十六进制字符。":"Use 64 hexadecimal characters for SHA-256.",
  "启用模型":"Activate",
  "移除模型":"Remove model",
  "确认移除这个未启用的自定义模型？":"Remove this inactive custom model?",
  "正在读取本地模型…":"Loading local models…",
  "正在处理模型…":"Updating local models…",
  "模型操作已完成。":"Model update complete.",
  "模型操作失败，请重试。":"Model update failed. Try again.",
  "本地模型配置已变化，请刷新后重试。":"Local models changed. Refresh and try again.",
  "请在自动标注中选择 OCR 引擎。":"Choose the OCR engine under Automatic annotations.",
  "模型输入名称不匹配。":"The model input names do not match the adapter.",
  "模型应只有一个图像输入。":"The model must have a single image input.",
  "需要兼容的 float32 NCHW 图像输入和动态尺寸。":"The adapter requires float32 NCHW input with compatible dynamic dimensions.",
  "模型输出应为有限的非空 float32 数组。":"Outputs must be nonempty float32 arrays with finite values.",
  "模型须直接输出概率。":"The model must output probabilities directly.",
  "OCR 字典需要每行一个非空符号。":"The OCR dictionary needs one nonempty symbol per line.",
  "PP-OCR 检测器须输出单通道热力图。":"The PP-OCR detector must output a single-channel heatmap.",
  "OCR 字典和识别模型不匹配。":"The OCR dictionary does not match the recognizer.",
  "CTC 输出需为归一化概率。":"The CTC output must contain normalized probabilities.",
  "需要 YOLOX COCO 的未解码输出 [1, 8400, 85]。":"Expected raw YOLOX COCO output [1, 8400, 85].",
  "深度图尺寸或远近变化无效。":"Invalid depth output dimensions or range.",
  "需要 MaskFormer COCO 133 类和空类，类别与掩膜查询数量须一致。":
    "Expected MaskFormer COCO with 133 classes plus background and matching class and mask query counts.",
}, [
  [/^([\w-]+) CPU 推理检查失败，请检查模型文件和运行环境。$/, "$1 CPU test failed. Check the model files and runtime."],
]);

const modelErrors = new Map([
  ["Choose a different model name.","名称已被使用，请换一个。"],
  ["Only inactive custom profiles can be removed.","只能移除未启用的自定义模型。"],
  ["Remove an unused profile before adding another.","已达到数量上限，请先移除一个未启用的模型。"],
  ["Profile unavailable. Check the model files.","模型不可用，请检查文件。"],
  ["Settings changed. Refresh Model Manager.","设置已变化，请刷新模型管理器。"],
  ["Model Manager is busy.","模型管理器正忙，请稍后重试。"],
  ["Use an absolute local path.","只接受本机绝对路径。"],
  ["Mapped network drives are not supported.","不支持映射的网络驱动器。"],
  ["Network shares are not supported.","不支持网络共享路径。"],
  ["A single .onnx file is required.","请选择一个 .onnx 文件。"],
  ["Select a model ZIP.","请选择 ZIP 格式的模型包。"],
  ["Check the model file names and sizes.","请检查模型文件名和大小。"],
  ["Model SHA-256 mismatch.","模型文件的 SHA-256 校验失败。"],
  ["Package SHA-256 mismatch.","模型包的 SHA-256 校验失败。"],
  ["Invalid model package or metadata.","模型包或元数据无效。"],
  ["Invalid ImageLab model package.","ImageLab 模型包无效。"],
  ["Unsupported model package.","不支持此模型包。"],
  ["Unexpected or missing package files.","模型包中的文件缺失或不符合要求。"],
  ["An external model path is configured. Register a separate profile instead.","已配置外部模型路径，请单独注册自定义模型。"],
]);
FrameI18n.add(Object.fromEntries([...modelErrors].map(([en, zh]) => [zh, en])));

function runtimeName(value) {
  return value.replaceAll("ExecutionProvider", "").replace(/\bDml\b/g, "DirectML (GPU)").replace(/\bCUDA\b/g, "CUDA (GPU)");
}

const localModelRoles = {people:"人物检测", ocr:"OCR", depth:"相对深度", segmentation:"语义分割"};

function modelSize(bytes) {
  if (!(bytes > 0)) return "—";
  const mib = bytes >= 1048576;
  return (bytes / (mib ? 1048576 : 1024)).toLocaleString("en-US", {maximumFractionDigits:1}) +
    (mib ? " MiB" : " KiB");
}

function modelStatus(status) {
  const text = {ready:"模型就绪", missing:"尚未安装", invalid:"文件异常"}[status] || "状态未知";
  return `<span class="api-status" data-verified="${status === "ready"}"><i aria-hidden="true"></i><span>${h(text)}</span></span>`;
}

function modelImportFields(id) {
  const ocr = id === "ocr", zip = id === "zip";
  const pathLabel = zip ? "本机 ZIP 文件路径" : ocr ? "本机 PP-OCR 文件夹路径" : "本机 ONNX 文件路径";
  const field = (key, label, extra = "") => `<label><span>${label}</span>
    <input class="input" type="text" autocomplete="off" spellcheck="false" data-field="${key}" ${extra}></label>`;
  return `<div class="model-import" data-import="${id}">
    ${zip ? "" : `<h4>添加兼容模型</h4>
      <p class="api-help">仅使用可信来源的模型。输入和输出格式必须与此适配器一致。</p>
      ${ocr ? `<p class="api-help"><span>目录需包含以下文件</span>
        <code>onnx/det_medium.onnx · onnx/ppocr_rec_batch_en.onnx · en_dict.txt</code></p>` : ""}
      ${field("name", "显示名称", 'maxlength="64" required')}`}
    ${field("path", pathLabel, 'placeholder="粘贴本机绝对路径" maxlength="2048" required')}
    ${ocr ? "" : field("sha256", "SHA-256（可选）", 'placeholder="64 位十六进制校验值"')}
    <button type="button" class="btn secondary" data-model-action="${zip ? "import" : "register"}">
      ${zip ? "导入模型包" : "验证并启用"}</button>
    <p role="alert" class="api-role-note" hidden></p>
  </div>`;
}

function localModelCard(row, backend) {
  const role = localModelRoles[row.id];
  const custom = row.profiles.filter(p => p.id !== "builtin");
  const variants = [{...row, id:"builtin"}, ...custom];
  const active = variants.find(p => p.id === row.active);
  const action = (type, title, extra = "") =>
    `<button type="button" class="btn secondary" data-model-action="${type}" ${extra}>${title}</button>`;
  const file = (entry, profile = false) => `<div class="model-file">
    <div class="model-row"><strong data-i18n-skip>${h(entry.name)}</strong>
      <small>${modelSize(entry.bytes)}</small>${modelStatus(entry.status)}
      ${profile && entry.id !== row.active ? action("remove", "移除模型", `data-profile="${h(entry.id)}"`) : ""}
    </div>${entry.sha256 ? `<code>SHA-256  ${h(entry.sha256)}</code>` : ""}
  </div>`;
  const install = row.status === "ready" ? "" : row.downloadable ?
    action("install",row.status === "invalid" ? "重新安装" : "安装默认模型") : '<small>请检查外部模型路径</small>';
  return `<section class="model-card" data-role="${row.id}">
    <div class="model-row">
      <h4 id="model-${row.id}">${role}</h4>${modelStatus(active?.status)}
      ${active?.status === "ready" ? `<small class="model-runtime"><span>当前后端</span>
        <b>${backend ? h(runtimeName(backend)) : "尚未加载"}</b></small>` : ""}
    </div>
    <div class="model-row">
      <select aria-labelledby="model-${row.id}" data-variant ${custom.length ? "" : "disabled"}>
        ${variants.map(p => `<option data-i18n-skip value="${h(p.id)}"${p.id === row.active ? " selected" : ""}
          ${p.status !== "ready" ? " disabled" : ""}>${h(p.name)}${p.version ? " · " + h(p.version) : ""} · ${modelSize(p.bytes)}</option>`).join("")}
      </select>
      ${action("select", "启用模型", "hidden")}${install}
    </div>
    <details data-details="${row.id}"><summary>文件与自定义模型</summary>
      <div class="model-row"><small><span>本地适配器</span> · <span data-i18n-skip>${h(row.adapter)}</span></small>
        ${action("verify","校验文件")}</div>
      <h4>默认模型</h4>
      ${row.files.map(entry => file(entry)).join("")}
      ${custom.length ? "<h4>已注册模型</h4>" : ""}
      ${custom.map(entry => file(entry, true)).join("")}
      ${modelImportFields(row.id)}
    </details>
  </section>`;
}

function localModelDashboard(snapshot) {
  const providers = snapshot.providers.map(p => h(runtimeName(p))).join(" · ");
  return `<div class="model-row">
    <h3>模型管理器</h3>
    ${snapshot.models.some(row => row.downloadable && row.status !== "ready") ?
      '<button type="button" class="btn lime" data-model-action="install">安装缺失模型</button>' : ""}
    <button type="button" class="btn secondary" data-model-action="verify">校验全部</button>
    <button type="button" class="text-btn" data-model-action="refresh">刷新</button>
  </div>
  <p class="api-help">${providers ? `<span>可用推理后端</span> · <b data-i18n-skip>${providers}</b>` : "推理后端不可用"}</p>
  <p class="api-help">请在自动标注中选择 OCR 引擎。</p>
  <details data-details="zip"><summary>导入离线模型包</summary>${modelImportFields("zip")}</details>
  ${snapshot.models.filter(row => Object.hasOwn(localModelRoles, row.id))
    .map(row => localModelCard(row, snapshot.effective[row.id])).join("")}`;
}

function modelImportRequest(id, fields) {
  const path = fields.path.trim().replace(/^"(.*)"$/, "$1");
  if (!/^(?:[a-zA-Z]:[\\/]|\/(?!\/))/.test(path) || path.length > 2048 || /[\x00-\x1F]/.test(path))
    throw new Error("只接受本机绝对路径。");
  const request = id === "zip" ? {action:"import", path} : {action:"register", role:id, path, name:fields.name.trim()};
  if (id !== "zip" && (!request.name || request.name.length > 64)) throw new Error("请填写显示名称。");
  if (id !== "ocr" && fields.sha256?.trim()) {
    request.sha256 = fields.sha256.trim().toLowerCase();
    if (!/^[a-f0-9]{64}$/.test(request.sha256)) throw new Error("校验值须为 64 位十六进制字符。");
  }
  return request;
}

function bindLocalModels(panel, onChange, setDirty, dashboard = localModelDashboard, onStatus) {
  let snapshot, pending = false, poll, submitted;
  const here = () => panel.isConnected && dialog.open;
  const find = selector => $(selector, panel);
  panel.innerHTML = '<fieldset></fieldset><div class="api-feedback" role="status" aria-live="polite" hidden></div>';
  const content = find("fieldset"), message = find(".api-feedback");
  function feedback(text, type = "", job = null) {
    message.setAttribute("role", type === "error" ? "alert" : "status");
    message.dataset.type = type;
    message.hidden = !text;
    message.textContent = modelErrors.get(text) || text;
    if (job?.total > 0) {
      const bar = document.createElement("progress");
      bar.max = job.total;
      bar.value = job.done;
      message.append(bar, Math.floor(bar.position * 100) + "%");
    }
  }
  function inputs(group) {
    return Object.fromEntries($$("[data-field]", group).map(el => [el.dataset.field, el.value]));
  }
  function render(next, clear) {
    const drafts = {};
    for (const group of $$("[data-import]", panel)) {
      if (clear !== group.dataset.import) drafts[group.dataset.import] = inputs(group);
    }
    const open = new Set($$("details[open]", panel).map(el => el.dataset.details));
    content.innerHTML = dashboard(next);
    for (const details of $$("details", panel)) details.open = open.has(details.dataset.details);
    for (const group of $$("[data-import]", panel)) {
      const values = drafts[group.dataset.import];
      if (values) for (const field of $$("[data-field]", group)) field.value = values[field.dataset.field];
    }
    panel.oninput();
  }
  async function load(payload) {
    if (pending || !here()) return;
    clearTimeout(poll);
    pending = true;
    content.disabled = true;
    onStatus?.(snapshot, true);
    panel.setAttribute("aria-busy","true");
    if (payload) submitted = payload;
    if (!snapshot) feedback("正在读取本地模型…");
    else if (payload) feedback("正在处理模型…");
    try {
      const body = payload ? {...payload, revision:snapshot.revision} : undefined;
      const next = await requestApiSettings("/local-models", body);
      if (!here()) return;
      const job = next.job;
      if (job?.state === "running") {
        if (!snapshot) render(next);
        snapshot = next;
        feedback("正在处理模型…", "", job);
        poll = setTimeout(() => load(), 1000);
        return;
      }
      const changed = submitted || snapshot?.job?.state === "running" ||
        (snapshot && snapshot.revision !== next.revision);
      const failed = job?.state === "failed";
      const clear = failed ? null : submitted?.action === "import" ? "zip" :
        submitted?.action === "register" ? submitted.role : null;
      render(next, clear);
      snapshot = next;
      submitted = null;
      if (failed) feedback(job.error || "模型操作失败，请重试。", "error");
      else if (changed) feedback("模型操作已完成。", "success");
      else feedback("");
      if (changed) onChange();
    } catch (error) {
      if (!here()) return;
      submitted = null;
      feedback(error.status === 409 ? "本地模型配置已变化，请刷新后重试。" : error.message, "error");
      if (!snapshot) content.innerHTML = '<button class="btn secondary" type="button" data-model-action="refresh">刷新</button>';
    } finally {
      pending = false;
      if (here()) {
        content.disabled = snapshot?.job?.state === "running" && message.dataset.type !== "error";
        panel.setAttribute("aria-busy", String(content.disabled));
        onStatus?.(snapshot, content.disabled);
      }
    }
  }
  panel.oninput = () => setDirty($$("[data-field]", panel).some(el => !!el.value.trim()));
  panel.onchange = event => {
    const select = event.target.closest("[data-variant]");
    if (!select) return;
    const card = select.closest("[data-role]");
    const row = snapshot.models.find(row => row.id === card.dataset.role);
    $('[data-model-action="select"]', card).hidden = select.value === row.active;
  };
  panel.onclick = event => {
    const button = event.target.closest("[data-model-action]");
    if (!button || content.disabled || pending) return;
    const action = button.dataset.modelAction;
    if (action === "refresh") return load();
    const card = button.closest("[data-role]"), role = card?.dataset.role || "all";
    if (action === "remove") {
      if (window.confirm(FrameI18n.t("确认移除这个未启用的自定义模型？")))
        return load({action, role, profile:button.dataset.profile});
    } else if (action === "select") {
      return load({action, role, profile:$("[data-variant]", card).value});
    } else if (action === "register" || action === "import") {
      const group = button.closest("[data-import]"), alert = $('[role="alert"]', group);
      alert.hidden = true;
      try {
        return load(modelImportRequest(group.dataset.import, inputs(group)));
      } catch (error) {
        alert.hidden = false;
        alert.textContent = error.message;
      }
    } else if (action === "install" || action === "verify") return load({action, role});
  };
  return active => {
    panel.hidden = !active;
    if (active && (!snapshot || snapshot.job?.state !== "running")) return load();
  };
}
