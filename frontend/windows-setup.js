"use strict";

FrameI18n.add({
  "设置向导":"Setup guide",
  "设置 ImageLab":"Set up ImageLab",
  "环境检查":"System check",
  "API 连接":"API connection",
  "配置概览":"Summary",
  "检查 Windows 运行环境":"Check your Windows environment",
  "检查在本机完成，不会下载模型或发送图片。":"These checks run locally. No downloads or image uploads.",
  "正在检查运行环境…":"Checking your system…",
  "工作区与设置":"Workspace and settings",
  "可读写":"Writable",
  "请检查数据目录的写入权限":"Check write access to your data folder",
  "视频编解码":"Video encoding and decoding",
  "内置 FFmpeg":"Bundled FFmpeg",
  "外部 FFmpeg":"External FFmpeg",
  "请重新解压完整的 Windows 包":"Extract the entire Windows package again",
  "视频测试超时，请重试":"Video test timed out. Try again",
  "本地推理":"Local inference",
  "模型存储空间":"Model storage",
  "无法读取可用空间":"Could not check disk space",
  "可用空间":"Free",
  "还需下载":"To download",
  "请先释放磁盘空间":"Free up disk space before installing",
  "重新检查":"Check again",
  "安装自动标注模型":"Install models for automatic annotation",
  "只下载缺失或损坏的文件，并校验 SHA-256。已有模型和自定义选择会保留。":
    "Only missing or damaged files are downloaded and checked against SHA-256. Your model selections are preserved.",
  "下载并校验":"Download and verify",
  "全部模型已就绪":"All models are ready",
  "稍后安装":"Install later",
  "连接云端服务（可选）":"Connect a provider (optional)",
  "本地分析可以跳过。生成或编辑图片需要图像模型。测试成功后自动保存，服务商可能收取少量费用。":
    "Skip this for local analysis. Generating or editing images requires an image model. A successful test saves your connection. The provider may charge for the test.",
  "连接已验证并保存。":"Connection verified and saved.",
  "暂不连接":"Skip connection",
  "检查结果":"Check results",
  "已通过":"Passed",
  "待处理":"Needs attention",
  "尚未验证":"Not verified",
  "已验证视觉模型":"Vision verified",
  "已验证视觉模型，可选图像模型":"Vision verified, image models listed",
  "可随时在左下角的「API 与模型设置」中重新打开向导、配置模型或补做检查。":
    "Reopen this guide, manage models or repeat checks in API & model settings at the bottom left.",
  "进入工作台":"Open workbench",
  "稍后设置":"Set up later",
  "退出向导":"Exit setup",
  "测试并保存":"Test and save",
  "重新测试":"Test again",
  "继续设置":"Continue setup",
  "上一步":"Back",
  "下一步":"Next",
  "设置状态未保存，请重试。":"Setup status could not be saved. Try again.",
});

async function maybeOpenWindowsSetup() {
  try {
    const status = await api("/api/setup", {cache:"no-store"}, false);
    if (status.auto_show && !dialog.open && !busy) openWindowsSetup();
  } catch { /* Setup is optional. Users can reopen it from Settings. */ }
}

function setupRow(name, detail, good, info = "") {
  return `<div class="setup-row"><div><strong>${h(name)}</strong>${info ? `<small data-i18n-skip>${h(info)}</small>` : ""}</div>
    <span class="setup-value" data-ok="${!!good}">${detail}</span></div>`;
}

