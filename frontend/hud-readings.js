"use strict";

const hudRequests = new Map();
// Names from earlier reports, which contain only a key. Discovered fields carry their own labels.
const hudLabels = new Map(Object.entries({
  round_timer: "回合倒计时", score_left: "左侧比分", score_right: "右侧比分",
  active_weapon: "当前武器", money: "剩余金钱", health: "生命值", armor: "护甲",
  ammo_clip: "弹匣弹药", ammo_reserve: "备用弹药",
  player_score: "玩家得分", player_kills: "击杀数", player_deaths: "死亡数", player_assists: "助攻数",
  map_location: "地图位置", round_number: "回合数", alive_left: "左侧存活人数", alive_right: "右侧存活人数",
  team_name_left: "左侧队名", team_name_right: "右侧队名", lap: "圈数", race_position: "比赛排名",
  race_timer: "比赛计时", race_speed: "车速", speed_unit: "车速单位", drift_bonus: "漂移奖励",
  rival_distance: "对手距离", pursuit_status: "追逐状态", pursuit_objective: "追逐目标",
  heat_indicator: "通缉热度指示", nitro_gauge: "氮气表",
  alive_total: "存活总人数", local_kills: "本地玩家击杀数", minimap: "小地图", compass: "罗盘",
  crosshair: "准星", health_bar: "生命条", squad_member: "小队成员", squad_roster: "队伍列表",
}));

const hudRegions = {"":"选择区域", top_left:"左上", top_center:"上方中央", top_right:"右上", middle_left:"左侧中央",
  middle_center:"画面中央", middle_right:"右侧中央", bottom_left:"左下", bottom_center:"下方中央", bottom_right:"右下"};

function hudReadableName(name) {
  return typeof name === "string" && /^[A-Za-z0-9]+(?:_[A-Za-z0-9]+)+$/.test(name)
    ? name[0].toUpperCase() + name.slice(1).replaceAll("_", " ") : name;
}

function hudName(item, fallback) {
  return hudReadableName(item.label_zh && globalThis.FrameI18n?.locale !== "en" ? item.label_zh : item.label || fallback);
}

function hudNameMarkup(item, fallback) {
  if (!item.label && !item.label_zh) return h(hudReadableName(fallback));
  const primary = h(hudReadableName(item.label || fallback || item.label_zh));
  return item.label_zh
    ? `<span data-hud-lang="zh" data-i18n-skip>${h(hudReadableName(item.label_zh))}</span><span data-hud-lang="en" data-i18n-skip>${primary}</span>`
    : `<span data-i18n-skip>${primary}</span>`;
}

function hudKeyLabel(key) {
  return hudLabels.get(key) || hudReadableName(key);
}

function hudBoxEvidence(c, box, cue) {
  if (!box) return "";
  const [left, top, right, bottom] = box;
  const coords = `<code>[${box.join(", ")}) px</code>`;
  const url = c.after_url && mediaUrl(c.after_url);
  if (!url) return coords;
  const pad = 6;
  const [cueLeft, cueTop, cueRight, cueBottom] = cue || box;
  const x = Math.max(0, Math.min(left, cueLeft) - pad), y = Math.max(0, Math.min(top, cueTop) - pad);
  const width = Math.min(c.width, Math.max(right, cueRight) + pad) - x;
  const height = Math.min(c.height, Math.max(bottom, cueBottom) + pad) - y;
  return `<details class="hud-evidence"><summary><span>查看像素</span> ${coords}</summary>
    <svg viewBox="${x} ${y} ${width} ${height}" role="img" aria-label="成图局部">
      <image href="${h(url)}" width="${c.width}" height="${c.height}"></image>
      <rect x="${left}" y="${top}" width="${right-left}" height="${bottom-top}" fill="none"
        stroke="var(--green-soft)" stroke-width="1" vector-effect="non-scaling-stroke"></rect>
      ${cue ? `<rect x="${cueLeft}" y="${cueTop}" width="${cueRight-cueLeft}" height="${cueBottom-cueTop}"
        fill="none" stroke="#ffbd72" stroke-dasharray="3 2" vector-effect="non-scaling-stroke"></rect>` : ""}</svg>
    ${cue ? `<span>相邻标识</span> <code>[${cue.join(", ")}) px</code>` : ""}</details>`;
}

