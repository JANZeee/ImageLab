"use strict";

const historicalGenerationProviders = {local: "本地扩散模型", openai: "OpenAI", gemini: "Gemini", codex_imagegen: "Codex ImageGen"};
const scenePromptLimit = 8000;
const scenePageNames = {main_menu:"主菜单", settings:"设置页面", shop:"商城或采购", results:"结算页面",
  selection:"选择页面", gameplay:"游玩画面", unknown:"待识别页面"};
const cs2PageNames={"01-main-menu":"CS2 主菜单","02-matchmaking":"匹配队列","03-premier-veto":"Premier 地图选择",
  "04-loadout":"赛前配装","05-inventory-inspect":"库存物品检视","06-settings":"音频设置","07-buy-menu":"局内购买",
  "08-live-round":"第一人称对局","09-scoreboard":"局内记分板","10-match-results":"赛后结算"};
FrameI18n.add({"CS2 主菜单":"CS2 main menu","匹配队列":"Matchmaking queue","Premier 地图选择":"Premier map pick",
  "赛前配装":"Pre-match loadout","库存物品检视":"Inventory inspect","音频设置":"Audio settings","局内购买":"In-round buy menu",
  "第一人称对局":"First-person round","局内记分板":"In-match scoreboard","赛后结算":"Post-match results",
  "CS2 页面校对":"CS2 page audit","独立实机来源":"Independent gameplay source","核对页面与数字归属":"Check page and numeric owners",
  "同页型校对中…":"Checking the page and numeric owners…","打开校对原图":"Open audit screenshot",
  "归属错误":"Wrong owner","字形未确认":"Unconfirmed reading","归属待核对":"Uncertain owner",
  "诊断并修复":"Diagnose and repair","正在反馈修复…":"Checking and repairing…","修复采用":"Repair accepted",
  "保留原图":"Original pixels retained","局部图像修复":"Local image repair","价格标签校正":"Price label corrections",
  "绘图次数":"Image calls","校对后自动修复（最多再绘一次）":"Repair after review (up to one additional image call)",
  "修复仅更新标签或局部像素，最多绘图一次。":"Updates labels or local pixels, with at most one image call.",
  "验收清单":"Acceptance checklist","命中游戏记忆":"Game memory hit","自动匹配实机参考":"Find a game reference",
  "优先使用同游戏和页面的已有截图。缺图时从支持的公开来源查找，找不到就按文字生成。":"Uses a matching game and page from the library first. When missing, checks supported public sources, then falls back to text.",
  "库内已登记":"Registered in library","本地缓存命中":"Local cache hit","联网核实并缓存":"Verified online and cached",
  "缺图时联网补充，成图后用独立实机图校对。":"Finds a missing reference online and checks the result against a separate gameplay capture.",
  "匹配具体界面":"Match a specific screen",
  "数字归属":"Numeric ownership","未读取 HUD":"HUD unavailable","同页型自动参考":"Automatic page reference"});
const sceneFieldNames = {
  menu_title:"菜单标题", menu_entry:"菜单项", selected_entry:"选中的菜单项", result_heading:"结算标题",
  participant:"参赛者", rank:"名次", score_or_time:"得分或用时", option_label:"设置项名称", option_value:"设置项的值",
  selected_tab:"选中的标签页", item_name:"商品名", item_price:"商品价格", selected_item:"选中的商品", available_currency:"可用货币",
  choice_name:"选项名称", selected_choice:"当前选项", choice_attribute:"选项属性", action_button:"操作按钮",
  visible_status:"状态信息", world_object:"场景对象", native_readout:"界面读数",
  lap:"圈数", position:"比赛名次", item_slot:"道具栏", kart:"赛车", racer_name:"车手名", finish_time:"完赛时间",
  vehicle_name:"车辆名称", purchase_cost:"购买费用", running_cost:"运行费用", vehicle_speed:"车速", date:"日期",
  company_funds:"公司资金", vehicle:"车辆", station:"车站", unit_type:"单位类型", recruit_cost:"招募费用",
  available_gold:"可用金币", selected_unit:"选中的单位", turn:"回合", gold:"金币", health:"生命值", experience:"经验值",
};

