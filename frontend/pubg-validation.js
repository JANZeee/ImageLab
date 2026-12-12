"use strict";

FrameI18n.add({
  "PUBG 专项验证": "PUBG validation", "生成后验证 PUBG 指令与实机画面": "Validate the PUBG brief and gameplay after generation",
  "使用一次视觉复查，无需重绘。": "Uses one visual review, with no extra draw.",
  "用户指令完成度": "User brief", "真实游玩画面": "Gameplay fidelity", "HUD 重复": "Duplicate HUD",
  "HUD 位置": "HUD placement", "镜头尺度": "Camera scale", "符合": "Pass", "发现问题": "Fail",
  "证据不足": "Inconclusive", "可见证据": "Visual evidence", "实机对照图": "Gameplay reference",
  "执行专项验证": "Run validation", "正在对照指令和实机画面…": "Checking the brief and gameplay…",
  "正在读取专项验证记录…": "Loading the saved validation…", "暂无专项验证记录。": "This frame has no validation yet.",
  "重新读取记录": "Reload saved validation", "原始指令": "Original brief", "验证模型": "Verifier",
  "报告与当前成图不匹配，请重新打开。": "The report belongs to another frame. Reopen this check.",
  "验证未完成": "Validation unavailable", "打开证据原图": "Open full-resolution frame", "放大定位证据": "Inspect evidence on the frame",
});

const pubgValidations = new Map();
const pubgVerdicts = {pass: "符合", fail: "发现问题", uncertain: "证据不足"};
const pubgDimensions = {hud_duplicate: "HUD 重复", hud_position: "HUD 位置", camera_scale: "镜头尺度"};

