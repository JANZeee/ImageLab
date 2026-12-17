"use strict";

const apiRoleGroups = {
  image: {title: "图像模型", roles: {generation: "整图生成", edit: "图像编辑", removal: "对象去除"}},
  vision: {title: "视觉理解模型", roles: {planner: "空间规划", review: "结果审查", recheck: "独立复查"}},
};

function apiRoleFields(snapshot, draft = {}) {
  return Object.entries(apiRoleGroups).map(([kind, group]) => {
    const available = snapshot.models[kind];
    const fields = Object.entries(group.roles).map(([role, label]) => {
      const active = available.length || !snapshot.connections ? snapshot.roles[role] || "" : "";
      const selected = available.includes(draft[role]) ? draft[role] : active;
      const current = !available.includes(selected) && selected
        ? `<option value="" disabled selected data-i18n-skip>${h(selected)}</option>` : "";
      const options = available.map(id => `<option value="${h(id)}" data-i18n-skip ${selected === id ? "selected" : ""}>${h(id)}</option>`).join("");
      const empty = !current && !available.includes(selected) ? '<option value="" selected disabled>选择模型</option>' : "";
      return `<label for="api-role-${role}">${label}<select id="api-role-${role}" data-api-role="${role}" ${available.length ? "" : "disabled"}>
        ${current}${empty}${options}</select></label>`;
    }).join("");
    const unavailable = snapshot.models.vision.length && !available.length
      ? '<p class="api-role-note">此密钥没有可选的兼容模型。</p>' : "";
    return `<div class="api-role-group"><h4>${group.title}</h4>${fields}${unavailable}</div>`;
  }).join("");
}

function apiConnectionLabel(snapshot) {
  if (snapshot.verified) return "已通过冒烟测试";
  return snapshot.configured ? "已配置 · 待校验" : "尚未连接";
}

const apiProviders = {gemini: "Google Gemini", openai: "OpenAI", deepseek: "DeepSeek", compatible: "OpenAI Compatible"};

function apiSettingsContent(snapshot, draft, provider = snapshot.provider || "gemini") {
  const connection = snapshot.connections?.[provider] || snapshot;
  const custom = provider === "compatible";
  const options = Object.entries(apiProviders).map(([id, name]) =>
    `<option value="${id}" data-i18n-skip ${id === provider ? "selected" : ""}>${name}${snapshot.connections?.[id]?.verified ? " ✓" : ""}</option>`).join("");
  const modelName = kind => (connection.models[kind][0] || "").replace(/^compatible:/, "");
  const hint = provider === "deepseek" ? "DeepSeek 负责读图与复核。生成和编辑请搭配图像服务。"
    : "用内置小图测试视觉和 JSON 响应，不会调用绘图。";
  const sources = {workbench: "工作台安全存储", environment: "环境变量", windows: "Windows 凭据管理器", keychain: "macOS 钥匙串"};
  const badge = apiConnectionLabel(connection);
  const source = sources[connection.source];
  return `<section class="api-connection" aria-label="API">
    <div class="api-provider-row"><div class="api-provider-title"><span class="api-provider-icon">${icon("scene")}</span>
      <select id="api-provider" aria-label="API 服务商">${options}</select></div><span class="api-status" data-verified="${!!connection.verified}"><i aria-hidden="true"></i><span id="api-status-label">${badge}</span></span></div>
    ${custom ? `<div class="api-custom">
      <label><span>API 基础地址</span><input class="input" id="api-base" type="url" autocomplete="off" spellcheck="false" placeholder="https://example.com/v1" value="${h(connection.base_url || "")}"></label>
      <label><span>视觉模型 ID</span><input class="input" id="api-vision" autocomplete="off" spellcheck="false" value="${h(modelName("vision"))}"></label>
      <label><span>图像模型 ID（可选）</span><input class="input" id="api-image" autocomplete="off" spellcheck="false" value="${h(modelName("image"))}"></label>
    </div>` : ""}
    <label class="api-key-label" for="api-key-entry">API 密钥</label>
    <div class="api-key-row"><input id="api-key-entry" class="input" type="password" spellcheck="false" autocomplete="off" autocapitalize="off"
      aria-describedby="api-key-help" placeholder="${connection.configured ? "输入新密钥可更换当前连接" : "粘贴 API 密钥"}">
      <button type="button" class="btn secondary" id="api-smoke">${connection.configured ? "运行冒烟测试" : "测试并连接"}</button></div>
    <p id="api-key-help" class="api-help">${hint}</p>
    ${source ? `<p class="api-key-source"><span>密钥来源</span><span>${source}</span>
      ${connection.verified_at ? `<span class="api-stamp"><span>上次通过</span> <time datetime="${h(connection.verified_at)}">${h(fmtDate(connection.verified_at))}</time></span>` : ""}</p>` : ""}
    ${connection.verified && connection.probe_model ? `<p class="api-key-source"><span>冒烟模型</span><code data-i18n-skip>${h(connection.probe_model)}</code></p>` : ""}
    </section>
    <section class="api-roles" aria-labelledby="api-roles-heading"><h3 id="api-roles-heading">Agent 模型分配</h3>
      <p class="api-help" id="api-role-help"></p>
      <fieldset id="api-assignments" aria-labelledby="api-roles-heading" aria-describedby="api-role-help"><div class="api-role-grid">${apiRoleFields(snapshot, draft)}</div></fieldset>
    </section>
    <p id="api-feedback" class="api-feedback" role="status" aria-live="polite" hidden></p>
    <div class="api-footer">${btn("关闭", "dismiss", "secondary")}<button type="button" class="btn lime" id="api-save">保存模型配置</button></div>`;
}