function scenePlanOverride(form) {
  const game = form.elements.plan_game?.value.trim();
  const page = form.elements.plan_page?.value;
  const subtype=form.elements.plan_subtype?.value;
  if (subtype && !form.elements.plan_subtype.disabled) return {page_plan_override:{game:"cs2",page_subtype:subtype}};
  return game || page ? {page_plan_override: {...(game ? {game} : {}), ...(page ? {page_type: page} : {})}} : {};
}

function referenceReason(selection) {
  if (!selection?.reason) return "";
  const fallback = selection.status === "no_match";
  const reason = selection.reason + (fallback ? " 本次使用纯文字生成。" : "");
  if (selection.reason_en) FrameI18n.add({[reason]: selection.reason_en + (fallback ? " Using text-only generation." : "")});
  return reason;
}

function generationDetails(c) {
  const record = c.generation;
  if (!record || c.source_kind !== "generated_scene") return "";
  const provider = historicalGenerationProviders[record.provider] || record.provider;
  const reference = record.reference && mediaUrl(c.reference_url);
  const selection = record.reference_selection;
  const reason = referenceReason(selection);
  const sourceUrl = selection?.source_url && /^https?:\/\//i.test(selection.source_url) && safeUrl(selection.source_url);
  return `<details class="inspector-fold"><summary>生成记录${icon("chevron")}</summary>
    <dl class="meta-list"><dt>生成引擎</dt><dd>${h(provider)}</dd>
    <dt>图像模型</dt><dd data-i18n-skip>${h(record.model)}</dd>
    ${record.page_plan ? `<dt>生成页型</dt><dd>${h(cs2PageNames[record.page_plan.page_subtype] || scenePageNames[record.page_plan.page_type] || "待识别页面")}</dd>` : ""}
    ${record.game_memory ? `<dt>游戏记忆</dt><dd><span data-i18n-skip>${h(fidelityGames.get(record.game_memory.game) || record.game_memory.game)}</span>
      ${record.game_memory.source_hashes.length ? ` · <span>实机来源</span> × ${record.game_memory.source_hashes.length}` : ""}
      ${record.game_memory.check_hashes?.length ? ` · <span>历史复读问题</span> × ${record.game_memory.check_hashes.length}` : ""}</dd>` : ""}
    ${record.people_guide ? "<dt>人物布局</dt><dd>已附加轮廓图</dd>" : ""}
    ${record.aspect_ratio ? `<dt>画面比例</dt><dd>${h(record.aspect_ratio)}</dd>` : ""}
    ${Number.isInteger(record.seed) ? `<dt>随机种子</dt><dd>${h(record.seed)}</dd>` : ""}</dl>
    ${reference ? `<a class="scene-saved-reference" href="${h(reference)}" target="_blank" rel="noopener"><img alt="" loading="lazy" src="${h(reference)}"><span>查看生成参考图</span></a>` : ""}
    ${reason ? `<section class="brief"><h3 class="side-label">选图记录</h3><p>${h(reason)}</p>
      ${selection.selected_id ? `<code data-i18n-skip>${h(selection.selected_id)}</code>` : ""}
      ${sourceUrl ? `<a href="${h(sourceUrl)}" target="_blank" rel="noopener noreferrer">查看截图来源</a>` : ""}</section>` : ""}
    </details>`;
}

