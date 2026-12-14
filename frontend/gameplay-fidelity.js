"use strict";

const fidelityGames = new Map([
  ["cs2", "Counter-Strike 2"], ["pubg", "PUBG: BATTLEGROUNDS"],
  ["apex", "Apex Legends"], ["asphalt", "Asphalt Legends"],
  ["dota2", "Dota 2"], ["btd6", "Bloons TD 6"],
  ["supertuxkart","SuperTuxKart"], ["openttd","OpenTTD"], ["wesnoth","The Battle for Wesnoth"],
  ["0ad","0 A.D."], ["xonotic","Xonotic"], ["mindustry","Mindustry"], ["neverball","Neverball"],
  ["endless-sky","Endless Sky"], ["flightgear","FlightGear"], ["stepmania","StepMania"],
  ["powder-toy","The Powder Toy"], ["crawl","Dungeon Crawl Stone Soup"], ["hedgewars","Hedgewars"],
  ["freeciv","Freeciv"], ["supertux","SuperTux"],
]);
function inferFidelityGame(text, supported) {
  const aliases = {cs2:["counter-strike 2","反恐精英2"], pubg:["绝地求生"], apex:["apex英雄"],
    dota2:["刀塔2"], btd6:["气球塔防6"], asphalt:["asphalt 9","狂野飙车"], wesnoth:["韦诺之战"], mindustry:["像素工厂"]};
  const words = text.toLowerCase().match(/[a-z0-9]+/g) || [];
  const normalized = " " + words.join(" ") + " ";
  const hits = supported.filter(id => [id, fidelityGames.get(id), ...(aliases[id] || [])].some(name => {
    if (!name) return false;
    // Mirror game_memory.detect_game. A road surface should not enable an online review.
    if (name === "asphalt") return /^asphalt(?:$| gameplay\b)/i.test(text.replace(/[^\p{L}\p{N}_]+/gu, " ").trim());
    if (/[^\x00-\x7f]/.test(name)) return text.includes(name);
    const phrase = (name.toLowerCase().match(/[a-z0-9]+/g) || []).join(" ");
    return normalized.includes(" " + phrase + " ");
  }));
  return hits.length === 1 ? hits[0] : "";
}
const fidelityStates = new Map();
const fidelityDecisions = {
  disputed: "实机感复核未达成一致",
  passed: "已通过，保留原图", insufficient_evidence: "证据不足，保留原图", reviewed: "仅校对，保留原图",
  improved: "已采用修正版", original_retained: "保留原图", error: "校对未完成，保留原图", running: "正在校对",
};
const fidelityVerdicts = {pass: "通过", needs_repair: "发现偏差", insufficient_evidence: "可比证据不足"};
const fidelityScopes = {local: "局部修改", global: "整图重绘", none: "无需修正"};
const fidelityAspects = {camera: "镜头视角", scale: "物体尺度", composition: "构图", lighting: "光照", materials: "材质", hud: "HUD", readability: "可读性"};

function fidelityOptions(game = "", repair = false) {
  const supported = state.config.gameplay_fidelity_games || ["cs2", "pubg", "apex", "asphalt"];
  return `<label>对照游戏<select name="fidelity_game" required>
    <option value="" disabled ${game ? "" : "selected"}>选择游戏</option>
    ${supported.filter(id => fidelityGames.has(id)).map(id => `<option value="${id}" data-i18n-skip ${id === game ? "selected" : ""}>${h(fidelityGames.get(id))}</option>`).join("")}
    </select></label>
    <label>校对方式<select name="fidelity_mode">
      <option value="review" ${repair ? "" : "selected"}>仅校对</option>
      <option value="repair" ${repair ? "selected" : ""}>允许一次修正</option>
    </select></label>`;
}

function fidelitySelection(form) {
  const game = form.elements.fidelity_game.value;
  if (!fidelityGames.has(game)) throw new Error("请选择用于对照的游戏。");
  return {game, repair: form.elements.fidelity_mode.value === "repair"};
}

