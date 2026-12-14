"use strict";

function taskStartView() {
  const sources = [
    {action: "task-upload", glyph: "upload", title: "上传图像", hint: "PNG · JPG · WebP", preview: "upload"},
    {action: "task-generate", glyph: "scene", title: "生成图像", hint: "从文字描述或参考图开始", preview: "generate"},
    {action: "task-video", glyph: "video", title: "生成视频", hint: "输入描述，可添加参考图", preview: "video"},
  ];
  const cards = sources.map(({action, glyph, title, hint, preview}) =>
    `<button class="task-source-card" type="button" data-act="${action}">
      <span aria-hidden="true" class="task-card-art art-${preview}">
        <span class="task-image-frame">
          <img src="/static/task-${preview}.webp" alt="" width="720" height="382" draggable="false">
          <span class="art-overlay"></span>
        </span>
      </span>
      <span class="task-card-body">
        <span class="task-source-glyph">${icon(glyph)}</span>
        <span class="task-card-copy"><strong>${title}</strong><small>${hint}</small></span>
        <span class="task-card-arrow">${icon("arrow")}</span>
      </span>
    </button>`).join("");
  return `<section class="task-welcome" aria-labelledby="task-welcome-title">
    <div class="task-welcome-head">
      <span class="task-welcome-glyph" aria-hidden="true">${icon("layers")}</span>
      <h1 id="task-welcome-title">开始新任务</h1>
      <p>上传或生成图像，也可以从文字或参考图生成短视频。</p>
    </div>
    <div class="task-source-grid" role="group" aria-label="选择开始方式">${cards}</div>
  </section>`;
}

function taskSidebarView(tasks, activeId) {
  if (!tasks.length) return '<p class="sidebar-empty">暂无任务</p>';
  return tasks.map(task => {
    const active = task.id === activeId;
    const draft = task.status === "draft";
    const title = task.title || "未命名任务";
    const updated = fmtDate(task.updated_at);
    const skipTranslation = task.title ? " data-i18n-skip" : "";
    return `<button class="task-link${active ? " is-current" : ""}" type="button"
      data-act="select-task" data-task-id="${h(task.id)}" ${active ? 'aria-current="page"' : ""}>
      <span class="task-link-icon">${icon(task.video ? "video" : draft ? "file" : "layers")}</span>
      <span class="task-link-info">
        <span class="task-link-copy"${skipTranslation} title="${h(title)}">${h(title)}</span>
        ${updated !== "—" ? `<time class="task-link-time" datetime="${h(task.updated_at)}">${h(updated)}</time>` : ""}
      </span>
      ${task.video?.status === "running" ? '<small class="task-draft">生成中</small>' : ""}
      ${["queued","analyzing","exporting","cancelling"].includes(task.video?.annotations?.status) ? '<small class="task-draft">标注中</small>' : ""}
      ${draft ? '<small class="task-draft">草稿</small>' : ""}
    </button>`;
  }).join("");
}

function taskVersionsView(task, cases, activeId) {
  if (!task || !task.case_ids.length) return "";
  const records = new Map(cases.map(record => [record.id, record]));
  const versions = new Map(task.case_ids.map((id, i) => [id, `V${String(i + 1).padStart(2, "0")}`]));
  const cards = task.case_ids.map(id => {
    const record = records.get(id);
    if (!record) return "";
    const active = id === activeId;
    const parent = versions.get(record.parent_case_id);
    return `<button type="button" class="task-version${active ? " is-current" : ""}" data-act="task-version" data-case-id="${h(id)}"
      ${active ? 'aria-current="step"' : ""}>
      <img src="${h(mediaUrl(record.after_url))}" loading="lazy" alt="">
      <span class="task-version-copy">
        <span class="version-label"><b>${versions.get(id)}</b>${parent ? `<span>来自</span><code>${parent}</code>` : '<span>源图</span>'}</span>
        <span class="version-title"${sourceText(record)} title="${h(record.title)}">${h(record.title)}</span>
      </span>
    </button>`;
  }).join("");
  return `<section class="task-revisions" aria-label="版本记录">
    <div class="task-revisions-head">${icon("layers")}<h2>版本记录</h2><span>${task.case_ids.length}</span></div>
    <div class="task-revision-row">${cards}</div></section>`;
}
