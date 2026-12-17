"use strict";

const videoFeatureNames = {
  people:"人物框与轨迹", ocr:"OCR 文字框", depth:"相对深度图", segmentation:"语义与实例分割",
};
const videoFeatureKeys = Object.keys(videoFeatureNames);

function videoFeatures(receipt) {
  // A v1 result had every layer. An idle clip has no implicit selection.
  return Array.isArray(receipt.features)
    ? videoFeatureKeys.filter(key => receipt.features.includes(key))
    : receipt.status === "ready" ? videoFeatureKeys : [];
}

function videoFeatureSummary(features) {
  return features.map(key => `<span>${videoFeatureNames[key]}</span>`).join(" · ");
}

function videoPicker(receipt, current, saved) {
  if (!state.config.video_generation?.selective_analysis)
    return '<small>请重启本地工作台，启用按需视频分析。</small>';
  const choices = videoFeatureKeys.map(key => `<label>
    <input type="checkbox" data-video-feature value="${key}" ${current.includes(key) ? "checked" : ""}>
    <span>${videoFeatureNames[key]}</span></label>`).join("");
  const cached = saved.map((features,i) => `<button type="button" data-saved-analysis="${i}">
    ${videoFeatureSummary(features)}</button>`).join("");
  return `<details data-video-picker ${receipt.status === "ready" && !receipt.ocr_missing ? "" : "open"}>
    <summary>${receipt.status === "ready" ? "调整分析项目" : "逐帧分析（可选）"}</summary>
    <div class="video-feature-list" role="group" aria-label="逐帧分析（可选）">
      ${choices}
      <button type="button" class="text-btn" data-video-all>全选项目</button>
    </div>
    ${cached ? `<div class="video-saved"><span>已保存的组合</span>${cached}</div>` : ""}
    <div class="video-analysis-row">
      <small>本地逐帧计算较耗时，首次使用可能下载模型。仅处理勾选项。</small>
      <button type="button" id="video-annotate" class="btn lime" disabled>开始分析</button>
    </div>
    <small role="alert" hidden></small>
  </details>`;
}

function videoResult(receipt, features, taskId, src) {
  const stat = (name,value) => `<span>${name}</span> <b>${value}</b>`;
  const people = features.includes("people"), ocr = features.includes("ocr");
  const panels = (people || ocr) && features.includes("depth") && features.includes("segmentation");
  return `<div class="video-analysis-row">
    <div class="video-switch" role="group" aria-label="视频预览">
      <button type="button" aria-pressed="true" data-preview="clip.mp4">原视频</button>
      <button type="button" aria-pressed="false" data-preview="preview.mp4">${panels ? "四宫格" : "分析预览"}</button>
    </div>
    <a class="btn secondary" href="${h(src("preview.mp4"))}" download="${h(taskId)}-preview.mp4">${icon("download")}<span>下载预览</span></a>
    <a class="btn lime" href="${h(src("annotations.zip"))}" download="${h(taskId)}-annotations.zip">${icon("download")}<span>导出标注包</span>
      <b>${(receipt.sizes["annotations.zip"]/1048576).toFixed(1)} MiB</b></a>
  </div>
  <div class="video-stats">${stat("总帧数",receipt.frames)}
    ${people ? stat("人物框",receipt.people) + stat("人物轨迹",receipt.tracks) : ""}
    ${ocr ? stat("OCR 文本框",receipt.ocr) + stat("含稳定读数的帧",receipt.ocr_frames+" / "+receipt.frames) : ""}
    ${videoFeatureSummary(features.filter(key => key === "depth" || key === "segmentation"))}
  </div>
  <small>压缩包包含原视频、分析预览、逐帧原图及所选数据。</small>
  ${ocr && receipt.ocr_missing ? '<small role="alert">部分帧的 OCR 不可用。请在本地模型中安装并验证 PP-OCR。Windows 用户也可检查 OCR 语言包。</small>' : ""}`;
}