function setupCheckRow(check) {
  const name = {workspace:"工作区与设置",ffmpeg:"视频编解码",inference:"本地推理",disk:"模型存储空间"}[check.id];
  let detail;
  if (check.id === "disk") {
    detail = check.free_bytes == null ? "无法读取可用空间" :
      `<span>可用空间</span> ${modelSize(check.free_bytes)} · <span>还需下载</span> ${check.required_bytes ? modelSize(check.required_bytes) : "0 MiB"}`;
    if (check.detail === "insufficient") detail += "<br><span>请先释放磁盘空间</span>";
  } else if (!check.ok) {
    detail = check.id === "workspace" ? "请检查数据目录的写入权限" :
      check.detail === "timeout" ? "视频测试超时，请重试" : "请重新解压完整的 Windows 包";
  } else if (check.id === "ffmpeg") detail = check.bundled ? "内置 FFmpeg" : "外部 FFmpeg";
  else if (check.id === "inference") detail = h(check.providers.map(runtimeName).join(" · "));
  else detail = "可读写";
  return setupRow(name, detail, check.ok);
}

function setupModelInfo(snapshot) {
  const rows = (snapshot?.models || []).map(row => {
    const active = row.active === "builtin" ? row : row.profiles.find(item => item.id === row.active);
    return {id:row.id, name:active?.name || row.name, ready:active?.status === "ready",
      bytes:row.status !== "ready" && row.downloadable ? row.bytes : 0};
  });
  const ready = rows.filter(row => row.ready).length;
  return {rows, ready, complete:ready > 0 && ready === rows.length,
    bytes:rows.reduce((n, row) => n + row.bytes, 0)};
}

function setupModelDashboard(snapshot) {
  const info = setupModelInfo(snapshot);
  const rows = info.rows.map(row => setupRow(localModelRoles[row.id],
    row.ready ? "模型就绪" : row.bytes ? modelSize(row.bytes) : "请检查外部模型路径", row.ready, row.name));
  return `<div class="setup-list">${rows.join("")}</div><div class="setup-model-actions">
    ${info.complete ? '<strong>全部模型已就绪</strong>' : info.bytes ?
      `<button class="btn lime" type="button" data-model-action="install">${icon("download")}<span>下载并校验</span> · ${modelSize(info.bytes)}</button>` : ""}
    <button type="button" class="text-btn" data-model-action="refresh">刷新</button></div>
    <details data-details="zip"><summary>导入离线模型包</summary>${modelImportFields("zip")}</details>`;
}

async function setupCheckRequest(active) {
  // A just-closed wizard may still own the local codec test. Never retry a write.
  for (let attempt = 0; active(); attempt++) {
    try {
      return await api("/api/setup/check", {cache:"no-store"}, false);
    } catch (error) {
      if (error.status !== 409 || attempt >= 5) throw error;
      await new Promise(resolve => setTimeout(resolve, 250 * (attempt+1)));
    }
  }
}

