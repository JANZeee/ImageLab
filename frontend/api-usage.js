"use strict";

function usageDashboard(data) {
  const count = value => value == null ? "—" : Number(value).toLocaleString("en-US");
  const money = value => value == null ? "—" : value > 0 && value < 1000 ? "&lt; $0.000001" :
    "$" + (value / 1e9).toLocaleString("en-US", {minimumFractionDigits: 4, maximumFractionDigits: 6});
  const total = data.totals;
  const kind = {vision:"视觉理解",image:"图像",video:"视频"};
  const badge = row => `<span>${h(apiProviders[row.provider] || row.provider)} · <span>${kind[row.kind] || ""}</span></span>`;
  const model = row => `<strong data-i18n-skip>${h(row.model)}</strong>`;
  const cost = (value, row) => `<td class="usage-price">${money(value)}${row && row.priced && row.priced < row.calls
    ? `<small><span>已计价</span> ${row.priced} / ${row.calls}</small>` : ""}</td>`;
  const rate = n => n == null ? "—" : "$"+Number(n.toPrecision(7));
  const metric = (title, number, note) => `<div><small>${title}</small><strong>${number}</strong>${note}</div>`;
  const label = (key, val) => `<small><span>${key}</span> ${val}</small>`;
  const history = row => `<tr><td>${model(row)}<small>${h(fmtDate(new Date(row.created*1000).toISOString()))}
    ${row.historical ? '<span>历史记录</span>' : ''}</small></td>
    <td>${count(row.input_tokens)}</td><td>${count(row.cached_tokens)}</td><td>${count(row.output_tokens)}</td>
    <td>${count(row.media_tokens)}</td><td>${count(row.thinking_tokens)}</td>${cost(row.cost_nano)}</tr>`;
  const sources = Object.entries(data.sources).map(([key,url])=>
    `<a href="${h(url)}" target="_blank" rel="noopener noreferrer">${h(apiProviders[key])} ↗</a>`).join("");
  return `<div class="usage-cards">
      ${metric("预估费用 · USD",money(total.cost_nano),label("已计价",count(total.priced)+" / "+count(total.calls)))}
      ${metric("已报告 Token",count(total.total_tokens),label("输入",count(total.input_tokens))+label("输出",count(total.output_tokens)))}
      ${metric("模型响应",count(total.calls),label("未返回用量",count(total.calls-total.reported)))}
    </div>
    ${total.calls>total.priced ? '<p class="usage-warning">部分响应缺少用量、计价明细或匹配的单价，未计入费用。</p>' : ""}
    ${total.calls ? `<h3>按模型统计</h3><table><thead><tr><th>模型</th><th>响应</th><th>输入</th><th>输出</th><th>总 Token</th><th>预估费用</th></tr></thead>
      <tbody>${data.models.map(row=>`<tr><td>${model(row)}<small>${badge(row)}</small></td>
        <td>${count(row.calls)}</td><td>${count(row.input_tokens)}</td><td>${count(row.output_tokens)}</td>
        <td>${count(row.total_tokens)}</td>${cost(row.cost_nano,row)}</tr>`).join("")}</tbody></table>
      <details><summary>最近 30 条响应</summary>
        <table><thead><tr><th>模型</th><th>输入</th><th>含缓存</th><th>输出</th><th>含媒体</th><th>含思考</th><th>预估费用</th></tr></thead>
        <tbody>${data.recent.map(history).join("")}</tbody></table></details>` :
      '<p class="usage-empty">暂无用量记录。完成一次模型调用后，在这里查看统计。</p>'}
    <details><summary><span>官方单价 · USD / 百万 Token</span> <small>${h(data.as_of)}</small></summary>
      <p>表中为标准短上下文单价。DeepSeek 按当前时段显示，未校正中国节假日。自定义接口仅统计用量。</p>
      <table><thead><tr><th>模型</th><th>输入</th><th>图片输入</th><th>缓存读取</th><th>文字输出</th><th>媒体输出</th></tr></thead>
        <tbody>${data.prices.map(row=>`<tr><td>${model(row)}</td><td>${rate(row.input)}</td>
          <td>${rate(row.model === "deepseek-v4-pro" ? null : row.image_input ?? row.input)}</td><td>${rate(row.cached)}</td>
          <td>${rate(row.output)}</td><td>${rate(row.media)}</td></tr>`).join("")}</tbody></table>
    </details>
    <p>仅统计本机记录的响应，含连接测试。缓存属于输入，思考和媒体属于输出。价格为美元估算，未扣除免费额度、折扣或税费，以服务商账单为准。</p>
    <div class="usage-links">${sources}</div>`;
}

function bindUsage(settings, annotations, openAnnotations, openModels) {
  const panel = $("#api-usage"), report = $("#usage-report"), toolbar = $("#usage-controls");
  const tabs = $$("#api-tabs button");
  let period = "all", current = 0;
  async function load() {
    const seq = ++current;
    report.setAttribute("aria-busy", "true");
    report.innerHTML = "<p>正在读取用量…</p>";
    try {
      const data = await requestApiSettings("/usage?period="+period);
      if (seq === current && panel.isConnected) report.innerHTML = usageDashboard(data);
    } catch (err) {
      if (seq === current) report.innerHTML = `<p role="alert">${h(err.message)}</p>`;
    } finally {
      if (seq === current) report.setAttribute("aria-busy","false");
    }
  }
  for (const tab of tabs) tab.onclick = () => {
    for (const item of tabs) item.setAttribute("aria-pressed",String(item === tab));
    settings.hidden = tab.id !== "show-connections";
    if (openModels) openModels(tab.id === "show-models");
    panel.hidden = tab.id !== "show-usage";
    if (annotations) {
      annotations.hidden = tab.id !== "show-annotations";
      if (!annotations.hidden) openAnnotations();
    }
    if (!panel.hidden) load();
  };
  toolbar.onclick = event => {
    const btn = event.target.closest("button");
    if (!btn) return;
    if (btn.dataset.period) {
      period = btn.dataset.period;
      for (const item of $$("[data-period]",toolbar)) item.setAttribute("aria-pressed",String(item === btn));
    }
    load();
  };
}