function requestApiSettings(endpoint = "", payload) {
  const options = payload === undefined ? {cache: "no-store"} : {
    method: "POST", cache: "no-store", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload),
  };
  return api("/api/settings" + endpoint, options, false);
}

function settingsHandoffUrl(origin, currentHref, locale) {
  if (!origin) return null;
  let target;
  try { target = new URL(origin); } catch { return null; }
  const current = new URL(currentHref);
  if (target.protocol !== "http:" || !["127.0.0.1", "localhost"].includes(target.hostname)
      || !target.port || target.username || target.password || target.pathname !== "/" || target.search || target.hash
      || target.origin === current.origin) return null;
  // Copy workbench navigation only. Arbitrary parameters and fragments may contain private information.
  for (const [name, pattern] of Object.entries({
    pack: /^[\w-]{1,128}$/, task: /^task-[a-f0-9]{32}$/, case: /^[\w-]{1,128}$/,
    boxes: /^1$/, ocr: /^1$/, layout: /^[a-f0-9]{32}$/, lang: /^(zh-CN|en)$/,
  })) {
    const value = current.searchParams.get(name);
    if (value && pattern.test(value)) target.searchParams.set(name, value);
  }
  if (!target.searchParams.has("lang") && ["zh-CN", "en"].includes(locale)) target.searchParams.set("lang", locale);
  if (/^#(workspace|library|experiments)$/.test(current.hash)) target.hash = current.hash;
  target.searchParams.set("settings", "1");
  return target;
}

function consumeSettingsLink() {
  const url = new URL(location.href);
  const page = url.searchParams.get("settings");
  if (!["1","usage","annotations","models"].includes(page)) return false;
  url.searchParams.delete("settings");
  history.replaceState(history.state, "", url);
  return page === "1" ? true : page;
}

function openApiSettings(page) {
  modal("API 与模型设置", `<div id="api-tabs">
    <button type="button" aria-pressed="true" id="show-connections">连接与模型</button>
    <button type="button" aria-pressed="false" id="show-models">本地模型</button>
    <button type="button" aria-pressed="false" id="show-annotations">自动标注</button>
    <button type="button" aria-pressed="false" id="show-usage" data-i18n-skip>API Usage and Price</button></div>
    <div id="api-settings"></div>
    <section id="api-models" hidden></section>
    <section id="api-annotations" hidden></section>
    <section id="api-usage" hidden>
      <div id="usage-controls"><button type="button" data-period="today" aria-pressed="false">今天</button>
        <button type="button" data-period="7" aria-pressed="false">近 7 天</button>
        <button type="button" data-period="30" aria-pressed="false">近 30 天</button>
        <button type="button" data-period="all" aria-pressed="true">全部</button>
        <button type="button" class="usage-refresh">刷新</button></div>
      <div id="usage-report" aria-live="polite"></div>
    </section>`);
  const panel = $("#api-settings");
  let connectionDirty = false, annotationsDirty = false, modelsDirty = false;
  function syncDraft() { draftChanged = connectionDirty || annotationsDirty || modelsDirty; }
  if (panel.parentElement) {
    const annotations = $("#api-annotations");
    const openAnnotations = bindAnnotationSettings(annotations, dirty => {
      annotationsDirty = dirty;
      syncDraft();
    });
    const openModels = bindLocalModels($("#api-models"), () => openAnnotations(true), dirty => {
      modelsDirty = dirty;
      syncDraft();
    });
    bindUsage(panel, annotations, openAnnotations, openModels);
    if (typeof state !== "undefined" && state.config?.windows_setup_available) {
      const guide = document.createElement("button");
      guide.type = "button";
      guide.id = "open-setup";
      guide.textContent = "设置向导";
      guide.onclick = () => { if (!busy && mayDiscardDraft()) openWindowsSetup(); };
      $("#api-tabs").append(guide);
    }
    if (["usage","annotations","models"].includes(page)) $("#show-"+page).click();
  }
  bindApiConnection(panel, dirty => { connectionDirty = dirty; syncDraft(); });
}

function bindApiConnection(panel, setDirty, onStatus) {
  const here = () => dialog.open && panel.isConnected;
  const find = selector => $(selector, panel);
  let provider = "";
  let snapshot, pending = false, stale = false, failedProbe = "";

  function message(text, type = "") {
    const node = find("#api-feedback");
    node.textContent = text;
    node.hidden = !text;
    node.dataset.type = type;
    node.setAttribute("role", type === "error" ? "alert" : "status");
  }
  function selections() {
    return Object.fromEntries($$("[data-api-role]", panel).filter(field => !field.disabled).map(field => [field.dataset.apiRole, field.value]));
  }
  function sync() {
    const key = find("#api-key-entry"), roles = selections();
    const connection = snapshot.connections?.[provider] || snapshot;
    const custom = provider === "compatible";
    const endpointChanged = custom && find("#api-base").value.trim().replace(/\/+$/, "") !== connection.base_url;
    const replacing = !!key.value.trim() || endpointChanged || (custom && ["vision", "image"].some(kind =>
      find("#api-" + kind).value.trim() !== (connection.models[kind][0] || "").replace(/^compatible:/, "")));
    const verified = snapshot.models.vision.length > 0;
    const locked = pending || stale || !verified || replacing || failedProbe === "current";
    const badge = replacing ? (failedProbe === "candidate" ? "新密钥未通过" : "新密钥待校验")
      : failedProbe === "current" ? "本次测试失败" : apiConnectionLabel(connection);
    find("#api-status-label").textContent = badge;
    find(".api-status").dataset.verified = String(connection.verified && !replacing && !failedProbe);
    const changed = Object.entries(roles).some(([role, value]) => value && snapshot.roles[role] !== value);
    find("#api-assignments").disabled = locked;
    find("#api-role-help").textContent = locked && !pending && !stale
      ? "通过密钥校验后可调整各角色的模型。" : "可混用已连接服务的模型。保存后应用于后续任务。";
    find("#api-provider").disabled = pending || stale;
    for (const input of $$(".api-custom input", panel)) input.disabled = pending || stale;
    find("#api-smoke").disabled = pending || stale || (!key.value.trim() && (!connection.configured || endpointChanged))
      || (custom && (!find("#api-base").value.trim() || !find("#api-vision").value.trim()));
    key.disabled = pending || stale;
    find("#api-save").disabled = locked || !changed || !Object.values(roles).every(Boolean);
    setDirty(replacing || changed);
    onStatus?.(snapshot, pending);
  }
  function paint(next, draft = {}) {
    snapshot = next;
    stale = false;
    failedProbe = "";
    provider ||= snapshot.provider || "gemini";
    panel.innerHTML = apiSettingsContent(snapshot, draft, provider);
    if (onStatus) {
      find(".api-roles").hidden = true;
      find(".api-footer").hidden = true;
      find("#api-smoke").textContent = (snapshot.connections?.[provider] || snapshot).configured
        ? "重新测试" : "测试并保存";
    }
    sync();
  }
  async function load() {
    panel.innerHTML = '<p class="api-loading" role="status">正在读取连接设置…</p>';
    try {
      const next = await requestApiSettings();
      if (here()) paint(next);
    } catch (error) {
      if (!here()) return;
      if (error.status === 404) {
        let target;
        try {
          const health = await api("/api/health", {cache: "no-store"}, false);
          const origin = await window.RazerWorkbenchHost?.resolve(health);
          target = settingsHandoffUrl(origin, location.href, window.FrameI18n?.locale);
        } catch { /* The current service remains usable while a newer workbench starts. */ }
        if (!here()) return;
        if (target) {
          const keepTab = composerDrafts.size > 0 || composerJobs.size > 0 || draftChanged || busy;
          panel.innerHTML = `<a class="btn lime" href="${h(target.href)}" rel="noreferrer noopener"${keepTab ? ' target="_blank"' : ""}>打开新版工作台设置</a>`;
          if (!keepTab) location.replace(target.href);
          return;
        }
        // A legacy service may have no identity endpoint or serve a different workspace.
        // Offer settings in a separate tab, leaving all workspace identifiers in this one.
        try {
          const origin = await window.RazerWorkbenchHost?.settingsOrigin?.();
          target = settingsHandoffUrl(origin, new URL("/", location.href).href, window.FrameI18n?.locale);
        } catch { /* Only offer an entry that the workbench discovery service verified. */ }
        if (!here()) return;
        if (target) {
          panel.innerHTML = `<a class="btn lime" href="${h(target.href)}" rel="noopener noreferrer" target="_blank">在新版中打开 API 设置</a>`;
          return;
        }
      }
      const notice = error.status === 404 ? "此窗口连接了旧版工作台。启动新版 RAZERImageLab 后可在此重试。" : error.message;
      panel.innerHTML = `<p class="form-error" role="alert">${h(notice)}</p><button type="button" class="btn secondary" id="api-reload">重新读取设置</button>`;
    }
  }
  async function submit(testing) {
    const trigger = find(testing ? "#api-smoke" : "#api-save");
    if (!here() || pending || trigger.disabled) return;
    const field = find("#api-key-entry"), roles = selections(), key = field.value.trim();
    const payload = testing ? {provider} : {roles};
    if (testing && key) payload.api_key = key;
    if (testing && provider === "compatible") {
      payload.base_url = find("#api-base").value.trim();
      payload.vision_model = find("#api-vision").value.trim();
      payload.image_model = find("#api-image").value.trim();
    }
    pending = busy = true;
    sync();
    panel.setAttribute("aria-busy", "true");
    message(testing ? "正在校验密钥、模型目录和视觉响应…" : "正在保存模型配置…");
    try {
      const next = await requestApiSettings(testing ? "/smoke" : "/models", {...payload, revision: snapshot.revision});
      if (!here()) return;
      paint(next, testing ? roles : {});
      message(onStatus ? "连接已验证并保存。" : testing ? "冒烟测试通过，可以调整角色模型。" : "模型配置已保存。", "success");
      try {
        const config = await api("/api/config");
        applyWorkbenchConfig(config);
        render();
      } catch {
        if (here()) message("设置已保存。请刷新工作台以更新运行状态。");
      }
    } catch (error) {
      if (!here()) return;
      if (error.status === 409 && error.message === "设置已更新，请重新打开设置并重试。") {
        stale = true;
        message("设置已更新，请重新读取后再修改。", "error");
        const reload = document.createElement("button");
        reload.type = "button";
        reload.id = "api-reload";
        reload.className = "text-btn";
        reload.textContent = "重新读取设置";
        find("#api-feedback").append(" ", reload);
      } else {
        if (testing && error.status !== 409) failedProbe = key ? "candidate" : "current";
        message(error.message, "error");
      }
    } finally {
      pending = busy = false;
      if (here()) {
        panel.setAttribute("aria-busy", "false");
        sync();
      }
    }
  }
  panel.oninput = event => {
    if (!snapshot || pending || stale) return;
    if (event.target.id === "api-key-entry" && failedProbe === "candidate") failedProbe = "";
    message("");
    sync();
  };
  panel.onchange = event => {
    if (!snapshot || pending || stale) return;
    if (event.target.id === "api-provider") {
      provider = event.target.value;
      paint(snapshot, selections());
    } else sync();
  };
  panel.onclick = event => {
    const button = event.target.closest("button");
    if (!button || button.disabled) return;
    if (button.id === "api-smoke") submit(true);
    if (button.id === "api-save") submit(false);
    if (button.id === "api-reload") { setDirty(false); load(); }
  };
  panel.onkeydown = event => {
    if (event.target.id === "api-key-entry" && event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      submit(true);
    }
  };
  dialog.addEventListener("close", () => { panel.replaceChildren(); }, {once: true});
  load();
}
