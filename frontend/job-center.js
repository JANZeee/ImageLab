"use strict";

FrameI18n.add({
  "任务中心":"Task center", "正在取消":"Cancelling", "任务已取消。":"Task cancelled.",
  "转到任务中心":"View in task center", "数据完整性":"Data integrity",
  "任务结果暂时无法确认。请先到任务中心核对，避免重复提交。":"Check the task center before submitting again. The result could not be confirmed.",
  "任务已取消，可在任务中心继续。":"Task cancelled. Resume it from the task center.",
  "未能确认模型调用结果。请先核对服务商记录，避免重复计费。":"The model response is unknown. Check provider records before resubmitting to avoid duplicate charges.",
  "未能完成此步骤，请在任务中心查看。":"Step incomplete. Check the task center.",
  "成图已保存。可在任务中心继续后续步骤，无需重新绘图。":"Image saved. Resume the remaining steps in the task center.",
  "图像处理未完成，请在任务中心查看。":"Image processing incomplete. Check the task center.",
  "此任务正在创建首张图像，请在任务中心查看。":"The first image is already in progress. Check the task center.",
  "此请求编号已用于不同的任务参数。":"These options differ from the original request. Check the task center first.",
  "来源图像已变化，请刷新后重试。":"The source image has changed. Refresh and try again.",
  "标注已取消":"Annotations cancelled", "已取消分析，原视频和已完成的帧已保留。":"Analysis cancelled. The clip and completed frames are saved.",
});

// One group per immutable image version or clip. A failed step is never hidden
// by a sibling that completed successfully.
const jobGroups = (rows, search = "") => {
  const groups = new Map();
  for (const row of rows) {
    // Several edits can run from the same task before their output IDs exist.
    const key = row.case_id || (row.lane.startsWith("video_") && row.task_id) || row.id;
    if (!groups.has(key)) groups.set(key, {key, rows:[], updated:row.updated});
    const group = groups.get(key);
    group.rows.push(row);
    group.updated = Math.max(group.updated, row.updated);
  }
  const ranking = ["running", "cancelling", "queued", "failed", "partial", "needs_review", "superseded", "cancelled", "ready"];
  const order = ["image_import","image_generation","image_edit","annotations","perception","digits","video_generation","video_analysis"];
  const items = [];
  for (const group of groups.values()) {
    const {rows} = group;
    const query = search.trim().toLowerCase();
    if (query && ![group.key, rows[0].title, rows[0].task_id].some(v=>v?.toLowerCase().includes(query))) continue;
    rows.sort((a,b)=>order.indexOf(a.lane)-order.indexOf(b.lane));
    group.integrity = rows.find(row=>row.integrity)?.integrity;
    const dataState = {review:"needs_review",failed:"failed"}[group.integrity] || "ready";
    const rank = Math.min(ranking.indexOf(dataState), ...rows.map(row=>ranking.indexOf(row.state)));
    group.state = ranking[rank];
    group.filter = rank <= 2 ? "active" : rank <= 6 ? "attention" : rank === 7 ? "cancelled" : "done";
    items.push(group);
  }
  return items.sort((a,b)=>Number(b.filter==="active")-Number(a.filter==="active") || b.updated-a.updated);
};

