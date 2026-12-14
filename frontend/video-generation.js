"use strict";

let videoPollTimer;

// Update only the task list when a background clip finishes so an open image
// editor, its unsaved input and an unrelated video player stay untouched.
function videoBusy(task) {
  return task.video?.status === "running" ||
    ["queued","analyzing","exporting","cancelling"].includes(task.video?.annotations?.status);
}

function watchVideoTasks() {
  clearTimeout(videoPollTimer);
  const pending = state.tasks.filter(videoBusy);
  if (!pending.length) return;
  videoPollTimer = setTimeout(async () => {
    let redraw = false, changed = false;
    for (const task of pending) {
      if (!state.tasks.includes(task)) continue;
      const visible = () => state.route === "workspace" && state.taskId === task.id;
      try {
        const {task:next} = await api("/api/tasks/" + task.id);
        if (!state.tasks.includes(task)) continue;
        if (visible() && $("#video-notice") && task.video.status === "running") $("#video-notice").textContent = "";
        if (!next.video || next.video.status === "running") continue;
        if (task.video.status === "ready") {
          const before = task.video.annotations?.status;
          task.video = next.video;
          if (visible()) renderVideoAnnotations(task);
          if (before !== task.video.annotations?.status) changed = true;
          continue;
        }
        rememberTask(next);
        changed = true;
        if (visible()) redraw = true;
      } catch (err) {
        if (visible() && $("#video-notice")) $("#video-notice").textContent = err.message;
      }
    }
    if (redraw) return render();
    if (changed) $("#task-list").innerHTML = taskSidebarView(state.tasks, state.route === "workspace" ? state.taskId : null);
    watchVideoTasks();
  }, 2500);
}

function videoModal(taskId, previous = null) {
  const config = state.config.video_generation;
  if (!config?.selective_analysis) {
    modal("生成视频", '<p class="form-help">请重启本地工作台，启用按需视频分析。</p>');
    return;
  }
  if (!config.available) {
    modal("生成视频", `<p class="form-help">请先在设置中连接 Google Gemini。</p>
      ${btn("打开 API 与模型设置", "api-settings", "lime")}`);
    return;
  }
  const options = config.durations.map(n => `<option value="${n}" ${n === (previous?.seconds || 5) ? "selected" : ""}>${n} s</option>`).join("");
  modal("生成视频", `<form id="video-generator" data-task-id="${h(taskId)}">
    <div class="video-meta">${icon("video")}<strong>Gemini Omni 1.2 Flash</strong><span>16:9　·　720p</span></div>
    <label>视频描述<textarea class="input" required maxlength="2000" rows="4" name="prompt" placeholder="描述场景、人物动作和镜头变化…">${h(previous?.prompt || "")}</textarea></label>
    <label class="video-source">
      <input type="file" name="source_image" accept="image/png,image/jpeg,image/webp" aria-label="选择参考图">
      <span class="video-ref">${icon("upload")}</span>
      <span><strong>添加参考图（可选）</strong><small>PNG、JPEG 或 WebP，最大 8 MiB</small></span>
    </label>
    <button class="text-btn" type="button" id="remove-video-source" hidden>移除参考图</button>
    <div class="video-options">
      <label>项目名称（可选）<input name="title" class="input" maxlength="160" placeholder="留空使用创建时间" value="${h(previous?.title || "")}"></label>
      <label>视频时长<select name="seconds">${options}</select></label>
    </div>
    <p class="form-help">生成将调用 Gemini API，按服务商费率计费。</p>
    <p class="form-help">默认仅生成视频。完成后可选择需要的逐帧分析项目。</p>
    ${formEnd("生成视频")}</form>`);
  const form = $("#video-generator"), file = form.elements.source_image;
  const remove = $("#remove-video-source"), art = $(".video-ref", form);
  const submit = $('button[type=submit]', form);
  const sync = () => {submit.disabled = !form.elements.prompt.value.trim() || busy;};
  form.elements.prompt.oninput = sync;
  let preview;
  const reset = () => {
    if (preview) URL.revokeObjectURL(preview);
    preview = null;
    art.innerHTML = icon("upload");
    remove.hidden = true;
  };
  file.onchange = () => {
    formError("");
    reset();
    if (!file.files.length) return;
    try {
      preview = URL.createObjectURL(validateUpload(file.files[0]));
      const img = new Image();
      img.alt = "";
      img.src = preview;
      art.replaceChildren(img);
      remove.hidden = false;
    } catch (err) { file.value = ""; formError(err.message); }
  };
  remove.onclick = () => {file.value = ""; reset();};
  dialog.addEventListener("close", reset, {once:true});
  sync();
  form.elements.prompt.focus();
}