function cs2AuditPanel(c) {
  if (!state.config.cs2_page_audit_available || c.generation?.page_plan?.game !== "cs2") return "";
  const r=c.cs2_page_audit, f=r?.reference;
  const feedback=c.cs2_feedback_report;
  const repair=state.config.cs2_feedback_available && ["02-matchmaking","07-buy-menu"].includes(c.generation.page_plan.page_subtype);
  const url=f?.source_url && safeUrl(f.source_url);
  const image=f?.preview_url && mediaUrl(f.preview_url)+(packId && packId!=="base" ? "?pack="+encodeURIComponent(packId) : "");
  const findings=(r?.numeric_checks || []).filter(row=>row.status!=="supported");
  const names={wrong_owner:"归属错误",unconfirmed_reading:"字形未确认",uncertain:"归属待核对"};
  return `<details class="inspector-fold" data-cs2-audit><summary>CS2 页面校对${icon("chevron")}</summary>
    ${r ? `<p>${h(cs2PageNames[r.page_subtype] || r.page_subtype)} · ${h({passed:"符合",needs_review:"待复核",inconclusive:"证据不足"}[r.status] || "")}</p>
    <p class="form-help" data-i18n-skip>${h(r.layout.evidence)}</p>
    ${url ? `<a href="${h(url)}" target="_blank" rel="noopener noreferrer">独立实机来源</a>` : ""}
    ${image ? ` · <a href="${h(image)}" target="_blank" rel="noopener">打开校对原图</a>` : ""}
    ${f?.limitations ? `<p class="form-help" data-i18n-skip>${h(f.limitations)}</p>` : ""}
    <p class="fine"><span>数字归属</span> · ${r.hud_available ? (r.numeric_checks.length-findings.length)+"/"+r.numeric_checks.length : "未读取 HUD"}</p>
    ${findings.length ? `<ul class="pubg-evidence">${findings.map(row=>`<li><strong data-i18n-skip>${h(row.claim[0])} · ${h(row.claim[2])}</strong><small>${h(names[row.status] || "待复核")}</small><p data-i18n-skip>${h(row.evidence)}</p></li>`).join("")}</ul>` : ""}` : ""}
    ${c.cs2_page_audit_error ? `<p role="status">${h(c.cs2_page_audit_error)}</p>` : ""}
    <button type="button" class="text-btn" data-act="cs2-page-audit">核对页面与数字归属</button>
    ${repair ? `<section><p class="fine">修复仅更新标签或局部像素，最多绘图一次。</p>
      ${feedback ? `<p><strong>${h(feedback.visual_decision==="pixels_adopted"?"修复采用":"保留原图")}</strong> · <span>绘图次数</span> ${h(feedback.draw_calls)}/1</p>
        <p><span>价格标签校正</span> ${h((feedback.label_trace?.changes||[]).filter(x=>x.status==="applied").length)}</p>
        <p class="form-help" data-i18n-skip>${h((feedback.visual_after||feedback.visual_before)?.evidence||"")}</p>` : ""}
      ${c.cs2_feedback_error?`<p role="status">${h(c.cs2_feedback_error)}</p>`:""}
      <button type="button" class="text-btn" data-act="cs2-feedback">诊断并修复</button></section>` : ""}</details>`;
}