const jobLabels = {
  render:["图像导入、生成与编辑","image import, generation & editing"],
  image_generation:["图像生成","Image generation"], image_edit:["图像编辑","Image edit"], image_import:["图像导入","Image import"],
  preparing:["准备输入","Preparing input"], drawing:["处理画面","Rendering"], checking:["校验成图","Checking image"],
  saving:["保存图像","Saving image"], publishing:["启动标注","Starting annotations"],
  uncertain_result:["结果未知，先核对服务商记录，避免重复计费","Result unknown. Check provider records before resubmitting."],
  checkpoint:["从已保存的结果继续","Resume from saved output"],
  preflight_failed:["输入或配置检查失败","Check input and settings"],
  annotations:["图像标注","Image labels"], perception:["深度与分割","Depth & masks"], digits:["数字复核","Digit review"],
  video_analysis:["视频分析","Video analysis"], video_generation:["视频生成","Video generation"],
  ready:["已完成","Completed"], running:["运行中","Running"], queued:["排队中","Queued"], cancelling:["正在取消","Cancelling"],
  failed:["失败","Failed"], cancelled:["已取消","Cancelled"], partial:["部分完成","Partial"], superseded:["版本失效","Outdated"],
  needs_review:["待复核","Review needed"], starting:["正在准备","Preparing"], generation:["等待生成结果","Waiting for result"],
  hud:["HUD 字段","HUD fields"], ocr:["OCR 文字","OCR text"], people:["人物检测","People"], vehicles:["车辆检测","Vehicles"],
  discovery:["发现可标注内容","Discovering labels"],
  labels:["保存标签","Saving labels"], layout:["分析布局","Reading layout"], depth:["深度估计","Depth"], segmentation:["分割","Segmentation"],
  review:["复核实例","Reviewing instances"], bundle:["打包","Packaging"], locate:["定位数字","Locating digits"], verify:["验证读数","Checking values"],
  analyzing:["逐帧分析","Analyzing frames"], exporting:["合成与导出","Rendering export"],
  paused:["队列已暂停","Queue paused"], dependency:["等待上游标注","Waiting for labels"], interrupted:["上次运行中断","Interrupted"],
  busy:["等待同一版本","Waiting for this version"], cpu_busy:["CPU 负载较高","High CPU load"], low_memory:["可用内存不足","Low available RAM"],
  low_vram:["可用显存不足","Low available VRAM"], capacity:["等待并发名额","Waiting for a slot"], heavy_capacity:["等待计算资源","Waiting for compute"],
  low_disk:["磁盘空间不足，新任务等待中","Low disk space, new work on hold"], disk_unavailable:["无法读取可用空间","Disk space unavailable"],
  worker_down:["有工作线程已停止","Worker offline"], worker_stalled:["有步骤长时间无进度","No recent progress"], worker_recovering:["工作线程恢复中","Worker recovering"],
  resource_busy:["等待调度","Waiting for scheduler"], hud_changed:["HUD 已变化，需重建","HUD changed, rebuild needed"],
  source_unavailable:["暂时无法读取原图","Source unavailable"], pack_unavailable:["等待数据包","Waiting for pack"],
  storage_unavailable:["存储暂不可用","Storage unavailable"], image_changed:["原图已更改","Source changed"],
  recovery_available:["可恢复查询，无需重新生成","Resume polling without resubmitting"], no_recovery:["请核对远端记录","Check provider records"],
  ocr_missing:["OCR 未完成","OCR incomplete"], analysis_failed:["分析失败，缓存已保留","Analysis failed, cache retained"],
  step_failed:["此步骤未完成","Step incomplete"], result_incomplete:["部分结果不可用","Some outputs unavailable"],
};

const jobText = (zh,en) => FrameI18n.locale === "en" ? en : zh;
const jobName = key => Object.hasOwn(jobLabels,key) ? jobText(...jobLabels[key]) : "";
const jobFilters = {all:["全部","All"], active:["进行中","Active"], attention:["需处理","Attention"], done:["已完成","Completed"], cancelled:["已取消","Cancelled"]};

// Only final image writes are submitted to the durable queue. Layout planning,
// mask previews and review reads keep their original request semantics.
function isImageJob(path) {
  return /^\/api\/(?:generations|screenshots|pairs|edits\/(?:gemini|remove|hud|hud-glyphs|composite|intent(?:\/gemini)?)|layouts\/[0-9a-f]{32}\/render)$/.test(path);
}