function openWindowsSetup() {
  const stages = ["环境检查", "本地模型", "API 连接", "配置概览"];
  modal("设置 ImageLab", `<div id="windows-setup">
    <ol class="setup-steps">${stages.map((name, i) => `<li><b>${i+1}</b><span>${name}</span></li>`).join("")}</ol>
    <div id="setup-body"></div>
    <p class="form-error" role="alert" id="setup-error" hidden></p>
    <div class="setup-actions">
      <button type="button" class="text-btn" id="setup-skip">稍后设置</button>
      <button type="button" class="btn secondary" id="setup-prev">上一步</button>
      <button type="button" class="btn lime" id="setup-next">下一步</button>
    </div></div>`);
  const body = $("#setup-body"), next = $("#setup-next"), prev = $("#setup-prev");
  const skip = $("#setup-skip"), error = $("#setup-error");
  const here = () => dialog.open && body.isConnected;
  const setDirty = dirty => { draftChanged = dirty; };
  let step = 0, environment, models, connection, waiting = false;
  function update(pending = false) {
    waiting = pending;
    prev.hidden = step === 0;
    prev.disabled = next.disabled = waiting;
    skip.hidden = step === 3;
    skip.disabled = busy;
    skip.textContent = step === 0 ? "稍后设置" : "退出向导";
    const postpone = step === 1 && !models?.complete || step === 2 && !connection?.verified;
    next.classList.toggle("lime", !postpone);
    next.classList.toggle("secondary", postpone);
    next.textContent = step === 3 ? "进入工作台" : step === 0 && !environment?.ok ? "继续设置" :
      postpone ? (step === 1 ? "稍后安装" : "暂不连接") : "下一步";
  }
  function heading(title, intro = "") {
    return `<h3 tabindex="-1">${title}</h3>${intro ? `<p class="setup-intro">${intro}</p>` : ""}`;
  }
  async function check() {
    update(true);
    body.innerHTML = heading("检查 Windows 运行环境", "检查在本机完成，不会下载模型或发送图片。") +
      '<div id="setup-checks" role="status">正在检查运行环境…</div>';
    const panel = $("#setup-checks");
    environment = null;
    try {
      const result = await setupCheckRequest(() => here() && panel.isConnected);
      if (!result || !here() || !panel.isConnected) return;
      environment = result;
      panel.innerHTML = `<div class="setup-list">${result.checks.map(setupCheckRow).join("")}</div>`;
    } catch (e) {
      if (!here() || !panel.isConnected) return;
      panel.textContent = e.message;
    }
    const retry = document.createElement("button");
    retry.type = "button";
    retry.className = "text-btn";
    retry.textContent = "重新检查";
    retry.onclick = check;
    panel.append(retry);
    update();
  }
  function show(index) {
    step = index;
    setDirty(false);
    error.hidden = true;
    $$(".setup-steps li", dialog).forEach((node, i) => {
      if (step === i) node.setAttribute("aria-current", "step");
      else node.removeAttribute("aria-current");
    });
    update();
    if (step === 0) check();
    if (step === 1) {
      body.innerHTML = heading("安装自动标注模型", "只下载缺失或损坏的文件，并校验 SHA-256。已有模型和自定义选择会保留。") +
        '<section id="api-models"></section>';
      bindLocalModels($("#api-models"), () => {}, setDirty, setupModelDashboard, (snapshot, pending) => {
        models = snapshot ? setupModelInfo(snapshot) : null;
        update(pending);
      })(true);
    }
    if (step === 2) {
      body.innerHTML = heading("连接云端服务（可选）", "本地分析可以跳过。生成或编辑图片需要图像模型。测试成功后自动保存，服务商可能收取少量费用。") +
        '<div id="setup-connection"></div>';
      bindApiConnection($("#setup-connection"), setDirty, (snapshot, pending) => {
        connection = {verified:snapshot.models.vision.length > 0, image:snapshot.models.image.length > 0};
        update(pending);
      });
    }
    if (step === 3) {
      const apiStatus = !connection?.verified ? "尚未验证" : connection.image ? "已验证视觉模型，可选图像模型" : "已验证视觉模型";
      body.innerHTML = heading("检查结果") + `<div class="setup-list">
        ${setupRow(stages[0], environment?.ok ? "已通过" : "待处理", environment?.ok)}
        ${setupRow(stages[1], models ? models.ready + " / " + models.rows.length : "待处理", models?.complete)}
        ${setupRow(stages[2], apiStatus, connection?.verified)}
        </div><p class="setup-intro">可随时在左下角的「API 与模型设置」中重新打开向导、配置模型或补做检查。</p>`;
    }
    dialog.scrollTop = 0;
    $("h3", body).focus({preventScroll:true});
  }
  async function finish(action) {
    busy = true;
    update(true);
    try {
      await api("/api/setup", {method:"POST", cache:"no-store", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({action})}, false);
      if (here()) {
        setDirty(false);
        dialog.close();
      }
    } catch {
      if (here()) {
        error.textContent = "设置状态未保存，请重试。";
        error.hidden = false;
      }
    } finally {
      busy = false;
      if (here()) update();
    }
  }
  skip.onclick = () => { if (!busy && mayDiscardDraft()) finish("skip"); };
  prev.onclick = () => { if (!waiting && !busy && mayDiscardDraft()) show(step-1); };
  next.onclick = () => {
    if (waiting || busy || !mayDiscardDraft()) return;
    if (step === 3) finish("complete");
    else show(step+1);
  };
  show(0);
}