function mentionsPubg(text) {
  if (typeof text !== "string") return false;
  const normalized = text.normalize("NFKC").toLowerCase();
  for (const match of normalized.matchAll(/(?<![a-z0-9])(?:pubg|playerunknown['’]?s\s+battlegrounds)(?![a-z0-9])|绝地求生|絕地求生|绝地大逃杀|吃鸡/g)) {
    if (!/(?:不(?:是|要|用)|排除|避免|\b(?:not|no|avoid|without)\s+(?:a\s+)?)\s*$/.test(normalized.slice(0,match.index))) return true;
  }
  return false;
}

function isPubgCase(c) {
  const origin = c.generation || c.generation_origin;
  if (origin?.page_plan_override?.game) return origin.page_plan?.game === "pubg";
  return [c.generation?.prompt, c.generation_origin?.prompt, c.instruction, c.title].some(mentionsPubg);
}

function pubgState(c) {
  const key = JSON.stringify([packId, c.id, c.after_sha256, state.config.agents?.recheck]);
  if (!pubgValidations.has(key)) pubgValidations.set(key, {open:false, busy:false, report:null, error:""});
  return pubgValidations.get(key);
}

function bindPubgReport(c, report) {
  if (report.case_id !== c.id || report.after_sha256 !== c.after_sha256 ||
      !Object.hasOwn(pubgVerdicts, report.intent?.status) || !Object.hasOwn(pubgVerdicts, report.fidelity?.status))
    throw new Error("报告与当前成图不匹配，请重新打开。");
  return report;
}

function validPubgBox(value) {
  return Array.isArray(value) && value.length === 4 && value.every(x => Number.isInteger(x) && x >= 0 && x <= 1000)
    && value[0] < value[2] && value[1] < value[3];
}

function pubgEvidence(c, evidence, check, expanded = false) {
  const items = Array.isArray(evidence) ? evidence : [];
  if (!items.length) return "";
  const url = mediaUrl(c.after_url);
  const boxes = items.map((e, index) => {
    if (!validPubgBox(e?.box_1000)) return "";
    const [x,y,r,b] = e.box_1000;
    return `<span class="pubg-box" style="left:${x/10}%;top:${y/10}%;width:${(r-x)/10}%;height:${(b-y)/10}%"><b>${index+1}</b></span>`;
  }).join("");
  const list = items.map(e => `<li><strong data-i18n-skip>${h(e.component || "")}</strong>
    <small data-i18n-skip>${h(e.region || "")}</small><p data-i18n-skip>${h(e.observation || "")}</p></li>`).join("");
  const image = `<img src="${h(url)}" loading="lazy" alt="">${boxes}`;
  const preview = expanded ? `<div class="pubg-evidence-image">${image}</div>`
    : `<button type="button" class="pubg-evidence-image" data-expand-pubg="${h(check)}" aria-label="放大定位证据">${image}</button>`;
  return `${boxes && url ? preview : ""}
    <ol class="pubg-evidence">${list}</ol>`;
}

function pubgBadge(status) {
  const verdict = Object.hasOwn(pubgVerdicts, status) ? status : "uncertain";
  return `<small class="pubg-verdict ${verdict}" data-verdict="${verdict}">${h(pubgVerdicts[verdict])}</small>`;
}

function pubgReportView(c, report) {
  const primary = [["intent","用户指令完成度"],["fidelity","真实游玩画面"]].map(([key,title]) => {
    const result = report[key];
    return `<section class="pubg-axis" data-pubg-axis="${key}"><h4><span>${title}</span>${pubgBadge(result.status)}</h4>
      <p data-i18n-skip>${h(result.reason)}</p></section>`;
  }).join("");
  const checks = Object.entries(pubgDimensions).map(([key,title]) => {
    const result = report.checks?.[key];
    if (!result) return "";
    return `<details class="pubg-check" data-pubg-check="${key}" ${result.status === "fail" ? "open" : ""}>
      <summary><span>${title}</span>${pubgBadge(result.status)}</summary><p data-i18n-skip>${h(result.reason)}</p>
      ${pubgEvidence(c, result.evidence, key)}</details>`;
  }).join("");
  const ref = report.reference;
  const source = typeof ref?.source_url === "string" && /^https?:\/\//i.test(ref.source_url) && safeUrl(ref.source_url);
  return `<div class="pubg-report">${report.status === "unavailable" ? '<p class="fine">验证未完成</p>' : ""}${primary}${checks}
    <dl class="meta-list"><dt>验证模型</dt><dd data-i18n-skip>${h(report.model || "—")}</dd>
    ${ref ? `<dt>实机对照图</dt><dd>${source ? `<a data-i18n-skip href="${h(source)}" target="_blank" rel="noopener noreferrer">${h(ref.title || ref.id)}</a>` : `<span data-i18n-skip>${h(ref.title || ref.id)}</span>`}</dd>` : ""}</dl>
    ${report.brief ? `<details><summary>原始指令</summary><p data-i18n-skip>${h(report.brief)}</p></details>` : ""}</div>`;
}

function pubgPanel(c) {
  if (!c.after_sha256 || !isPubgCase(c)) return "";
  return `<details class="inspector-fold" data-pubg-validation ${pubgState(c).open ? "open" : ""}>
    <summary>PUBG 专项验证${icon("chevron")}</summary><div data-pubg-body></div></details>`;
}

function rememberPubgResult(c, result) {
  const view = pubgState(c);
  view.open = true;
  view.report = result.pubg_validation_report ? bindPubgReport(c, result.pubg_validation_report) : null;
  view.error = String(result.pubg_validation_error || "");
}

function bindPubgPanel() {
  const c = getCase(), panel = $("[data-pubg-validation]");
  if (!c || !panel) return;
  const view = pubgState(c), pack = packId;
  const body = $("[data-pubg-body]", panel);
  const visible = () => panel.isConnected && panel.open && pack === packId && getCase()?.id === c.id && getCase().after_sha256 === c.after_sha256;
  const paint = () => {
    if (!visible()) return;
    body.innerHTML = `${view.report ? pubgReportView(c, view.report) : ""}
      ${view.error ? `<p class="form-error" role="alert">${h(view.error)}</p>` : ""}
      ${view.busy ? `<p class="fine" role="status">${view.busy === "post" ? "正在对照指令和实机画面…" : "正在读取专项验证记录…"}</p>` : ""}
      ${!view.busy && !view.report && !view.error ? '<p class="fine">暂无专项验证记录。</p>' : ""}
      ${!view.busy && (!view.report || view.report.status === "unavailable") && state.config.pubg_validation_available ? '<button class="btn secondary" type="button" data-run-pubg-validation>执行专项验证</button>' : ""}
      ${!view.busy && view.error ? '<button class="text-btn" type="button" data-read-pubg-validation>重新读取记录</button>' : ""}
      ${!state.config.pubg_validation_available && !view.report ? '<button class="text-btn" type="button" data-act="api-settings">打开 API 与模型设置</button>' : ""}`;
    const run = $("[data-run-pubg-validation]", body), reread = $("[data-read-pubg-validation]", body);
    if (run) run.onclick = () => request("post");
    if (reread) reread.onclick = () => request("get");
    for (const button of body.querySelectorAll("[data-expand-pubg]")) button.onclick = () => {
      const key = button.dataset.expandPubg, check = view.report?.checks[key];
      if (!check || !visible()) return;
      const url = mediaUrl(c.after_url);
      modal(pubgDimensions[key], `<section data-pubg-evidence-dialog><p data-i18n-skip>${h(check.reason)}</p>
        ${pubgEvidence(c, check.evidence, key, true)}<a href="${h(url)}" target="_blank" rel="noopener">打开证据原图</a></section>`);
    };
  };
  const request = async method => {
    if (view.busy || !visible()) return;
    view.busy = method;
    if (method === "post") view.error = "";
    paint();
    try {
      const response = method === "get" ? await api("/api/pubg-validation/" + encodeURIComponent(c.id), {cache:"no-store"})
        : await post("/api/pubg-validation", {case_id:c.id, after_sha256:c.after_sha256,
          ...(view.report?.status === "unavailable" ? {retry:true} : {})});
      view.report = response.report ? bindPubgReport(c, response.report) : null;
      if (view.report) view.error = "";
    } catch (err) { view.error = err.message; }
    finally { view.busy = false; }
    if (visible()) paint();
    else if (pack === packId && getCase()?.id === c.id) $("[data-pubg-validation]")?.dispatchEvent(new Event("pubg-update"));
  };
  panel.addEventListener("pubg-update", paint);
  panel.ontoggle = () => {
    if (!panel.isConnected) return;
    view.open = panel.open;
    if (view.open) { paint(); request("get"); }
  };
  if (panel.open) { paint(); request("get"); }
}