const unconfirmedImage = "任务结果暂时无法确认。请先到任务中心核对，避免重复提交。";
async function pollImageJob(id, progress, signal) {
  let failures = 0;
  while (!signal.aborted) {
    let row;
    try {
      row = await api("/api/jobs/images/" + id, {cache:"no-store", signal});
      failures = 0;
    } catch (error) {
      if (signal.aborted) break;
      if ((error.status && error.status < 500) || ++failures > 3) throw new Error(unconfirmedImage);
    }
    if (signal.aborted) break;
    if (row) {
      if (["ready","needs_review"].includes(row.state) && row.result?.case?.id) return row.result;
      if (row.state === "cancelled") throw new Error("任务已取消，可在任务中心继续。");
      if (row.reason === "uncertain_result") {
        throw new Error("未能确认模型调用结果。请先核对服务商记录，避免重复计费。");
      }
      if (["failed","needs_review"].includes(row.state)) {
        const error = new Error(row.error || "未能完成此步骤，请在任务中心查看。");
        error.status = row.status;
        error.code = row.code;
        throw error;
      }
      if (!["queued","running","cancelling"].includes(row.state)) throw new Error(unconfirmedImage);
      progress(row);
    }
    // Only retry status reads. A failed POST or an unknown provider result must
    // never cause a second draw from this page.
    await new Promise(done => {
      const finish = () => {
        clearTimeout(timer);
        signal.removeEventListener("abort",finish);
        done();
      };
      const timer = setTimeout(finish, failures ? 1000 * failures : 850);
      signal.addEventListener("abort",finish,{once:true});
    });
  }
  throw new Error(unconfirmedImage);
}

async function postImageJob(path, options) {
  const header = dialog.open && busy && $(".dialog-head", dialog);
  const composer = !header && path === "/api/edits/gemini" && $("#task-composer .model-progress");
  options.headers["X-ImageLab-Queue"] = "1";
  let receipt;
  try {
    receipt = await api(path, options);
  } catch (error) {
    if (!error.status) throw new Error(unconfirmedImage);
    throw error;
  }
  if (receipt.case?.id) return receipt; // Older synchronous workbench.
  const token = /^render:([0-9a-f]{32})$/.exec(receipt.job_id)?.[1];
  if (!token) throw new Error(unconfirmedImage);
  const controller = new AbortController();
  let strip;
  if (header?.isConnected && dialog.open) {
    strip = document.createElement("div");
    strip.className = "jc-wait";
    strip.innerHTML = `<span role="status"></span><button class="jc-transfer" type="button">${icon("queue")}转到任务中心</button>`;
    header.append(strip);
    $("button", strip).onclick = () => {
      // Close only this submission and stop waiting. The server owns the task.
      controller.abort();
      draftChanged = false;
      dialog.close();
      navigate("jobs");
    };
  }
  const status = strip ? $("span",strip) : composer && $('[role="status"]',composer);
  const progress = row => {
    if (status) status.textContent = jobName(row.reason) ||
      (row.state==="running" && jobName(row.stage)) || jobName(row.state);
  };
  progress(receipt);
  try {
    return await pollImageJob(token, progress, controller.signal);
  } finally {
    strip?.remove();
  }
}

function jobResources(stats) {
  const t = jobText;
  const memory = (label, total, free) => {
    const known = total > 0 && Number.isFinite(free);
    return metric(label, known ? 100*(total-free)/total : null,
      known ? `${((total-free)/1024).toFixed(1)} / ${(total/1024).toFixed(1)} GB` : "—");
  };
  function metric(label, percent, text) {
    return `<div class="jc-metric"><div><span>${label}</span><b>${text}</b></div>
      <progress max="100" value="${Number.isFinite(percent) ? Math.round(percent) : 0}" aria-label="${label}"></progress></div>`;
  }
  return `<div class="jc-slots"><i>${icon("pulse")}</i><div>
    <span>${t("并发任务","Active slots")}</span><strong>${stats.active} <small>/ ${stats.limit}</small></strong></div></div>
    ${metric("CPU",stats.cpu_percent,Number.isFinite(stats.cpu_percent) ? Math.round(stats.cpu_percent)+"%" : "—")}
    ${memory(t("内存","RAM"),stats.memory_total_mb,stats.memory_available_mb)}
    ${memory(t("显存","VRAM"),stats.gpu_total_mb,stats.gpu_available_mb)}
    <div class="jc-modes" role="group" aria-label="${t("调度模式","Scheduling mode")}">
    ${["auto","eco"].map(mode=>`<button type="button" data-jc="mode" data-value="${mode}" aria-pressed="${stats.mode===mode}"
      title="${mode==="auto" ? t("根据本机负载调节并发","Adjust concurrency to device load") : t("一次运行一个后台分析步骤","Run one background analysis at a time")}">
      ${mode==="auto" ? t("自动","Auto") : t("低占用","Eco")}</button>`).join("")}</div>`;
}