function sceneGenerationModal(current = getCase(), taskId = null, useCurrentReference = false) {
  const config = state.config.scene_generation;
  if (!config?.providers?.gemini) {
    modal("生成场景", '<p class="form-help">请更新并重启本地工作台服务，以启用整幅场景生成。</p>');
    return;
  }
  const presets = Array.isArray(config.presets) ? config.presets : [];
  const library = config.reference_policies?.includes("auto");
  const startWithImage = Boolean(current && useCurrentReference);
  const translations = {};
  for (const preset of presets) {
    if (preset.title_en) translations[preset.title] = preset.title_en;
    const ref = preset.reference;
    if (ref?.observation && ref.observation_en) translations[ref.observation] = ref.observation_en;
  }
  FrameI18n.add(translations);
  modal("生成场景", `<form id="scene-generator">
    <div class="scene-template-row"><label>场景模板<select name="preset_id"><option value="">自定义场景</option>
      ${presets.map(p => `<option value="${h(p.id)}">${h(p.title)}</option>`).join("")}</select></label>
      <label hidden>描述版本<select name="prompt_version"><option value="full">完整描述</option><option value="short">简短描述</option><option value="draft" hidden>我的修改</option></select></label></div>
    <details id="scene-reference" class="scene-option" hidden><summary>模板参考资料</summary><div></div></details>
    <label>项目名称（可选）<input name="title" class="input" maxlength="160" placeholder="留空使用创建时间"></label>
    <label>场景描述<textarea name="prompt" class="input" rows="6" required aria-describedby="scene-prompt-count" placeholder="描述场景中的地点、人物、视角、光照和界面元素。"></textarea></label>
    <div class="scene-prompt-count fine" id="scene-prompt-count"></div>
    ${config.plan_preview ? `<details id="scene-plan" class="scene-option" hidden>
      <summary><strong>生成计划</strong> · <span data-plan-status aria-live="polite"></span><span data-person-summary></span></summary>
      <p class="form-help" data-plan-fields></p>
      <div class="scene-template-row"><label>游戏名称<input class="input" name="plan_game" list="plan-game-names" maxlength="80" placeholder="自动识别"></label>
      <datalist id="plan-game-names">${[...fidelityGames.values(), "Forza Horizon 5", "League of Legends"].map(name => `<option value="${h(name)}"></option>`).join("")}</datalist>
      <label>页面类型<select name="plan_page"><option value="">自动识别</option>
      ${Object.entries(scenePageNames).map(([value, label]) => `<option value="${value}">${h(label)}</option>`).join("")}</select></label></div>
      <label data-cs2-page hidden>匹配具体界面<select name="plan_subtype" disabled><option value="">自动识别</option>${Object.entries(cs2PageNames).map(([id,label])=>`<option value="${id}">${h(label)}</option>`).join("")}</select></label>
      <button type="button" class="text-btn" data-plan-reset hidden>恢复自动识别</button>
      ${config.people_planning ? '<div data-person-plan hidden></div>' : ""}</details>` : ""}
    <div class="scene-input-row">
      <fieldset class="scene-mode"><legend>生成方式</legend>
        <div class="scene-mode-choices">
          <label><input type="radio" name="reference_mode" value="text" ${startWithImage ? "" : "checked"}><span>纯文本</span></label>
          <label><input type="radio" name="reference_mode" value="image" ${startWithImage ? "checked" : ""}><span>使用参考图</span></label>
        </div>
      </fieldset>
      <label>画面比例<select name="aspect_ratio"><option value="3:2">3:2</option><option value="16:9">16:9</option></select></label></div>
    <div id="scene-image-reference" hidden>
      <label>参考图来源<select name="reference_frame" disabled>
        <option value="upload">上传参考图</option>
        ${current ? `<option value="after" ${startWithImage ? "selected" : ""}>${singleFrameLabel(current) || "当前案例成图"}</option>` : ""}
        ${current && !singleFrameLabel(current) ? '<option value="before">当前案例原图</option>' : ""}
        ${library ? `<option value="auto">${config.enhanced_harness ? "自动匹配实机参考" : "从图库自动匹配"}</option>` : ""}
      </select></label>
      ${library && config.enhanced_harness ? '<p class="form-help" data-lookup-hint hidden>优先使用同游戏和页面的已有截图。缺图时从支持的公开来源查找，找不到就按文字生成。</p>' : ""}
      ${library ? '<div id="library-reference" hidden><button type="button" class="text-btn">预览匹配</button><small class="form-help" data-cs2-mode-note hidden>缺图时联网补充，成图后用独立实机图校对。</small><p class="form-help" role="status"></p></div>' : ""}
      ${state.config.cs2_feedback_available ? '<label data-feedback-choice class="check-option" hidden><input name="cs2_feedback" type="checkbox" checked disabled>校对后自动修复（最多再绘一次）</label>' : ''}
      <label id="reference-upload" hidden>参考图文件<input name="reference_image" class="input" type="file" accept="image/png,image/jpeg,image/webp" disabled></label>
      <img id="scene-input-preview" alt="生成参考图预览" hidden>
    </div>
    ${state.config.game_memory_available ? '<label class="check-option"><input type="checkbox" name="use_game_memory" checked>使用匹配的游戏记忆</label>' : ""}
    ${state.config.pubg_validation_available || state.config.gameplay_fidelity_available ? `<fieldset id="scene-post-checks" hidden><legend>生成后检查</legend>
    ${state.config.pubg_validation_available ? '<div data-pubg-generation hidden><label class="check-option"><input type="checkbox" name="pubg_validation">PUBG 专项验证</label><p class="form-help">使用一次视觉复查，无需重绘。</p></div>' : ""}
    ${state.config.gameplay_fidelity_available ? `<label class="check-option"><input type="checkbox" name="fidelity_enabled">联网对照实机截图</label>
      <fieldset class="scene-fidelity-options" hidden disabled><div class="scene-template-row">${fidelityOptions()}</div>
      <p class="form-help">对照玩家实机截图。允许修正时，可执行一次局部修改或整图重绘。</p></fieldset>` : ""}</fieldset>` : ""}
    ${state.config.frame_annotations_available ? annotationRequestFields() : ""}
    <div class="scene-model"><span id="scene-provider-status" role="status"></span>
      <button type="button" id="scene-recheck" class="text-btn" hidden>重新检查配置</button></div>
    <p class="form-help">${state.config.hud_reader_revision ? "保留游戏原生 HUD，读数和坐标单独保存。" : "Gemini 生成横向图像后，将自动核对场景描述与成图。"}</p>
    ${modelProgress("正在等待模型生成场景…")}${formEnd("生成场景")}</form>`);
  const form = $("#scene-generator");
  if (form.elements.annotation_mode) bindAnnotationRequest(form);
  if (config.hud_planning && config.native_hud) form.dataset.hudPlanning = "1";
  const {prompt, preset_id: picker, prompt_version: version} = form.elements;
  const pubg = form.elements.pubg_validation;
  let pubgPreference = true;
  if (pubg) pubg.onchange = () => { pubgPreference = pubg.checked; };
  const toggle = form.elements.fidelity_enabled;
  let fidelityManual = false;
  const syncFidelity = () => {
    const options = $(".scene-fidelity-options", form);
    options.hidden = options.disabled = !toggle.checked;
    $(".model-progress [role=status]", form).textContent = toggle.checked
      ? "正在生成并校对游戏画面…" : "正在等待模型生成场景…";
  };
  if (toggle) {
    toggle.onchange = () => { fidelityManual = true; syncFidelity(); };
    form.elements.fidelity_game.onchange = () => { fidelityManual = true; };
  }
  form.referenceCase = current;
  if (library) form.dataset.referenceLibrary = "1";
  if (taskId) form.dataset.taskId = taskId;
  const {reference_frame: referenceFrame, reference_image: referenceFile} = form.elements;
  const imageOptions = $("#scene-image-reference", form);
  const lookup = $("#library-reference", form);
  const lookupButton = lookup && $("button", lookup);
  let previewVersion = 0;
  if (lookupButton) lookupButton.onclick = async () => {
    const version = ++previewVersion;
    const note = $("[role=status]", lookup);
    const preview = $("#scene-input-preview", form);
    lookupButton.disabled = true;
    preview.hidden = true;
    preview.removeAttribute("src");
    note.textContent = "正在匹配参考图…";
    try {
      const options = config.enhanced_harness ? {
        aspect_ratio: form.elements.aspect_ratio.value,
        use_game_memory: form.elements.use_game_memory?.checked !== false,
      } : {};
      const result = await post("/api/generations/reference-preview", {prompt: prompt.value, ...options, ...scenePlanOverride(form)});
      if (version !== previewVersion || !form.isConnected) return;
      const planned = cs2PageNames[result.page_plan?.page_subtype] || scenePageNames[result.page_plan?.page_type];
      const cache = {memory_hit:"命中游戏记忆",library_hit:"库内已登记",cache_hit:"本地缓存命中",online_filled:"联网核实并缓存"}[result.selection?.cache_status];
      note.innerHTML = (planned ? `<span>生成页型</span> · <span data-preview-page>${h(planned)}</span><br>` : "") +
        `<span data-preview-reason>${h(referenceReason(result.selection))}</span>`+(cache?` · <span>${h(cache)}</span>`:"");
      const source = result.selection?.source_url;
      if (source && /^https:\/\//i.test(source) && safeUrl(source)) {
        note.innerHTML += ` · <a href="${h(safeUrl(source))}" target="_blank" rel="noopener noreferrer">查看截图来源</a>`;
      }
      if (result.preview_url) {
        preview.src = result.preview_url;
        preview.hidden = false;
      }
    } catch (error) {
      if (version === previewVersion && form.isConnected) note.textContent = error.message;
    } finally {
      if (version === previewVersion) lookupButton.disabled = false;
    }
  };
  async function syncReference() {
    const version = ++previewVersion;
    const preview = $("#scene-input-preview", form);
    const usingImage = form.elements.reference_mode.value === "image";
    imageOptions.hidden = referenceFrame.disabled = !usingImage;
    const frame = usingImage ? referenceFrame.value : "";
    syncFeedback();
    if (lookup) {
      lookup.hidden = frame !== "auto";
      const hint = $("[data-lookup-hint]",form);
      if (hint) hint.hidden = lookup.hidden;
      lookupButton.disabled = !prompt.value.trim() || [...prompt.value].length > scenePromptLimit;
      $("[role=status]", lookup).textContent = "";
    }
    const upload = frame === "upload";
    referenceFile.closest("label").hidden = !upload;
    referenceFile.disabled = !upload;
    referenceFile.required = upload;
    preview.hidden = true;
    preview.removeAttribute("src");
    formError("");
    try {
      let url;
      if (upload && referenceFile.files.length) url = await asDataURL(validateUpload(referenceFile.files[0]));
      if (frame === "before" || frame === "after") url = mediaUrl(current?.[frame + "_url"]);
      if (url && version === previewVersion && form.isConnected) {
        preview.src = url;
        preview.hidden = false;
      }
    } catch (error) {
      if (version === previewVersion && form.isConnected) formError(error.message);
    }
  }
  for (const mode of form.elements.reference_mode) mode.onchange = syncReference;
  referenceFrame.onchange = referenceFile.onchange = syncReference;
  if (form.elements.use_game_memory) form.elements.use_game_memory.onchange = syncReference;
  syncReference();
  const status = $("#scene-provider-status", form);
  const recheck = $("#scene-recheck", form);
  const commit = $("[type=submit]", form);

  function updateProvider() {
    const selected = state.config.scene_generation.providers.gemini;
    const model = selected?.model ? `<code data-i18n-skip>${h(selected.model)}</code>` : "";
    if (selected?.available) {
      status.innerHTML = `<span>已配置</span> ${model}`;
    } else {
      status.innerHTML = `<span>尚未配置</span> ${model}<br><button type="button" class="text-btn" data-act="api-settings">打开 API 与模型设置</button>`;
    }
    recheck.hidden = Boolean(selected?.available);
    commit.disabled = !selected?.available;
  }
  const drafts = new Map();
  let preset;
  function syncChecks() {
    const correction = scenePlanOverride(form).page_plan_override || {};
    const gameText = correction.game || prompt.value;
    const gameplay = !correction.page_type || ["gameplay", "unknown"].includes(correction.page_type);
    if (toggle && !fidelityManual) {
      const game = gameplay && inferFidelityGame(gameText, state.config.gameplay_fidelity_games || []);
      form.elements.fidelity_game.value = game;
      // CS2 auto mode uses its independent page witness. A new text-only session stays text-only.
      toggle.checked = Boolean(game) && game !== "cs2";
      syncFidelity();
    }
    if (pubg) {
      const available = gameplay && mentionsPubg(gameText);
      pubg.closest("[data-pubg-generation]").hidden = !available;
      pubg.disabled = !available;
      pubg.checked = available && pubgPreference;
    }
    const checks = $("#scene-post-checks", form);
    if (checks) checks.hidden = !toggle && (!pubg || pubg.disabled);
  }
  const planPanel = $("#scene-plan", form);
  const peoplePanel = planPanel && config.people_planning && $("[data-person-plan]", planPanel);
  let timer, planVersion = 0;
  function syncPlan() {
    if (!planPanel) return;
    const serial = ++planVersion;
    if (peoplePanel) {
      peoplePanel.hidden = true;
      form.personLayout = null;
      $("[data-person-summary]", planPanel).textContent = "";
    }
    form.dataset.feedbackPage = "";
    syncFeedback();
    clearTimeout(timer);
    const brief = prompt.value.trim();
    planPanel.hidden = !brief || [...prompt.value].length > scenePromptLimit;
    if (planPanel.hidden) return;
    const correction = scenePlanOverride(form);
    $("[data-plan-reset]", planPanel).hidden = !correction.page_plan_override;
    const status = $("[data-plan-status]", planPanel);
    const fields = $("[data-plan-fields]", planPanel);
    status.textContent = "识别中…";
    fields.textContent = "";
    timer = setTimeout(async () => {
      if (!form.isConnected || serial !== planVersion) return;
      try {
        const preview = {prompt: brief, ...correction};
        if (peoplePanel) preview.aspect_ratio = form.elements.aspect_ratio.value;
        const {page_plan: plan, people_plan: people, acceptance_plan: checklist} = await post("/api/generations/plan-preview", preview);
        if (!form.isConnected || serial !== planVersion) return;
        form.dataset.feedbackPage=plan.game==="cs2" ? plan.page_subtype || "" : "";
        syncFeedback();
        const name = plan.game === "fh5" ? "Forza Horizon 5" : plan.game === "lol" ? "League of Legends" : fidelityGames.get(plan.game) || plan.game;
        const targets = plan.fields.map(field => `<span>${h(sceneFieldNames[field] || field)}</span>`);
        status.innerHTML = [name ? `<span data-i18n-skip>${h(name)}</span>` : "<span>游戏待识别</span>",
          `<span>${h(cs2PageNames[plan.page_subtype] || scenePageNames[plan.page_type])}</span>`,
          ...targets.slice(0, people?.targets?.length ? 0 : 2),
          ...(correction.page_plan_override ? ["<span>已手动调整</span>"] : [])].join(" · ");
        const sub=form.elements.plan_subtype;
        sub.closest("label").hidden = sub.disabled = plan.game !== "cs2";
        const note=$("[data-cs2-mode-note]",form);
        if (note) note.hidden=!plan.page_subtype;
        const modes = {scene:"全场景", visible_world:"可见场景区域", not_applicable:"不适用"};
        fields.innerHTML = `<span>待核对字段</span> · ${targets.join(" / ") || "<span>按成图识别</span>"}<br>
          <span>相对深度</span> · <span>${h(modes[plan.modalities.depth])}</span>　<span>分割</span> · <span>${h(modes[plan.modalities.semantic])}</span>`;
        if (checklist?.items?.length) {
          fields.innerHTML += `<br><span>验收清单</span> · ${checklist.items.length}${checklist.truncated ? "+" : ""}
            <span class="acceptance-brief" data-i18n-skip>${checklist.items.map((x,i)=>`<span>${i+1}. ${h(x.text)}</span>`).join("")}</span>`;
        }
        if (peoplePanel && ["gameplay", "unknown"].includes(plan.page_type)) {
          form.personLayout = bindPersonPlan(peoplePanel, $("[data-person-summary]", planPanel), people, preview.aspect_ratio);
        }
      } catch (error) {
        if (form.isConnected && serial === planVersion) { status.textContent = "预览暂不可用"; fields.textContent = error.message; }
      }
    }, 260);
  }
  function syncFeedback() {
    const input=form.elements.cs2_feedback;
    if (!input) return;
    const show=form.elements.reference_mode.value==="image" && form.elements.reference_frame.value==="auto" &&
      ["02-matchmaking","07-buy-menu"].includes(form.dataset.feedbackPage);
    input.disabled=!show;
    input.closest("label").hidden=!show;
  }
  if (planPanel) {
    if (peoplePanel) form.elements.aspect_ratio.onchange = () => {
      syncPlan();
      if (!referenceFrame.disabled && referenceFrame.value === "auto") syncReference();
    };
    const changed = () => {
      fidelityManual = false;
      syncChecks();
      syncPlan();
      if (!referenceFrame.disabled && referenceFrame.value === "auto") syncReference();
    };
    form.elements.plan_subtype.onchange = changed;
    form.elements.plan_game.oninput = form.elements.plan_page.onchange = () => {
      form.elements.plan_subtype.value = "";
      changed();
    };
    $("[data-plan-reset]", planPanel).onclick = () => {
      form.elements.plan_game.value = form.elements.plan_page.value = form.elements.plan_subtype.value = "";
      changed();
    };
  }
  function syncPrompt() {
    syncChecks();
    syncPlan();
    $("#scene-prompt-count", form).textContent = `${[...prompt.value].length} / ${scenePromptLimit}`;
    if (!referenceFrame.disabled && referenceFrame.value === "auto") syncReference();
    if (!preset?.prompt_short) return;
    if (prompt.value === preset.prompt) version.value = "full";
    else if (prompt.value === preset.prompt_short) version.value = "short";
    else {
      drafts.set(preset.id, prompt.value);
      version.value = "draft";
    }
    $("option[value=draft]", version).hidden = !drafts.has(preset.id);
  }
  picker.onchange = () => {
    if (planPanel) form.elements.plan_game.value = form.elements.plan_page.value = "";
    if (!preset?.prompt_short) drafts.set(preset?.id || "", prompt.value);
    preset = presets.find(p => p.id === picker.value);
    version.closest("label").hidden = !preset?.prompt_short;
    prompt.value = preset?.prompt_short ? preset.prompt : drafts.get(picker.value) ?? preset?.prompt ?? "";
    const ref = preset?.reference;
    const link = ref?.url && /^https:\/\//i.test(ref.url) && safeUrl(ref.url);
    const reference = $("#scene-reference", form);
    reference.hidden = !link;
    $("div", reference).innerHTML = link ? `<a href="${h(link)}" target="_blank" rel="noopener noreferrer" data-i18n-skip>${h([ref.game, ref.image].filter(Boolean).join(" · "))}</a><p>${h(ref.observation)}</p>` : "";
    syncPrompt();
    formError("");
    prompt.focus();
  };
  version.onchange = () => {
    if (!preset?.prompt_short) return;
    const texts = {full: preset.prompt, short: preset.prompt_short, draft: drafts.get(preset.id)};
    prompt.value = texts[version.value];
    syncPrompt();
    formError("");
    prompt.focus();
  };
  prompt.oninput = syncPrompt;
  recheck.onclick = async () => {
    recheck.disabled = commit.disabled = true;
    formError("");
    try {
      const refreshed = await api("/api/config");
      if (!form.isConnected || !dialog.open) return;
      if (!refreshed.scene_generation?.providers?.gemini) throw new Error("请更新并重启本地工作台服务，以启用整幅场景生成。");
      state.config.scene_generation = refreshed.scene_generation;
      updateProvider();
    } catch (error) { if (form.isConnected && dialog.open) formError(error.message); }
    finally {
      recheck.disabled = false;
      commit.disabled = !state.config.scene_generation.providers.gemini?.available;
    }
  };
  updateProvider();
  syncPrompt();
}

