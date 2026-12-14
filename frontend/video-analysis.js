"use strict";

function renderVideoAnnotations(task) {
  const panel = $("#video-analysis");
  if (!panel || getTask()?.id !== task.id) return;
  const v = task.video, a = v.annotations || {status:"idle"};
  const base = "/api/videos/" + task.id + "/";
  const src = file => packUrl(base + file);
  const button = label => `<button type="button" id="video-annotate" class="btn secondary">${label}</button>`;
  if (videoBusy(task)) {
    const stages = {queued:"等待标注",analyzing:"正在逐帧标注",exporting:"正在合成四宫格并打包"};
    panel.innerHTML = `<div class="video-analysis-row"><strong>${stages[a.status]}</strong>
      <progress aria-label="标注进度" ${a.total ? `value="${a.done}" max="${a.total}"` : ""}></progress>
      <span>${a.total ? `${a.done} / ${a.total}` : ""}</span></div>
      <small>人物检测、OCR、相对深度和语义分割在本地运行。请保持工作台服务开启。</small>`;
    return;
  }
  if (a.status === "ready") {
    const stat = (name,value) => `<span>${name}</span> <b>${value}</b>`;
    panel.innerHTML = `<div class="video-analysis-row">
      <div class="video-switch" role="group" aria-label="视频预览">
        <button type="button" aria-pressed="true" data-preview="clip.mp4">原视频</button>
        <button type="button" aria-pressed="false" data-preview="preview.mp4">四宫格</button>
      </div>
      <a class="btn secondary" href="${h(src("preview.mp4"))}" download="${task.id}-preview.mp4">${icon("download")}<span>下载四宫格</span></a>
      <a class="btn lime" href="${h(src("annotations.zip"))}" download="${task.id}-annotations.zip">${icon("download")}<span>导出标注包</span>
        <b>${(a.sizes["annotations.zip"]/1048576).toFixed(1)} MiB</b></a>
    </div>
    <div class="video-stats">${stat("总帧数",a.frames)} ${stat("人物框",a.people)}
      ${stat("人物轨迹",a.tracks)} ${stat("OCR 文本框",a.ocr)}
      ${stat("含稳定读数的帧",a.ocr_frames+" / "+a.frames)}</div>
    <small>压缩包包含两段视频、逐帧原图、人物与 OCR 标签、深度数组、语义和实例分割图。待复核候选单独列出。</small>
    ${a.ocr_missing ? `<div class="video-analysis-row"><span>部分帧的 OCR 不可用，请检查 Windows OCR 语言包。</span>${button("重新标注")}</div>` : ""}`;
    const video = $("#generated-clip"), capture = $("#video-frame");
    for (const control of panel.querySelectorAll("[data-preview]")) {
      control.onclick = () => {
        if (control.getAttribute("aria-pressed") === "true") return;
        const playing = !video.paused, time = video.currentTime;
        for (const option of panel.querySelectorAll("[data-preview]"))
          option.setAttribute("aria-pressed", String(control === option));
        const grid = control.dataset.preview === "preview.mp4";
        capture.hidden = grid;
        capture.disabled = true;
        $("#video-notice").textContent = grid ? "四宫格展示原视频、动态标注、相对深度和语义分割。" :
          "提取的画面会作为新图像任务打开，自动运行标注。";
        video.onloadedmetadata = () => {
          video.currentTime = Math.min(time, video.duration);
          if (playing) video.play().catch(()=>{});
        };
        video.src = src(control.dataset.preview);
      };
    }
  } else {
    const idle = a.status === "idle";
    panel.innerHTML = `<div class="video-analysis-row"><span>${idle ? "这段视频尚未自动标注。" :
      "标注中断或失败，原视频已保留。请检查本地模型和磁盘空间。"}</span>
      ${button(idle ? "标注整段视频" : "继续标注")}</div>`;
  }
  const start = $("#video-annotate");
  if (start) start.onclick = async () => {
    start.disabled = true;
    try {
      const {task:updated} = await post("/api/videos/annotate", {task_id:task.id, sha256:v.sha256});
      if (!state.tasks.includes(task)) return;
      task.video = updated.video;
      if (start.isConnected) renderVideoAnnotations(task);
      $("#task-list").innerHTML = taskSidebarView(state.tasks, state.route === "workspace" ? state.taskId : null);
      watchVideoTasks();
    } catch (error) {
      if (start.isConnected) {$("#video-notice").textContent = error.message; start.disabled = false;}
    }
  };
}