function jobStep(row) {
  const t = jobText;
  const {state,total,done,lane} = row;
  const live = ["running","cancelling"].includes(state);
  const video = lane === "video_analysis";
  const stage = live && row.stage === "digits" ? t("读取数字","Reading digits") : live && jobName(row.stage);
  const extra = video && row.features?.length ? row.features.map(jobName).join(" · ") : "";
  const reason = jobName(row.reason) || (lane === "video_generation" && live ? t("远端执行中，无法在本机取消","Running remotely, cannot cancel locally") : "");
  const progress = live && total > 0 ? `${done} / ${total} ${video ? t("帧","frames") : t("步","steps")}` : "";
  const missing = (row.missing || []).map(jobName).filter(Boolean).join(" / ");
  const detail = missing ? missing + t(" 未完成"," incomplete") : reason || stage || extra;
  const note = [detail,progress].filter(Boolean).join(" · ");
  const action = row.can_cancel ? "cancel" : row.can_retry ? "retry" : "";
  const label = action === "cancel" ? t("取消","Cancel") : lane==="video_generation" ? t("恢复查询","Resume poll") :
    state==="cancelled" ? t("继续","Resume") : t("重试","Retry");
  return `<div class="jc-step" data-state="${h(state)}">
    <div class="jc-type">${icon(({image_generation:"scene",image_edit:"edit",image_import:"upload",
      annotations:"box",perception:"layers",digits:"search",video_analysis:"frame",video_generation:"video"})[lane])}
      <span>${jobName(lane)}</span></div>
    <div class="jc-stage">${note ? `<span title="${h(note)}">${h(note)}</span>` : ""}
      ${live ? `<progress aria-label="${jobName(lane)}" ${total>0 ? `max="${total}" value="${done}"`:""}></progress>` : ""}
    </div>
    <span class="jc-status">${jobName(state)}</span>
    <div class="jc-action">${action ? `<button type="button" data-jc="${action}" data-value="${h(row.id)}" aria-label="${label} · ${jobName(lane)}">
      ${icon(action==="cancel"?"stop":state==="cancelled"?"play":"reload")}${label}</button>` : ""}</div>
  </div>`;
}

function jobGroupView(group, expanded) {
  const t = jobText, row = group.rows[0];
  const video = row.lane.startsWith("video_");
  const params = new URLSearchParams();
  if (row.task_id) params.set("task",row.task_id);
  if (row.case_id) params.set("case",row.case_id);
  const link = packUrl("/?"+params+"#workspace");
  const title = !row.title || row.title === row.case_id ? t("图像 ","Image ") + group.key.slice(-8) : row.title;
  const version = row.version ? `<span class="jc-version">V${String(row.version).padStart(2,"0")}</span>` : "";
  const checkText = {passed:t("数据通过","Data passed"),review:t("数据待复核","Review data"),failed:t("数据异常","Data issue")}[group.integrity] || t("检查数据","Check data");
  const cancellable = group.rows.filter(r=>r.can_cancel).length;
  const open = expanded.get(group.key) ?? ["active","attention"].includes(group.filter);
  const date = new Date(group.updated * 1000);
  const when = new Intl.DateTimeFormat(FrameI18n.locale, {month:"short",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false}).format(date);
  return `<article class="jc-item" data-key="${h(group.key)}">
    <div class="jc-item-heading">
      <button class="jc-disclose" type="button" data-jc="expand" data-value="${h(group.key)}" aria-expanded="${open}">
        ${icon("chevron")}${icon(video ? "video" : "image")}
        <strong title="${h(title)}">${h(title)}</strong>${version}
      </button>
      ${open ? "" : `<span class="jc-status" data-state="${h(group.state)}">${jobName(group.state)}</span>`}
      ${cancellable > 1 ? `<button type="button" class="jc-stop-all" data-jc="stop-group" data-value="${h(group.key)}">${t("取消本版本","Cancel version")}</button>` : ""}
      <time datetime="${date.toISOString()}">${h(when)}</time>
      ${row.case_id ? `<button type="button" data-jc="integrity" data-value="${h(row.case_id)}" data-check="${h(group.integrity || "")}" title="${t("重新检查此版本的数据","Check saved data again")}">${icon("check")}${checkText}</button>` : ""}
      ${row.case_id || (video && row.task_id) ? `<a href="${h(link)}" class="jc-open" title="${t("打开任务","Open task")}">${t("打开","Open")}${icon("arrow")}</a>` : ""}
    </div>
    ${open ? `<div class="jc-steps">${group.rows.map(jobStep).join("")}</div>`:""}
  </article>`;
}