function bindVideoPreview(panel, src) {
  const video = $("#generated-clip"), capture = $("#video-frame");
  const controls = panel.querySelectorAll("[data-preview]");
  const select = control => {
    if (!control || control.getAttribute("aria-pressed") === "true") return;
    const playing = !video.paused, time = video.currentTime;
    for (const option of controls) option.setAttribute("aria-pressed", String(control === option));
    const preview = control.dataset.preview === "preview.mp4";
    capture.hidden = preview;
    capture.disabled = true;
    $("#video-notice").textContent = preview ? "切回原视频即可提取单帧。" :
      "提取单帧将新建图片任务并自动标注，可能产生 API 费用。";
    video.onloadedmetadata = () => {
      video.currentTime = Math.min(time, video.duration);
      if (playing) video.play().catch(()=>{});
    };
    video.src = src(control.dataset.preview);
  };
  for (const control of controls) control.onclick = () => select(control);
  return () => select(controls[0]);
}

function renderVideoAnnotations(task) {
  const panel = $("#video-analysis");
  if (!panel || getTask()?.id !== task.id) return;
  const v = task.video, a = v.annotations || {status:"idle"};
  const src = file => packUrl("/api/videos/" + task.id + "/" + file);
  const current = videoFeatures(a);
  if (videoBusy(task)) {
    const stages = {cancelling:"正在取消",queued:"等待标注",analyzing:"正在逐帧标注",exporting:"正在合成预览并打包"};
    panel.innerHTML = `<div class="video-analysis-row"><strong>${stages[a.status]}</strong>
      <progress aria-label="标注进度" ${a.total ? `value="${a.done}" max="${a.total}"` : ""}></progress>
      <span>${a.total ? `${a.done} / ${a.total}` : ""}</span></div>
      <small>${videoFeatureSummary(current)}</small>
      <small>正在本地处理，请保持工作台服务开启。</small>`;
    return;
  }
  const saved = (a.cached_features || []).map(features => videoFeatures({features})).filter(list => list.length);
  const ready = a.status === "ready";
  panel.innerHTML = (ready ? videoResult(a, current, task.id, src)
    : a.status === "idle" ? "" : a.status === "cancelled" ? '<small role="status">已取消分析，原视频和已完成的帧已保留。</small>' : '<small role="alert">标注中断或失败，原视频已保留。请检查本地模型和磁盘空间。</small>') +
    videoPicker(a, current, saved);
  const showOriginal = bindVideoPreview(panel, src);
  const picker = panel.querySelector("[data-video-picker]");
  if (!picker) return;
  const boxes = [...picker.querySelectorAll("[data-video-feature]")];
  const start = picker.querySelector("#video-annotate");
  const all = picker.querySelector("[data-video-all]");
  const error = picker.querySelector("[role=alert]");
  const presets = picker.querySelectorAll("[data-saved-analysis]");
  const selected = () => boxes.filter(box=>box.checked).map(box=>box.value);
  function sync() {
    const features = selected();
    const same = features.join() === current.join();
    const cached = saved.some(items => items.join() === features.join());
    const complete = ready && same && !a.ocr_missing;
    all.textContent = features.length === boxes.length ? "清空选择" : "全选项目";
    start.disabled = !features.length || complete;
    start.textContent = complete ? "已是当前结果" : cached ? "打开已保存结果" :
      same && features.length ? "继续分析" : "开始分析";
    error.hidden = true;
  }
  picker.onchange = sync;
  all.onclick = () => {
    const check = selected().length < boxes.length;
    for (const box of boxes) box.checked = check;
    sync();
  };
  for (const preset of presets) preset.onclick = () => {
    for (const box of boxes) box.checked = saved[preset.dataset.savedAnalysis].includes(box.value);
    sync();
  };
  sync();
  start.onclick = async () => {
    const features = selected();
    if (start.disabled || !features.length) return;
    const controls = [start, all, ...presets, ...boxes];
    for (const control of controls) control.disabled = true;
    error.hidden = true;
    showOriginal();
    try {
      const {task:updated} = await post("/api/videos/annotate", {task_id:task.id, sha256:v.sha256, features});
      if (!state.tasks.includes(task)) return;
      task.video = updated.video;
      if (start.isConnected) renderVideoAnnotations(task);
      $("#task-list").innerHTML = taskSidebarView(state.tasks, state.route === "workspace" ? state.taskId : null);
      watchVideoTasks();
    } catch (err) {
      if (!start.isConnected) return;
      for (const control of controls) control.disabled = false;
      error.textContent = err.message;
      error.hidden = false;
    }
  };
}