async function submitVideo(form) {
  const f = form.elements, file = f.source_image.files[0];
  const data = {task_id:form.dataset.taskId, prompt:f.prompt.value.trim(), title:f.title.value.trim(),
    seconds:Number(f.seconds.value)};
  if (file) data.source_image = await asDataURL(validateUpload(file));
  const {task} = await post("/api/videos", data);
  rememberTask(task);
  if (form.isConnected && dialog.open) {
    draftChanged = false;
    dialog.close();
    showWorkspaceSelection(task.id, null);
  }
}

function renderVideoTask(body, task) {
  const v = task.video;
  const ready = v.status === "ready", failed = v.status === "failed";
  const url = packUrl(`/api/videos/${task.id}/clip.mp4`);
  body.innerHTML = `<section class="video-workspace">
    <div class="video-meta">${icon("video")}<strong>Gemini Omni 1.2 Flash</strong>
      <span>720p　·　${v.seconds} s</span>
      ${ready ? `<button type="button" class="btn secondary" id="video-frame" title="提取单帧将新建图片任务并自动标注，可能产生 API 费用。" disabled>${icon("scene")}<span>提取当前帧</span></button>
        <a class="btn lime" download="${h(task.id)}.mp4" href="${h(url)}">${icon("download")}<span>下载 MP4</span></a>` : ""}</div>
    ${ready ? `<video id="generated-clip" src="${h(url)}" controls playsinline preload="auto"></video>`
      : `<div class="video-pending" role="status">${failed ? icon("video") : '<div class="video-spinner"></div>'}
        <h2>${failed ? "视频未生成" : "正在生成视频"}</h2>
        <p>${failed ? h(v.error) : "可以切换任务，生成完成后从左侧任务列表查看。"}</p></div>`}
    ${ready ? '<div id="video-analysis" aria-live="polite"></div>' : ""}
    <p class="form-help" id="video-notice" role="status">${ready ? "提取单帧将新建图片任务并自动标注，可能产生 API 费用。" : ""}</p>
    <div class="video-actions">
      <div><small>视频描述</small><p data-i18n-skip>${h(v.prompt)}</p></div>
      ${failed ? '<button type="button" class="btn secondary" id="video-retry">新建视频任务</button>' : ""}
    </div>
  </section>`;
  const notice = $("#video-notice");
  if (ready) {
    const video = $("#generated-clip"), capture = $("#video-frame");
    video.onloadeddata = () => {capture.disabled = false;};
    if (video.readyState >= 2) capture.disabled = false;
    renderVideoAnnotations(task);
    video.onerror = () => {notice.textContent = "播放失败，请下载视频后查看。";};
    capture.onclick = async () => {
      capture.disabled = true;
      video.pause();
      notice.textContent = "正在保存当前帧并启动自动标注…";
      try {
        const canvas = document.createElement("canvas");
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;
        canvas.getContext("2d").drawImage(video, 0, 0);
        const image = canvas.toDataURL("image/png");
        const name = task.title.slice(0,130) + " · " + video.currentTime.toFixed(2) + "s";
        const draft = await post("/api/tasks", {request_id:crypto.randomUUID(),title:name});
        const result = await post("/api/screenshots", {task_id:draft.task.id,title:name,source_image:image});
        rememberTask(result.task);
        if (!state.cases.some(c=>c.id===result.case.id)) state.cases.push(result.case);
        if (capture.isConnected) showWorkspaceSelection(result.task.id, result.case.id);
      } catch (error) { notice.textContent = error.message; }
      finally {capture.disabled = false;}
    };
  } else if (failed) {
    $("#video-retry").onclick = async () => {
      await beginTask("new-task");
      if (getTask()?.status === "draft") videoModal(state.taskId,v);
    };
  }
}