function integrityReport(report) {
  const t = jobText;
  const names = {
    rgb:["原图","RGB"], objects:["目标框","Object boxes"], ocr:["OCR 文字","OCR text"], hud:["HUD 字段","HUD fields"],
    depth:["相对深度","Relative depth"], segmentation:["语义分割","Semantic masks"],
    instances:["实例分割","Instance masks"], edit_pairs:["前后图配对","Edit pairs"],
    passed:["通过","Passed"], review:["待复核","Review"], failed:["未通过","Failed"], skipped:["跳过","Skipped"],
    not_applicable:["不适用","Not applicable"], disabled:["未启用","Disabled"], pending:["等待处理","Pending"],
    missing:["缺少结果","Missing output"], incomplete:["结果不完整","Incomplete"], stale:["版本不匹配","Outdated"],
    invalid:["数据无效","Invalid data"], duplicate:["存在重复","Duplicates"], uncertain:["结果存疑","Uncertain"],
    empty:["内容为空","Empty"], flat:["像素值无变化","Constant values"], unverified:["未验证","Unverified"],
  };
  const label = key => Object.hasOwn(names,key) ? t(...names[key]) : h(key);
  return `<div class="jc-integrity-summary"><code title="${h(report.image_sha256)}">${h(report.case_id)}</code>
    <strong data-status="${h(report.status)}">${label(report.status)}</strong></div>
    ${report.checks.map(check=>`<div class="jc-check" data-status="${h(check.status)}">
      <span>${label(check.kind)}${Number.isInteger(check.count) ? `<small>${check.count}</small>` : ""}</span>
      <span>${check.code && check.code!=="ok" ? label(check.code) : ""}</span><b>${label(check.status)}</b>
    </div>`).join("")}
    <p>${t("本次仅检查已保存的数据。训练用途和识别准确性仍需单独核对。","Only saved data was checked. Verify label accuracy and training eligibility separately.")}</p>`;
}

async function inspectJobData(cid) {
  modal("数据完整性",`<section class="jc-integrity" role="status" data-i18n-skip></section>`);
  const panel = $(".jc-integrity",dialog);
  panel.textContent = jobText("正在检查…","Checking saved data…");
  try {
    const report = await api("/api/jobs/integrity/"+encodeURIComponent(cid),{cache:"no-store"});
    if (report.case_id!==cid || !Array.isArray(report.checks)) throw new Error();
    panel._paint = () => { panel.innerHTML = integrityReport(report); };
    panel._paint();
  } catch {
    panel.textContent = jobText("无法检查此版本，请稍后重试。","Could not check this version. Try again later.");
  }
}

