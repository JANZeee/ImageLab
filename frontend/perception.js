"use strict";

const perceptionNames = {
  "depth-preview.png": "相对深度",
  "semantic-preview.png": "语义分割",
  "instances-preview.png": "实例分割",
  "supported-preview.png": "复查后的实例",
  "hud-mask.png": "HUD 覆盖区",
  "world-valid.png": "场景监督有效区",
};

function perceptionPanel(c) {
  if (!state.config.perception_available || !c.after_sha256) return "";
  return `<details class="inspector-fold" data-perception open><summary>感知数据${icon("chevron")}</summary><div data-perception-result aria-live="polite"></div></details>`;
}

async function bindPerception(c) {
  const panel = document.querySelector("[data-perception-result]");
  if (!c || !panel) return;
  const base = "/api/perception/" + encodeURIComponent(c.id) + "/" + encodeURIComponent(c.after_sha256);
  const key = packId;
  const url = name => h(packUrl(base + "/" + name, key));
  async function refresh(retry = false) {
    if (!panel.isConnected) return;
    try {
      const result = retry
        ? await api(packUrl("/api/perception", key), {method:"POST", headers:{"Content-Type":"application/json"},
            body:JSON.stringify({case_id:c.id, after_sha256:c.after_sha256})}, false)
        : await api(packUrl(base, key), undefined, false);
      if (!panel.isConnected) return;
      if (result.case_id !== c.id || result.after_sha256 !== c.after_sha256) return;
      panel.dataset.status = result.status;
      const hasReviewed = result.previews?.includes("supported-preview.png");
      const modes = Object.values(result.modalities || {});
      const uiOnly = modes.length > 0 && modes.every(m => m.status === "not_applicable");
      const noWorld = modes.some(m => m.status === "insufficient_evidence");
      const previews = Object.entries(perceptionNames).filter(([name]) => result.previews?.includes(name)
        && !(hasReviewed && name === "instances-preview.png") && !(uiOnly && name === "world-valid.png"));
      const tiles = previews.map(([name, label]) => `<a href="${url(name)}" target="_blank" rel="noopener">
        <img loading="lazy" alt="" src="${url(name)}"><span>${label}</span></a>`).join("");
      const stats = result.counts;
      const metrics = stats ? [...(uiOnly ? [] : [["语义类别", stats.classes], ["实例候选", stats.instances]]),
        ...(hasReviewed ? [["复查支持", stats.supported_instances]] : []), ["感知包内 HUD", stats.verified_hud]] : [];
      panel.innerHTML = (tiles ? `<div class="perception-previews">${tiles}</div>` : "") +
        (metrics.length ? `<dl class="perception-metrics">${metrics.map(([label, value]) =>
          `<div><dt>${label}</dt><dd>${h(value ?? "—")}</dd></div>`).join("")}</dl>` : "") +
        (uiOnly ? '<p class="fine">此页面仅输出界面布局和读数。</p>' :
          noWorld ? '<p class="fine">可见场景范围未确认，仅保留界面证据。</p>' :
          result.previews?.includes("depth-preview.png") ? '<p class="fine">深度越亮越近。已定位的 HUD 遮挡区不参与场景标注。</p>' : "") +
        (result.download ? `<div class="annotation-actions"><a class="btn secondary" href="${url("perception.zip")}" download>${icon("download")}<span>下载感知数据包</span></a>
          <a class="text-btn" href="${url("labels.json")}" target="_blank" rel="noopener">查看标签 JSON</a>
          ${modes.length ? `<a class="text-btn" href="${url("ui-layout.json")}" target="_blank" rel="noopener">界面布局 JSON</a>` : ""}</div>` : "") +
        Object.values(result.errors || {}).map(note => `<p class="fine" role="status">${h(note)}</p>`).join("") +
        (result.status === "not_started" && c.perception_error ? `<p role="status" class="fine">${h(c.perception_error)}</p>` : "") +
        (result.status === "processing" ? '<p class="fine">正在生成深度与分割…</p>' : "") +
        (!result.archived && ["partial", "failed", "cancelled", "not_started"].includes(result.status)
          ? `<button class="btn secondary" type="button" data-build-perception>${result.status === "not_started" ? "生成感知数据" : "重试感知标注"}</button>` : "");
      if (result.status === "processing") setTimeout(() => refresh(), 1800);
      const button = panel.querySelector("[data-build-perception]");
      if (button) button.onclick = () => { button.disabled = true; refresh(true); };
    } catch (err) {
      if (!panel.isConnected) return;
      panel.innerHTML = `<p role="alert" class="fine">${h(err.message)}</p><button class="text-btn" type="button">重新读取</button>`;
      panel.querySelector("button").onclick = () => refresh();
    }
  }
  await refresh();
}