function fidelityState(c) {
  const key = JSON.stringify([packId, c.id, c.after_sha256]);
  if (!fidelityStates.has(key)) fidelityStates.set(key, {open: false, loaded: false, game: "", repair: false});
  return fidelityStates.get(key);
}

function fidelityReportMatches(c, report) {
  return Boolean(report && ((report.case_id === c.id && report.source_sha256 === c.after_sha256)
    || (report.selected_case_id === c.id && report.candidate_sha256 === c.after_sha256)));
}

function rememberFidelity(c, report, open = false) {
  if (!fidelityReportMatches(c, report)) return false;
  const view = fidelityState(c);
  Object.assign(view, {report, loaded: true, game: report.game, open: view.open || open});
  return true;
}

function fidelityFindings(issues, briefIssues, links) {
  const findings = Array.isArray(issues) ? issues : [];
  const unmet = Array.isArray(briefIssues) ? briefIssues : [];
  const refId = id => links.has(id)
    ? `<a data-i18n-skip href="${links.get(id)}" target="_blank" rel="noopener">${h(id)}</a>`
    : `<span data-i18n-skip>${h(id)}</span>`;
  const rows = findings.map(issue => {
    const observations = Array.isArray(issue.reference_observations) ? issue.reference_observations : [];
    const evidence = observations.length
      ? `<details class="fidelity-evidence"><summary><span>截图证据</span> · ${observations.length}</summary>
          <dl>${observations.map(item => `<dt>${refId(item.id)}</dt><dd data-i18n-skip>${h(item.observation)}</dd>`).join("")}</dl></details>`
      : Array.isArray(issue.evidence_ids) && issue.evidence_ids.length
        ? `<small>${issue.evidence_ids.map(refId).join(" · ")}</small>` : "";
    return `<li><p>${observations.length ? '<span class="fidelity-key">画面所见</span> · ' : ""}<span data-i18n-skip>${h(issue.observation || "")}</span></p>
      ${evidence}
      ${issue.inference ? `<p><span class="fidelity-key">差异判断</span> · <span data-i18n-skip>${h(issue.inference)}</span></p>` : ""}
      ${issue.instruction ? `<p class="fidelity-instruction"><span>修正建议</span> · <span data-i18n-skip>${h(issue.instruction)}</span></p>` : ""}</li>`;
  }).join("");
  return `${rows ? `<section class="fidelity-findings"><h5>实机截图对照</h5><ul>${rows}</ul></section>` : ""}
    ${unmet.length ? `<section class="fidelity-findings"><h5>与原始提示词的偏差</h5><ul>${unmet.map(item => `<li>
      <q data-i18n-skip>${h(item.requirement)}</q><p><span class="fidelity-key">画面所见</span> · <span data-i18n-skip>${h(item.observation)}</span></p></li>`).join("")}</ul></section>` : ""}`;
}

function fidelityReview(review, title, links) {
  if (!review) return "";
  return `<section class="fidelity-stage"><h4><span>${h(title)}</span> <small>${h(fidelityVerdicts[review.status] || review.status || "")}</small></h4>
    ${Number.isInteger(review.original_score) && Number.isInteger(review.score) ? `<p class="fidelity-scores"><span>盲评得分</span> · <span>原图</span> ${review.original_score}/100 · <span>修正候选</span> ${review.score}/100</p>` : ""}
    ${review.summary ? `<p data-i18n-skip>${h(review.summary)}</p>` : ""}
    ${fidelityFindings(review.issues, review.brief_issues, links)}
    ${review.original_issues?.length || review.original_brief_issues?.length
      ? `<details class="fidelity-original"><summary>盲评中的原图反馈</summary>${fidelityFindings(review.original_issues, review.original_brief_issues, links)}</details>` : ""}</section>`;
}