function hudReadingRow(field, c) {
  const name = hudNameMarkup(field, hudKeyLabel(field.key));
  const observed = field.status === "observed";
  const component = observed && field.value === true;
  const shown = field.binding_status === "needs_review" ? "归属待核" : component ? "可见" : observed ? field.raw_text || field.value :
    field.status === "unreadable" ? "无法辨认" : "未显示";
  const rosterRow = /^roster_row_([1-9]\d*)$/.exec(field.owner || "");
  const owner = rosterRow ? `<small>队列第 ${rosterRow[1]} 行</small>` :
    field.owner ? `<small data-i18n-skip>${h(field.owner)}</small>` : "";
  const audit=c.cs2_page_audit?.numeric_checks?.find(row=>row.status!=="supported" &&
    row.claim[0]===field.key && row.claim[1]===(field.owner??null) && row.claim[2]===field.raw_text &&
    JSON.stringify(row.claim[3])===JSON.stringify(field.bbox_xyxy));
  const warning=audit ? `<small title="${h(audit.evidence)}">${h(audit.status==="wrong_owner"?"归属错误":audit.status==="unconfirmed_reading"?"字形未确认":"归属待核对")}</small>` : "";
  let evidence = "";
  if (field.status !== "not_visible") {
    const position = hudRegions[field.region];
    const fragment = !observed && field.raw_text ? `<span>可辨片段</span> <span data-i18n-skip>${h(field.raw_text)}</span>` : "";
    const caption = field.context_text || field.bbox_evidence?.caption || field.binding_cue;
    const context = caption ? `<span>相邻标识</span> <span data-i18n-skip>${h(caption)}</span>` : "";
    evidence = [fragment, context, position ? h(position) : "", hudBoxEvidence(c, field.bbox_xyxy, field.context_bbox_xyxy || field.bbox_evidence?.caption_bbox_xyxy)]
      .filter(Boolean).map(part => `<div>${part}</div>`).join("");
  }
  return `<div class="hud-reading" data-hud-field="${h(field.key)}" data-status="${h(field.status)}">
    <dt>${name} ${owner}${warning}</dt><dd${observed && !component ? " data-i18n-skip" : ""}>${h(shown)}</dd>
    ${evidence ? `<dd class="hud-field-evidence">${evidence}</dd>` : ""}</div>`;
}

function groupedHudReadings(report, fields, c) {
  const rows = list => `<dl class="hud-values">${list.map(field => hudReadingRow(field, c)).join("")}</dl>`;
  if (!report.regions?.length) return rows(fields);
  const grouped = new Map(report.regions.map(region => [region.id, []]));
  const others = [];
  for (const field of fields) (grouped.get(field.region_id) || others).push(field);
  const sections = report.regions.flatMap((region, index) => {
    const items = grouped.get(region.id);
    if (!items.length) return [];
    const expanded = fields.length <= 16 || (index === 0 && items.length <= 8);
    return `<details class="hud-region"${expanded ? " open" : ""}><summary>${hudNameMarkup(region, region.id)}
      <span class="count">${items.length}</span></summary>${rows(items)}</details>`;
  });
  if (others.length) sections.push(rows(others));
  return sections.join("");
}

function hudExportButton(c) {
  return `<button type="button" class="text-btn" data-act="export-hud" data-export-hud="${h(c.id)}">${icon("download")}导出 HUD 读数记录</button>`;
}

function hudPlanPanel(c) {
  const plan = c.generation?.hud_plan || c.hud_plan;
  if (!plan?.fields.length) return "";
  return `<details class="inspector-fold hud-readings" open data-plan-panel>
    <summary><span>生成时规划的 HUD <span class="count">${plan.fields.length}</span></span>${icon("chevron")}</summary>
    <dl class="hud-values">${plan.fields.map(f => `<div class="hud-reading"><dt data-i18n-skip>${h(f.caption || f.key)}</dt>
      <dd><span data-i18n-skip>${h(f.text)}</span> <small data-plan-check="${h(f.key)}">待复核</small></dd></div>`).join("")}</dl></details>`;
}

async function bindHudPlan(c) {
  const root = document.querySelector("[data-plan-panel]");
  if (!root || !(c?.generation?.hud_plan || c?.hud_plan)) return;
  try {
    const result = await api("/api/hud-plan/" + encodeURIComponent(c.id));
    if (!root.isConnected || result.case_id !== c.id || result.image_sha256 !== c.after_sha256) return;
    const rows = new Map(result.plan.fields.map(f => [f.key, f]));
    for (const el of root.querySelectorAll("[data-plan-check]")) {
      const row = rows.get(el.dataset.planCheck);
      el.textContent = FrameI18n.t(row?.status === "matched" ? "像素已核对" : "待复核");
      if (row?.bbox_xyxy) el.title = "xyxy [" + row.bbox_xyxy.join(", ") + "]";
    }
  } catch { /* The frozen plan remains visible if its evidence is unavailable. */ }
}