// An image can finish while the originating dialog is closed. Update the
// sidebar without disturbing search, filters, scroll position or open checks.
async function syncFinishedImages(rows, current) {
  const renders = rows.filter(r=>r.lane.startsWith("image_") && r.case_id);
  if (!renders.length) return;
  const known = new Set(state.tasks.flatMap(task=>task.case_ids));
  if (renders.some(r=>r.task_id && !known.has(r.case_id))) {
    const {tasks} = await api("/api/tasks",{cache:"no-store"});
    if (!current()) return;
    state.tasks = tasks;
    $("#task-list").innerHTML = taskSidebarView(tasks,null);
    watchVideoTasks();
  }
  if (state.catalogReady) {
    const images = new Set(state.cases.map(c=>c.id));
    if (renders.some(r=>!images.has(r.case_id))) state.catalogReady = false;
  }
}

function jobHealthView(info) {
  if (!info) return "";
  const t=jobText, disk=info.disk_available_mb;
  const laneStates={idle:["空闲","Idle"],busy:["运行中","Working"],starting:["准备中","Starting"],standby:["待命","Standby"],inactive:["未启动","Inactive"],
    stalled:["进度超时","Stalled"],recovering:["恢复中","Recovering"],down:["离线","Offline"]};
  const notices=(info.issues||[]).map(jobName).filter(Boolean);
  const title=notices.join(" · ") || (info.status==="ok" ? t("队列正常","Queues healthy") : t("队列未启动","Queues inactive"));
  return `<div class="jc-health-line" data-state="${h(info.status)}"><b>${h(title)}</b>
    <span>${t("磁盘可用","Free disk")} ${disk==null?"—":trainingSize(disk*1048576)} · ${t("预留","Reserve")} ${trainingSize(info.disk_reserve_mb*1048576)}</span></div>
    ${notices.length ? `<div class="jc-health-detail">${Object.entries(info.lanes||{}).map(([name,lane])=>
      `<span>${jobName(name)} · ${t(...(laneStates[lane.state]||laneStates.inactive))}</span>`).join("")}</div>` : ""}`;
}