function fidelityReportView(c, report) {
  if (!fidelityReportMatches(c, report)) return "";
  const assets = "/api/gameplay-fidelity/artifacts/" + encodeURIComponent(report.id) + "/";
  const artifact = name => h(packUrl(assets + name));
  const sources = Array.isArray(report.sources) ? report.sources : [];
  const links = new Map(sources.filter(source => /^ref-[1-9]$/.test(source.id))
    .map(source => [source.id, artifact(source.id + ".png")]));
  const repairReview = report.confirmation_review?.status === "needs_repair" ? report.confirmation_review : report.initial_review;
  const scope = fidelityScopes[repairReview?.scope];
  const retryTime = Date.parse(report.retry_search_at);
  const transfer = report.annotation_transfer;
  const figures = sources.map(source => {
    const url = typeof source.source_url === "string" && source.source_url.startsWith("https://") && safeUrl(source.source_url);
    const label = source.title || source.author || source.id;
    const witness = report.initial_review?.witnesses?.find(row => row.id === source.id);
    const aspects = witness?.usable && Array.isArray(witness.comparable_aspects)
      ? Object.entries(fidelityAspects).filter(([id]) => witness.comparable_aspects.includes(id)).map(([, name]) => `<span>${name}</span>`)
      : [];
    const referenceImage = links.get(source.id);
    return `<li>${referenceImage ? `<a href="${referenceImage}" target="_blank" rel="noopener" aria-label="打开参考截图">
      <img loading="lazy" src="${referenceImage}" alt=""></a>` : ""}
      <div><small data-i18n-skip>${h(source.id)}</small>
      ${url ? `<a href="${h(url)}" target="_blank" rel="noopener noreferrer" data-i18n-skip>${h(label)}</a>` : `<span data-i18n-skip>${h(label)}</span>`}
      ${aspects.length ? `<small data-fidelity-aspects><span>可比较维度</span> · ${aspects.join(" / ")}</small>` : ""}
      ${witness?.usable === false ? `<small><span>已排除</span> · <span data-i18n-skip>${h(witness.reason)}</span></small>` : ""}</div></li>`;
  }).join("");
  return `<div class="fidelity-report"><strong class="fidelity-outcome" data-fidelity-result>${h(fidelityDecisions[report.status] || report.status)}</strong>
    ${report.error ? `<p role="alert">${h(report.error)}</p>` : ""}
    ${Number.isFinite(retryTime) ? `<p><span>可重新检索的时间</span> · <time datetime="${h(new Date(retryTime).toISOString())}">${h(new Date(retryTime).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit", second: "2-digit"}))}</time></p>` : ""}
    ${figures ? `<h4>实机参考</h4><ul class="fidelity-sources">${figures}</ul>` : ""}
    ${fidelityReview(report.initial_review, "初次对照", links)}
    ${fidelityReview(report.confirmation_review, "实机感独立复核", links)}
    ${report.candidate_sha256 ? `<div class="fidelity-artifacts"><span>${h(scope || "修正候选")}</span>
      <a href="${artifact("source.png")}" target="_blank" rel="noopener">修正前</a>
      <a href="${artifact("candidate.png")}" target="_blank" rel="noopener">修正后</a></div>` : ""}
    ${fidelityReview(report.final_review, "修正后复查", links)}
    ${report.status === "improved" && transfer ? `<p><span>继承的对象标注</span> · ${transfer.preserved_object_ids?.length || 0}
      <br><span>需复核的对象标注</span> · ${transfer.review_object_ids?.length || 0}
      ${transfer.hud_review_required && c.id === report.selected_case_id && !FrameExport.hudReport(c)
        ? "<br><span>需重新读取 HUD</span>" : ""}</p>` : ""}
    ${report.status === "improved" && report.selected_case_id !== c.id
      ? `<button type="button" class="text-btn" data-fidelity-version="${h(report.selected_case_id)}">打开采用的版本</button>` : ""}</div>`;
}

function fidelityPanel(c) {
  if (state.config.gameplay_fidelity_available === undefined || !c.after_sha256) return "";
  return `<details class="inspector-fold" data-fidelity-panel ${fidelityState(c).open ? "open" : ""}>
    <summary>联网实机校对${icon("chevron")}</summary><div data-fidelity-body></div></details>`;
}

function bindFidelityPanel() {
  const c = getCase();
  const panel = $("[data-fidelity-panel]");
  if (!panel || !c) return;
  const view = fidelityState(c), pack = packId;
  const body = $("[data-fidelity-body]", panel);
  const current = () => pack === packId && getCase()?.id === c.id && getCase().after_sha256 === c.after_sha256 && panel.isConnected && panel.open;
  const paint = () => {
    if (!current()) return;
    body.innerHTML = `${fidelityReportView(c, view.report)}
      ${view.loading ? '<p class="fine" role="status">正在读取校对记录…</p>' : ""}
      ${view.error ? `<p class="form-error" role="alert">${h(view.error)}</p>` : ""}
      ${!view.pending && !view.loading && (view.error || view.report?.status === "running") ? '<button type="button" class="text-btn" data-fidelity-read>重新读取报告</button>' : ""}
      <form class="fidelity-form"><fieldset ${view.pending || !state.config.gameplay_fidelity_available ? "disabled" : ""}>
        ${fidelityOptions(view.game, view.repair)}
        <button class="btn secondary" type="submit" data-fidelity-run>运行联网校对</button>
      </fieldset></form>
      ${view.pending ? '<p class="fine" role="status">正在检索截图并校对画面…</p>' : ""}
      ${!state.config.gameplay_fidelity_available ? '<button class="text-btn" type="button" data-act="api-settings">打开 API 与模型设置</button>' : ""}`;
    const form = $("form", body);
    const reread = $("[data-fidelity-read]", body);
    if (reread) reread.onclick = () => { view.loaded = false; open(); };
    form.onchange = () => {
      view.game = form.elements.fidelity_game.value;
      view.repair = form.elements.fidelity_mode.value === "repair";
    };
    form.onsubmit = async event => {
      event.preventDefault();
      if (view.pending || !current() || !state.config.gameplay_fidelity_available) return;
      const options = fidelitySelection(form);
      Object.assign(view, options, {pending: true, error: ""});
      paint();
      try {
        const {case: saved, report} = await post("/api/gameplay-fidelity", {case_id: c.id, after_sha256: c.after_sha256, ...options});
        if (!fidelityReportMatches(c, report) || !saved || saved.id !== report.selected_case_id || !fidelityReportMatches(saved, report))
          throw new Error("校对结果与当前版本不匹配，请重新打开报告。");
        Object.assign(view, {report, loaded: true});
        if (pack === packId && saved.id !== c.id) {
          state.cases = [saved, ...state.cases.filter(row => row.id !== saved.id)];
          rememberFidelity(saved, report, true);
          const task = taskForCase(c.id);
          if (task && !task.case_ids.includes(saved.id)) {
            rememberTask({...task, case_ids: [...task.case_ids, saved.id], latest_case_id: saved.id});
            const versions = $(".task-revisions");
            if (versions && state.taskId === task.id)
              versions.outerHTML = taskVersionsView(getTask(), state.cases, state.activeId);
          }
        }
      } catch (error) { view.error = error.message; }
      finally { view.pending = false; }
      refreshVisible();
    };
    const version = $("[data-fidelity-version]", body);
    if (version) version.onclick = () => selectCase(version.dataset.fidelityVersion);
  };
  const refreshVisible = () => {
    if (current()) paint();
    else if (pack === packId && getCase()?.id === c.id && !panel.isConnected) bindFidelityPanel();
  };
  async function open() {
    if (!current()) return;
    paint();
    if (view.loaded || view.pending || view.loading) return;
    view.error = "";
    view.loading = true;
    paint();
    try {
      const {report} = await api("/api/gameplay-fidelity/" + encodeURIComponent(c.id), {cache: "no-store"});
      if (!view.pending && !view.loaded) {
        if (report && !fidelityReportMatches(c, report)) throw new Error("校对结果与当前版本不匹配，请重新打开报告。");
        view.report = report;
        view.game ||= report?.game || "";
        view.loaded = true;
      }
    } catch (error) { if (!view.pending && !view.loaded) view.error = error.message; }
    finally { view.loading = false; }
    refreshVisible();
  }
  panel.ontoggle = () => {
    if (!panel.isConnected) return;
    view.open = panel.open;
    if (panel.open) open();
  };
  if (panel.open) open();
}