function hudPanel(c) {
  const report = FrameExport.hudReport(c);
  if (!report && state.config.hud_readings_available === undefined) return "";
  const request = hudRequests.get(JSON.stringify([packId, c.id, c.after_sha256]));
  const error = request?.error || (!request?.pending && c.hud_readings_error);
  const available = state.config.hud_readings_available;
  const useCurrent = report && available && state.config.hud_readings_model !== report.model;
  const oldReader = report && available && (report.reader_revision ?? 1) < state.config.hud_reader_revision;
  const oldLocalizer = report?.provider === "gemini" && report.reader_revision === state.config.hud_reader_revision
    && report.model === state.config.hud_readings_model && (report.localization_revision || 0) < state.config.hud_localization_revision;
  const bindButton = available && !useCurrent && ["pending","unavailable"].includes(report?.binding_review?.status)
    ? `<button type="button" class="text-btn" data-act="bind-hud" ${request?.pending ? "disabled" : ""}>复核标签归属</button>` : "";
  const partial = report?.detail_status === "partial";
  const readButton = !report || useCurrent || oldReader || oldLocalizer || error || partial ? `<button type="button" class="text-btn" data-act="read-hud" ${(!available && !oldLocalizer) || request?.pending ? "disabled" : ""}>${icon("frame")}${
    request?.pending ? "正在读取 HUD…" : oldLocalizer ? "更新标签定位" : error || partial ? "重试读取" : oldReader ? "更新 HUD 标注" : useCurrent ? "使用当前模型读取" : "读取 HUD 数值"}</button>` : "";
  const fields = report?.fields || [];
  const visible = fields.filter(field => field.status !== "not_visible");
  const absent = fields.filter(field => field.status === "not_visible");
  const generated = c.source_kind === "generated_scene";
  const status = partial ? "部分区域尚未读完，可以重试。" : report && !visible.length ? "未发现可标注的 HUD 字段。" :
    generated && !report && !request?.pending && !error ? "这张成图尚未读取 HUD。" : "";
  return `<details class="inspector-fold hud-readings" data-hud-panel${generated || report || request || error ? " open" : ""}>
    <summary><span>HUD 标注${report ? ` <span class="count" data-hud-visible-count title="可见字段数">${visible.length}</span>` : ""}</span>${icon("chevron")}</summary>
    ${status ? `<p class="form-help" data-hud-status>${status}</p>` : ""}
    ${report?.screen_type ? `<p class="hud-screen"><span>界面类型</span> · ${hudNameMarkup({label: report.screen_label, label_zh: report.screen_label_zh}, report.screen_type)}</p>` : ""}
    ${visible.length ? groupedHudReadings(report, visible, c) : ""}
    ${absent.length ? `<details class="hud-absent"><summary><span>未显示</span> · ${absent.length}</summary><dl class="hud-values">${absent.map(field => hudReadingRow(field, c)).join("")}</dl></details>` : ""}
    ${report ? `<p class="hud-provenance"><span>模型读数</span> · <code data-i18n-skip>${h(report.model)}</code></p>` : ""}
    ${error ? `<p class="people-error" role="alert">${h(error)}</p>` : ""}
    <div class="people-actions">${readButton}${bindButton}${report ? hudExportButton(c) : ""}
    ${!available && !report ? '<button type="button" class="text-btn" data-act="api-settings">打开 API 与模型设置</button>' : ""}</div></details>`;
}

async function readHud(bindingOnly = false) {
  const c = getCase();
  if (!c || (!state.config.hud_readings_available && !c.hud_readings)) return;
  const pack = packId;
  const key = JSON.stringify([pack, c.id, c.after_sha256]);
  if (hudRequests.get(key)?.pending) return;
  hudRequests.set(key, {pending: true});
  render();
  try {
    const result = await post("/api/annotations/hud", {case_id: c.id, after_sha256: c.after_sha256,
      ...(bindingOnly ? {binding_only:true} : {})});
    const report = FrameExport.hudReport(result.case);
    if (!report || report.case_id !== c.id || report.image_sha256 !== c.after_sha256)
      throw new Error("HUD 读数与当前成图不匹配，请重新读取。");
    const current = pack === packId && state.cases.find(item => item.id === c.id && item.after_sha256 === c.after_sha256);
    if (current) {
      current.hud_readings = report;
      delete current.hud_readings_error;
    }
    hudRequests.delete(key);
  } catch (err) {
    hudRequests.set(key, {error: err.message});
  } finally {
    if (pack === packId && getCase()?.id === c.id && state.route === "workspace") render();
  }
}