function mountJobCenter(body, actions) {
  const t = jobText, expanded = new Map();
  let data = null, filter="all", page=0, timer, epoch=0, pending=false, listSignature="";
  actions.innerHTML = `<div class="jc-sync" data-i18n-skip><span role="status"></span><button type="button" class="icon-btn" data-jc-refresh>${icon("reload")}</button></div>`;
  body.innerHTML = `<section class="jc" data-i18n-skip>
    <section class="jc-resource-card"><div class="jc-resources"></div><div class="jc-health" role="status"></div>
      <details><summary><span></span>${icon("chevron")}</summary><div class="jc-lanes"></div></details></section>
    <details class="jc-exports" hidden><summary><span></span>${icon("chevron")}</summary><div class="jc-export-list"></div></details>
    <div class="jc-tools"><div class="jc-filters"></div><label>${icon("search")}<input type="search" maxlength="128"></label></div>
    <div class="jc-error" role="alert" hidden></div><div class="jc-list"></div><div class="jc-pages"></div>
  </section>`;
  const host = $(".jc",body), find = s => $(s,host), live = () => host.isConnected && state.route==="jobs";
  const sync = $(".jc-sync span",actions), refresh = $("[data-jc-refresh]",actions);
  const search = find("input"), list = find(".jc-list"), error = find(".jc-error"), size=8;
  const update = (node,html) => {
    if (node._last !== html) { node.innerHTML = html; node._last = html; }
  };
  function paint() {
    if (!live()) return;
    const focus = host.contains(document.activeElement) && document.activeElement.dataset;
    const previous = focus?.jc ? [focus.jc, focus.value] : null;
    const text = t("搜索任务","Search tasks");
    search.placeholder=text;
    search.setAttribute("aria-label",text);
    refresh.title=t("刷新","Refresh");
    refresh.setAttribute("aria-label",refresh.title);
    if (!data) {
      sync.textContent = error.hidden ? t("读取中…","Loading…") : t("连接失败","Disconnected");
      return;
    }
    sync.textContent = !error.hidden ? t("刷新失败","Refresh failed") : pending ? t("正在更新…","Updating…") : t("自动刷新","Live");
    sync.classList.toggle("live",error.hidden);
    update(find(".jc-resources"),jobResources(data.resources));
    update(find(".jc-health"),jobHealthView(data.worker_health));
    const exports=data.exports||[], section=find(".jc-exports");
    const active=exports.filter(r=>["queued","running","cancelling"].includes(r.state)).length;
    if (section.hidden && active) section.open=true;
    section.hidden=!exports.length;
    find(".jc-exports summary span").textContent=t("最近训练集导出","Recent dataset exports")+" · "+exports.length+
      (active ? "　"+active+t(" 项进行中"," active") : "");
    update(find(".jc-export-list"),exports.map(job=>trainingJobCard(job,packId)).join(""));
    const paused=data.paused;
    find("summary span").textContent = [t("调度设置","Queue controls"),
      paused.length ? t("已暂停 ","Paused ") + paused.length : "",
      data.jobs.some(r=>r.reason===data.resources.pressure && r.state==="queued") && jobName(data.resources.pressure)].filter(Boolean).join(" · ");
    update(find(".jc-lanes"),`<p>${t("设置对本机工作区的所有数据包生效。暂停仅阻止领取新任务，已运行的步骤会继续完成。","Applies to every pack in this workspace. Pausing keeps running steps active.")}</p>
      <div>${["render","annotations","perception","digits"].map(lane=>{
        const p=paused.includes(lane);
        return `<button type="button" data-jc="${p?"resume":"pause"}" data-value="${lane}" class="btn secondary">
          ${icon(p?"play":"pause")}${p?t("恢复","Resume "):t("暂停","Pause ")}${jobName(lane)}</button>`;
      }).join("")}</div>`);
    const all=jobGroups(data.jobs,search.value);
    const matches = (g,key) => key==="all" || g.filter===key || (key==="attention" &&
      g.rows.some(row=>["failed","partial","needs_review","superseded"].includes(row.state))) ||
      (key==="cancelled" && g.rows.some(row=>row.state==="cancelled"));
    const visible=all.filter(g=>matches(g,filter));
    const pages=Math.ceil(visible.length/size);
    page=Math.max(0,Math.min(page,pages-1));
    update(find(".jc-filters"),Object.entries(jobFilters).map(([key,names])=>
      `<button type="button" data-jc="filter" data-value="${key}" aria-pressed="${filter===key}">${t(...names)}<small>${all.filter(g=>matches(g,key)).length}</small></button>`).join(""));
    const shown=visible.slice(page*size,(page+1)*size);
    const sig=JSON.stringify([shown,FrameI18n.locale,[...expanded],data.jobs.length>0]);
    if (listSignature!==sig) {
      listSignature=sig;
      list.innerHTML=shown.length ? shown.map(g=>jobGroupView(g, expanded)).join("") :
        `<div class="jc-empty">${icon(data.jobs.length?"search":"queue")}<strong>${data.jobs.length?t("没有匹配的任务","No matching tasks"):t("暂无图像或视频任务","No image or video jobs yet")}</strong>
        <span>${data.jobs.length?t("可以切换筛选条件或清空搜索框。","Try another filter or clear the search field."):t("上传、生成或编辑图片后，在这里查看处理进度。","Track uploads, image generation, edits and annotations here.")}</span></div>`;
    }
    update(find(".jc-pages"),pages>1 ? `<button type="button" data-jc="prev" aria-label="${t("上一页","Previous")}" ${page?"":"disabled"}>${icon("left")}</button>
      <span>${page+1} / ${pages}</span><button type="button" data-jc="next" aria-label="${t("下一页","Next")}" ${page+1<pages?"":"disabled"}>${icon("right")}</button>` : "");
    if(previous && !host.contains(document.activeElement))
      $$("[data-jc]",host).find(b=>b.dataset.jc===previous[0] && b.dataset.value===previous[1])?.focus({preventScroll:true});
  }
  async function read() {
    clearTimeout(timer);
    if (!live() || pending) return;
    const seq=++epoch;
    try {
      const latest=await api("/api/jobs",{cache:"no-store"});
      if (seq!==epoch || !live()) return;
      if (!Array.isArray(latest.jobs) || !latest.resources) throw Error();
      data=latest;
      error.hidden=true;
      paint();
      syncFinishedImages(data.jobs,()=>seq===epoch && live()).catch(()=>{ /* Retried on the next status refresh. */ });
    } catch {
      if (seq!==epoch || !live()) return;
      error.hidden=false;
      error.textContent=t("任务列表读取失败，请刷新重试。","Could not load jobs. Refresh to retry.");
      paint();
    } finally {
      if (seq===epoch && live()) timer=setTimeout(read,document.hidden?12000:2500);
    }
  }
  refresh.onclick=read;
  search.oninput=()=>{page=0;paint();};
  host.onclick=async e=>{
    const control=e.target.closest("[data-export-action]");
    if (control && !pending && live()) {
      pending=true;
      ++epoch;
      control.disabled=true;
      try {
        await post("/api/training/jobs/control",{id:control.dataset.exportId,action:control.dataset.exportAction});
      } catch(err) { if (live()) toast(err.message); }
      finally { control.disabled=false; pending=false; await read(); }
      return;
    }
    const button=e.target.closest("[data-jc]");
    if (!button || button.disabled || pending || !data) return;
    const {jc:action,value}=button.dataset;
    if(action==="integrity") return inspectJobData(value);
    if(action==="filter") {filter=value;page=0;paint();return;}
    if(action==="expand") {expanded.set(value,button.getAttribute("aria-expanded")!=="true");paint();return;}
    if(action==="next" || action==="prev") {page+=action==="next"?1:-1;paint();find(".jc-tools").scrollIntoView({block:"nearest"});return;}
    const group=action==="stop-group";
    const targets=group?data.jobs.filter(r=>r.case_id===value && r.can_cancel):data.jobs.filter(r=>r.id===value);
    if ((group || action==="cancel") && !window.confirm(group
        ? t("取消此版本的所有待处理步骤？已保存的结果会保留。","Cancel all pending steps on this version? Saved results will be kept.")
        : t("取消此步骤？已开始的推理可能需要先完成，已保存的结果会保留。","Cancel this step? In-flight inference may finish first. Saved results will be kept."))) return;
    if (action==="retry" && targets.some(r=>!r.lane.startsWith("video_"))
        && !window.confirm(t("将从可恢复的位置继续，可能产生模型调用费用。继续吗？","Resume from the last available checkpoint? Model calls may incur charges."))) return;
    const requests = group ? targets.map(r=>({action:"cancel",id:r.id})) :
      [action==="mode" ? {action,mode:value} : ["pause","resume"].includes(action)?{action,lane:value}:{action,id:value}];
    pending=true; epoch++; clearTimeout(timer);
    button.disabled=true;
    try {
      const result=await Promise.allSettled(requests.map(payload=>post("/api/jobs/control",payload)));
      const failed=result.find(r=>r.status==="rejected");
      if (failed) throw failed.reason;
      if (targets.some(r=>r.task_id && r.lane.startsWith("video"))) {
        const {task}=await api("/api/tasks/"+targets[0].task_id);
        const old=state.tasks.find(item=>item.id===task.id);
        if (old) old.video=task.video;
        watchVideoTasks();
      }
      toast(action==="retry" ? t("已提交重试","Retry submitted") : group || action==="cancel" ?
        t("已提交取消请求","Cancellation requested") : t("调度设置已更新","Scheduling updated"));
    } catch(err) {
      toast(err.status===409 ? t("任务状态已变化，已刷新列表。","Job status changed. List refreshed.") :
        t("操作未完成，请刷新后重试。","Action failed. Refresh and retry."));
    } finally {
      pending=false; button.disabled=false; await read();
    }
  };
  host._paint=paint;
  paint();
  read();
}

document.addEventListener("framelab:language",()=>{
  document.querySelector(".jc")?._paint?.();
  document.querySelector(".jc-integrity")?._paint?.();
});