async function submitSceneGeneration(form) {
  const prompt = form.elements.prompt.value;
  if (!prompt.trim() || [...prompt].length > scenePromptLimit) throw new Error("场景提示词需要 1–8000 个字符。");
  const title = form.elements.title.value.trim();
  const preset = form.elements.preset_id.value;
  const payload = {prompt, provider: "gemini", aspect_ratio: form.elements.aspect_ratio.value, ...scenePlanOverride(form)};
  if (form.elements.annotation_mode) payload.annotation_request = readAnnotationRequest(form);
  const layout = form.personLayout?.();
  if (layout !== undefined) payload.people_layout = layout;
  if (form.personLayout && form.elements.people_guide?.checked) payload.people_guide = true;
  if (form.dataset.hudPlanning === "1") payload.plan_hud = true;
  if (form.elements.use_game_memory && !form.elements.use_game_memory.checked) payload.use_game_memory = false;
  if (form.dataset.taskId) payload.task_id = form.dataset.taskId;
  if (title) payload.title = title;
  if (preset) payload.preset_id = preset;
  const frame = form.elements.reference_mode.value === "image" ? form.elements.reference_frame.value : "";
  let referenceKey = null;
  if (frame === "auto") {
    payload.reference_policy = "auto";
    if (form.elements.cs2_feedback?.checked && !form.elements.cs2_feedback.disabled) payload.cs2_feedback=true;
  } else if (!frame && form.dataset.referenceLibrary) {
    payload.reference_policy = "none";
  } else if (frame === "upload") {
    const file = validateUpload(form.elements.reference_image.files[0]);
    const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", await file.arrayBuffer()));
    referenceKey = [...hash].map(n => n.toString(16).padStart(2, "0")).join("");
    payload.reference = {frame, source_image: await asDataURL(file)};
  } else if (frame === "after" || frame === "before") {
    const c = form.referenceCase;
    referenceKey = payload.reference = {frame, case_id: c.id, source_sha256: c[frame + "_sha256"]};
  }
  // Keep upload bytes out of the DOM. Identical parameters and source reuse the request after a lost reply.
  const signature = JSON.stringify({...payload, reference: referenceKey});
  if (form.elements.pubg_validation?.checked && !form.elements.pubg_validation.disabled) payload.pubg_validation = true;
  if (form.elements.fidelity_enabled?.checked) payload.fidelity = fidelitySelection(form);
  if (form.dataset.requestSignature !== signature) {
    form.dataset.requestId = [...crypto.getRandomValues(new Uint8Array(16))].map(n => n.toString(16).padStart(2, "0")).join("");
    form.dataset.requestSignature = signature;
  }
  try {
    const result = await postModelEdit(form, "/api/generations", {...payload, request_id: form.dataset.requestId});
    if (!result.case?.id) throw new Error("服务返回了无效的数据，请刷新后重试。");
    return result;
  } catch (error) {
    // The server remembers a completed provider failure. An explicit retry starts a new attempt.
    if ([502, 503].includes(error.status)) delete form.dataset.requestSignature;
    if (error.status === 400 || error.status === 503) $("#scene-recheck", form).hidden = false;
    throw error;
  }
}
