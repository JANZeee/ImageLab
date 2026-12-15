"use strict";

// Submission is an explicit second step. A retry of the same preview keeps
// its request ID, even if the browser missed the original response.
const BatchStudio = (() => {
  FrameI18n.add({
    "批量生产":"Batch studio", "本批已审核通过":"Approved in this batch", "本批全部成图":"All images in this batch",
    "返回批次":"Back to batch", "此图尚未通过人工审核。":"This image has not passed human review.",
    "仅限人工审核时，编辑前后的两张图均须通过审核。":"For approved-only exports, both images in each edit pair must pass human review.",
    "编辑前图尚未通过人工审核。":"Review and approve the original image first.",
    "编辑前图缺少可核验的父版本，无法确认人工审核。":"The original version is missing. Its approval cannot be verified.",
    "编辑前图与父版本已审核的画面不一致。":"The original image does not match the approved version.",
    "新建批次":"New batch", "切换批次":"Switch batch", "批次名称":"Batch name", "留空按时间命名":"Optional, defaults to creation time",
    "生产内容":"Image source", "描述生成":"Prompt", "导入清单":"Import file", "编辑已有图":"Edit existing",
    "画面描述":"Scene prompt", "生成数量":"Images", "描述同一个游戏中的场景、视角和 HUD 要求":"Describe the game, camera, scene and HUD",
    "自动匹配参考图":"Find references automatically", "选择文件":"Choose file", "下载 CSV 模板":"CSV template",
    "清单中每行指定一条提示词或一张已有图片，可附两步编辑。":"Use one prompt or image ID per row, with up to two edits.",
    "搜索名称或图像编号":"Search by title or image ID", "批量编辑":"Shared edits", "第一步编辑":"First edit", "第二步编辑":"Second edit",
    "如需编辑，输入对每张图的修改要求":"Optional changes for each image", "描述对每张选中图片的修改":"Describe the change to each selected image",
    "在上一步成图上继续编辑，可留空":"Optional changes to the previous edit", "绘图次数上限":"Draw limit", "预算上限（美元）":"Budget limit (USD)",
    "按计划总次数":"Planned draws", "不设费用上限":"No spending limit", "预览生产计划":"Preview batch", "计划和预算":"Plan and budget",
    "预览在本机完成，不调用绘图模型。":"Preview runs locally without calling an image model.",
    "每次生成和编辑都计为一次绘图。费用按估算和已收到的回执控制，实际账单可能更高。":"Each generation or edit counts as one draw. Spending controls use estimates and reported usage. Actual charges may be higher.",
    "选择当前数据包中的图片，最多 100 张。":"Select up to 100 images from this pack.", "修改上限":"Adjust limits", "保存上限":"Save limits",
    "只导出人工审核通过的成图":"Only human-approved images", "导出本批":"Export batch", "批次筛选":"Filter steps",
    "预览后可逐条核对提示词、编辑顺序和预计费用。":"Preview to check each prompt, the edit sequence and estimated cost.",
    "请先配置绘图与审查模型。":"Configure image and review models first.",
    "存在未定价的模型，无法执行金额限制。":"A missing model price prevents applying a spending cap.",
    "预算不足以执行首个步骤。":"The budget does not cover the first step.",
    "达到上限后会暂停，调高限额可继续执行。":"The batch will pause at the limit. Increase the limit to continue.",
    "存在未定价的模型，仅按绘图次数限制。":"Some models lack prices. Only the draw limit applies.",
  });
  const t = (zh,en) => FrameI18n.locale==="en" ? en : zh;
  const states = {
    pending:["等待中","Waiting"], running:["运行中","Running"], paused:["已暂停","Paused"], budget:["已达上限","Limit reached"],
    completed:["已完成","Completed"], attention:["需处理","Attention"], cancelled:["已取消","Cancelled"], queued:["排队中","Queued"],
    checking:["核对中","Checking"], ready:["已完成","Ready"], review:["待复核","Review"], failed:["失败","Failed"]
  };
  const label = code => Object.hasOwn(states,code) ? t(...states[code]) : t("状态未知","Unknown");
  const holds = {
    max_draws:["已达绘图上限。调整上限后点击继续。","Draw limit reached. Increase the limit and select Resume."],
    budget_usd:["剩余预算不足。调整预算后点击继续。","Insufficient budget. Adjust the limit and select Resume."],
    missing_price:["缺少模型价格或用量回执。核实费用后，可清空金额上限并按绘图次数继续。","Missing pricing or usage. Check actual costs before clearing the spending cap and continuing with a draw limit."],
    models_changed:["模型设置已变化，请恢复原设置后继续。","Restore the original model settings to resume."],
    annotations_changed:["新图的目标类别或 OCR 引擎已变化，请恢复原设置后继续。","Restore the original object classes and OCR engine to resume."],
    source_changed:["原始图像已变更，请用最新版本重新创建批次。","The source changed. Start a new batch using the current version."],
    plan_unavailable:["无法读取批次计划，请检查数据目录。","Cannot load the batch plan. Check the data directory."],
    storage_unavailable:["存储暂不可用，请检查磁盘空间和权限。","Check available storage and file permissions."]
  };
  const usd = n => Number.isFinite(n) ? "$"+n.toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:6}) : t("待估算","Unknown");
  const badge = code => `<span class="batch-badge" data-state="${h(code)}">${label(code)}</span>`;
  function limits(value) {
    return `<div class="batch-pair">
      <label>绘图次数上限<input class="input" type="number" name="max_draws" value="${h(value?.max_draws??"")}" min="1" max="300" ${value?"required":""} placeholder="按计划总次数"></label>
      <label>预算上限（美元）<input class="input" type="number" name="budget_usd" value="${h(value?.budget_usd??"")}" min="0.0001" step="any" placeholder="不设费用上限"></label>
      </div>`;
  }
  function formView() {
    return `<form id="batch-form"><fieldset>
      <div class="batch-compose">
        <section class="batch-card">
          <div class="batch-top"><h2>${icon("layers")}生产内容</h2>
          <div class="batch-switch">${[["prompt","描述生成"],["file","导入清单"],["existing","编辑已有图"]].map(([code,title])=>
          `<button type="button" data-source="${code}" aria-pressed="${code==="prompt"}">${title}</button>`).join("")}</div></div>
          <div data-mode="prompt"><div class="batch-top"><label for="batch-prompt">画面描述</label>
            <label class="batch-inline">生成数量<input class="input" name="count" type="number" min="1" max="100" value="3" required></label></div>
            <textarea class="input" id="batch-prompt" name="prompt" rows="4" required maxlength="8000" placeholder="描述同一个游戏中的场景、视角和 HUD 要求"></textarea></div>
          <div data-mode="file" hidden>
            <label class="batch-drop">${icon("upload")}<span>选择文件</span><strong id="batch-file-name" data-i18n-skip>CSV · XLSX · JSON　≤ 2 MiB</strong>
            <input type="file" accept=".csv,.xlsx,.json" name="upload" required></label>
            <p class="fine">清单中每行指定一条提示词或一张已有图片，可附两步编辑。</p>
            <button class="text-btn" data-batch="template" type="button">${icon("download")}下载 CSV 模板</button>
          </div>
          <div data-mode="existing" hidden>
            <p class="fine">选择当前数据包中的图片，最多 100 张。</p>
            <div class="batch-top"><input class="input" placeholder="搜索名称或图像编号" name="search" type="search" aria-label="搜索名称或图像编号"><output id="batch-selected"></output></div>
            <div class="batch-library" data-i18n-skip></div>
          </div>
          <label class="batch-inline batch-auto"><input name="reference" type="checkbox">自动匹配参考图</label>
          <div class="batch-edits"><h3>批量编辑</h3>
            <input class="input" name="edit_1" aria-label="第一步编辑" maxlength="2000" placeholder="如需编辑，输入对每张图的修改要求">
            <input class="input" name="edit_2" aria-label="第二步编辑" maxlength="2000" placeholder="在上一步成图上继续编辑，可留空">
          </div>
        </section>
        <section class="batch-card batch-plan"><h2>${icon("chart")}计划和预算</h2>
          <label>批次名称<input class="input" name="title" maxlength="80" placeholder="留空按时间命名"></label>
          ${limits()}
          <div id="batch-estimate" data-i18n-skip></div>
          <p class="fine">每次生成和编辑都计为一次绘图。费用按估算和已收到的回执控制，实际账单可能更高。</p>
          <div><button id="batch-preview" type="submit" class="btn secondary">${icon("queue")}预览生产计划</button>
          <p class="fine">预览在本机完成，不调用绘图模型。</p></div>
        </section>
      </div>
    </fieldset></form>
    <div id="batch-preview-panel" data-i18n-skip></div>`;
  }

  function metric(title,content) {
    return `<div><span>${title}</span><strong>${h(content)}</strong></div>`;
  }
  function annotationSummary(plan) {
    const a=plan.annotations;
    if (!a) return "";
    const targets={people:["人物","People"],players:["玩家","Players"],pedestrians:["行人","Pedestrians"],
      vehicles:["车辆","Vehicles"],people_vehicles:["人物和车辆","People and vehicles"],none:["关闭","Off"]};
    const engine={windows:"Windows",ppocr:"PP-OCR",vlm:"VLM"}[a.ocr_engine] || a.ocr_engine;
    return `<p class="fine">${t("新图标注","New image labels")}　·　${t("目标","Targets")} ${h(t(...(targets[a.targets] || [a.targets,a.targets])))}　·　OCR ${h(engine)}</p>`;
  }
  function previewView(plan) {
    const model = [...new Set([plan.models?.generation,plan.models?.edit].filter(Boolean))].join(" · ");
    return `<section class="batch-card batch-preview-card">
      <div class="batch-top"><h2>${icon("queue")}${t("确认生产计划","Review batch")}</h2><span class="fine">${h(model)}</span></div>
      <div class="batch-metrics">${metric(t("任务数量","Items"),plan.items.length)}
      ${metric(t("预计绘图","Planned draws"),plan.planned_draws)}${metric(t("绘图上限","Draw limit"),plan.max_draws)}
      ${metric(t("预计费用","Estimated cost"),usd(plan.estimated_usd))}</div>
      ${annotationSummary(plan)}
      <div class="batch-plan-list">${plan.items.map((item,i)=>`<article>
        <b>${i+1}</b><div><strong>${h(item.title||item.case_id||t("新图像","New image"))}</strong>
        <p>${h(item.prompt||item.case_id)}</p>${item.edits.map((edit,n)=>`<p><em>${t("编辑","Edit")} ${n+1}</em>${h(edit)}</p>`).join("")}</div>
      </article>`).join("")}</div>
      ${plan.warning?`<p class="batch-note" role="status">${h(FrameI18n.t(plan.warning))}</p>`:""}
      <div class="batch-top"><span class="fine">${t("确认后开始执行，可能产生模型费用。","Starting this batch may incur model charges.")}</span>
      <button type="button" class="btn lime" data-batch="start" id="batch-start" ${plan.can_start?"":"disabled"}>${icon("play")}${t("确认并开始","Confirm and start")}</button></div>
    </section>`;
  }


  function controls(row) {
    const buttons = {
      pause:["pause",t("暂停","Pause")],
      resume:["play",t("继续","Resume")],
      cancel:["stop",t("取消批次","Cancel batch")],
      limits:["chart",t("修改上限","Adjust limits")],
    };
    const keys = row.state==="running" ? ["pause","cancel"] : ["paused","budget"].includes(row.state) ? ["limits","resume","cancel"] : [];
    return keys.map(key=>`<button type="button" class="btn secondary" data-batch="${key}">${icon(buttons[key][0])}${buttons[key][1]}</button>`).join("");
  }
  function progress(row) {
    const limit=row.budget_usd==null?"":` / ${usd(row.budget_usd)}`;
    const notes=[];
    if (row.unpriced) notes.push(t("部分请求缺少价格或用量，费用统计不完整。","Some requests lack pricing or usage data. Costs are incomplete."));
    if (Object.hasOwn(holds,row.reason)) notes.push(t(...holds[row.reason]));
    if (["paused","cancelled"].includes(row.state)) notes.push(t("停止派发后，已提交的步骤仍可完成。","Submitted steps can still finish."));
    return `<div class="batch-top"><div class="batch-name"><h2>${h(row.name)}</h2>${badge(row.state)}</div>
       <div class="batch-actions">${controls(row)}</div></div>
       <div class="batch-metrics">${metric(t("已完成任务","Items done"),row.done+" / "+row.total)}
         ${metric(t("待复核 / 失败","Review / failed"),row.review+" / "+row.failed)}
         ${metric(t("已用绘图 / 上限","Draws / limit"),row.draws+" / "+row.max_draws)}
         ${metric(t("已用含预留","Spent incl. reserves"),usd(row.reserved_usd)+limit)}</div>
       <progress value="${h(row.done)}" max="${h(row.total)}" aria-label="${t("任务进度","Batch progress")}"></progress>
       <p class="fine">${t("回执费用","Reported cost")} ${usd(row.used_usd)}　·　${t("API 调用","API calls")} ${h(row.calls)}　·　Tokens ${h(row.tokens)}</p>
       ${notes.map(note=>`<p class="batch-note">${h(note)}</p>`).join("")}`;
  }

  function stepCard(step,key,approved,batch="") {
    const cid=step.case_id, tag=step.kind==="generate"?t("生成","Generate"):t("编辑","Edit");
    const url=cid?packUrl("/?batch="+encodeURIComponent(batch)+"&panel=review&case="+encodeURIComponent(cid)+"#workspace",key):"";
    const thumb=cid?packUrl("/media/"+encodeURIComponent(cid)+"/after",key):"";
    const reason=step.reason && (jobName(step.reason)||FrameI18n.t(step.reason));
    const vote = approved ? `<small class="batch-included">${t("人工已通过","Approved")}</small>` :
      step.human_review==="stale" ? `<small class="batch-note">${t("需重新审核","Review expired")}</small>` :
      step.human_review==="rejected" ? `<small class="batch-note">${t("人工未通过","Excluded")}</small>` : "";
    return `<article class="batch-step" data-state="${h(step.state)}">
      <div class="batch-stage"><code>${h(step.item)}.${h(step.step)}</code>${tag}</div>
      ${cid ? `<a href="${h(url)}" target="_blank" rel="noopener" class="batch-thumb"><img src="${h(thumb)}" loading="lazy" alt="${t("查看成图","View image")}"></a>` :
        `<span class="batch-thumb">${icon(step.kind==="generate"?"image":"edit")}</span>`}
      <div class="batch-copy">${step.title?`<strong>${h(step.title)}</strong>`:""}
      <p title="${h(step.prompt)}">${h(step.prompt)}</p>${reason ? `<small>${h(reason)}</small>` : ""}</div>
      <div>${badge(step.state)}${vote}</div>
      <div class="batch-actions">
         ${step.can_retry ? `<button type="button" class="text-btn" data-batch="retry" data-item="${h(step.item)}" data-step="${h(step.step)}">${icon("reload")}${t("重试","Retry")}</button>`:""}
         ${cid ? `<a class="text-btn batch-review" href="${h(url)}" target="_blank" rel="noopener">${t("打开复核","Review")} ↗</a>`:""}</div>
    </article>`;
  }
  function resultView() {
    return `<section class="batch-card">
       <div id="batch-status" data-i18n-skip></div>
       <form id="batch-limits" hidden></form>
       <div class="batch-top batch-export">
          <label class="batch-inline"><input id="batch-approved" type="checkbox">只导出人工审核通过的成图</label>
          <button type="button" data-batch="export" class="btn secondary">${icon("download")}导出本批<small id="batch-export-count"></small></button>
       </div></section>
       <div class="batch-top batch-list-top" data-i18n-skip><div class="batch-switch" id="batch-filters"></div><a class="text-btn" href="#jobs"></a></div>
       <div class="batch-card batch-steps" data-i18n-skip></div>`;
  }
  function exportIds(row,approved) {
    const ok = new Set(row.approved_ids||[]);
    return [...new Set((row.case_ids||[]).filter(id=>id&&(!approved||ok.has(id))))];
  }
  // Reviewing a completed batch may re-read every approved image. Once all
  // workers settle, refresh on return to this view instead of every two seconds.
  function pollDelay(row, hidden, failed) {
    if(hidden)return 0;
    if(failed||!row)return 5000;
    if(row.state==="running"||row.steps?.some(s=>["running","checking"].includes(s.state)))return 2000;
    if(["paused","budget"].includes(row.state))return 15000;
    return 0;
  }
  function paintResult(host,row,filter,key) {
    const update=(selector,html)=>{
      const node=$(selector,host);
      if (node._markup!==html) {node.innerHTML=html;node._markup=html;}
    };
    update("#batch-status",progress(row));
    const controls=$("#batch-limits",host);
    if (!["paused","budget"].includes(row.state)) controls.hidden=true;
    const ids=exportIds(row,$("#batch-approved",host).checked);
    $("#batch-export-count",host).textContent=ids.length;
    $("[data-batch=export]",host).disabled=!ids.length || !state.config.training_export_available;
    const approved=new Set(row.approved_ids), filters={
      all:[t("全部步骤","All steps"),()=>true],
      review:[t("待复核","Review"),s=>s.state==="review"],
      pending:[t("待人工审核","Unreviewed"),s=>!!s.case_id&&!approved.has(s.case_id)&&s.human_review!=="rejected"],
      failed:[t("失败","Failed"),s=>s.state==="failed"],
      ready:[t("已成图","Images"),s=>!!s.case_id],
    };
    update("#batch-filters",Object.entries(filters).map(([name,[title,matches]])=>
      `<button type="button" data-filter="${name}" aria-pressed="${name===filter}">${title} <span>${row.steps.filter(matches).length}</span></button>`).join(""));
    update(".batch-list-top a",t("任务中心","Task center")+" →");
    const list=row.steps.filter(filters[filter][1]);
    update(".batch-steps",list.map(step=>stepCard(step,key,approved.has(step.case_id),row.id)).join("") ||
      `<p class="batch-empty">${t("此筛选下没有步骤。","No matching steps.")}</p>`);
  }
  function readLimits(form) {
    const {max_draws,budget_usd}=form.elements;
    return { ...(max_draws.value?{max_draws:max_draws.valueAsNumber}:{}), budget_usd:budget_usd.value?budget_usd.valueAsNumber:null };
  }
  async function sourcePayload(form,mode,selection) {
    const f=form.elements;
    if (mode==="file") {
      const file=f.upload.files[0];
      if (!file || !/\.(csv|json|xlsx)$/i.test(file.name) || file.size>2097152 || !file.size)
        throw new Error(t("请选择不超过 2 MiB 的 CSV、JSON 或 XLSX 文件。","Select a CSV, JSON or XLSX file of up to 2 MiB."));
      const bytes=new Uint8Array(await file.arrayBuffer());
      let binary="";
      for(let n=0;n<bytes.length;n+=16384) binary+=String.fromCharCode(...bytes.subarray(n,n+16384));
      return {filename:file.name,content_base64:btoa(binary)};
    }
    const edits=[f.edit_1.value.trim(),f.edit_2.value.trim()];
    if(!edits[0] && (edits[1]||mode==="existing")) throw new Error(t("请先填写第一步编辑。","Enter the first edit."));
    if(mode==="existing") {
      if(!selection.size || selection.size>100) throw new Error(t("请选择 1 到 100 张图像。","Select 1–100 images."));
      return {items:[...selection].map(case_id=>({case_id,edits:edits.filter(Boolean)}))};
    }
    return {prompt:f.prompt.value.trim(),count:f.count.valueAsNumber,edits:edits.filter(Boolean)};
  }


  function mount(body,actions) {
    const key=packId;
    actions.innerHTML=`<select id="batch-switcher" aria-label="切换批次" disabled></select>
      <button class="btn secondary" data-batch="new" type="button">${icon("layers")}新建批次</button>`;
    body.innerHTML=`<section id="batch-studio"><p class="batch-error" role="alert" hidden></p>
      <div id="batch-editor">${formView()}</div><div id="batch-results" hidden>${resultView()}</div></section>`;
    const host=$("#batch-studio",body), find=s=>$(s,host), editor=find("#batch-editor"), results=find("#batch-results");
    const picker=$("#batch-switcher",actions), create=$("[data-batch=new]",actions);
    const form=find("#batch-form"), f=form.elements, err=find(".batch-error"), limitsForm=find("#batch-limits");
    const live=()=>host.isConnected&&state.route==="batches"&&packId===key;
    let current="", mode="prompt", filter="all", preview=null, receipt=null, row=null;
    let sequence=0, timer, busy=false, catalog=null, loading=false, lastOutput="";
    const selected=new Set();
    function error(message="") {
      err.textContent=message;err.hidden=!message;
      if(message && err.getBoundingClientRect().top<0)err.scrollIntoView({block:"nearest"});
    }
    function lock(value) {
      busy=value; picker.disabled=value;create.disabled=value;
      $("fieldset",form).disabled=value;
      host.toggleAttribute("aria-busy",value);
      if(find("#batch-start"))find("#batch-start").disabled=value||!preview?.can_start;
    }
    function estimate() {
      const edits=[f.edit_1.value.trim(),f.edit_2.value.trim()].filter(Boolean).length;
      const total=mode==="existing"?selected.size:f.count.valueAsNumber;
      const planned=mode==="file"||!Number.isFinite(total)?"—":total*(edits+Number(mode==="prompt"));
      find("#batch-estimate").innerHTML=metric(t("预计绘图次数","Planned draws"),preview?.planned_draws??planned);
    }
    function invalidate() {
      preview=receipt=null;
      find("#batch-preview-panel").replaceChildren();
      error(); estimate();
    }
    function library() {
      if (!catalog) return;
      const query=f.search.value.trim().toLowerCase();
      find("#batch-selected").value=selected.size+" / 100";
      find(".batch-library").innerHTML=catalog.filter(c=>c.after_url&&[c.id,c.title].some(s=>s?.toLowerCase().includes(query)))
        .map(c=>`<label class="batch-option">
          <input type="checkbox" value="${h(c.id)}" ${selected.has(c.id)?"checked":""}>
          <img loading="lazy" src="${h(mediaUrl(c.after_url))}" alt="">
          <span>${h(c.title||c.id)}<code>${h(c.id)}</code></span></label>`).join("") ||
          `<p class="fine">${t("没有匹配的图片。","No matching images.")}</p>`;
    }
    async function switchMode(next) {
      mode=next;
      $$("[data-source]",form).forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.source===mode)));
      for(const node of $$("[data-mode]",form)) {
        node.hidden=node.dataset.mode!==mode;
        $$("input,textarea",node).forEach(input=>input.disabled=node.hidden);
      }
      find(".batch-edits").hidden=mode==="file";
      find(".batch-auto").hidden=mode==="existing";
      f.edit_1.required=mode==="existing";
      f.edit_1.placeholder=mode==="existing"?"描述对每张选中图片的修改":"如需编辑，输入对每张图的修改要求";
      invalidate();
      if(mode!=="existing" || loading)return;
      if(!catalog) {
        loading=true;
        try { catalog=(await api("/api/cases",{cache:"no-store"})).cases; }
        catch(e) {if (live() && mode==="existing") error(e.message);}
        finally {loading=false;}
      }
      if(live())library();
    }
    function option(b) {
      const el=new Option(b.name+" · "+label(b.state),b.id);
      el.setAttribute("data-i18n-skip","");
      el.dataset.name=b.name;
      el.dataset.state=b.state;
      return el;
    }
    function display(next) {
      row=next;
      const latest=next.case_ids?.at(-1);
      if(latest && latest!==lastOutput) {
        lastOutput=latest; state.catalogReady=false;catalog=null;
        api("/api/tasks",{cache:"no-store"}).then(({tasks})=>{
          if(!live()||latest!==lastOutput)return;
          state.tasks=tasks;
          $("#task-list").innerHTML=taskSidebarView(tasks,null);
        }).catch(()=>{if(lastOutput===latest)lastOutput="";});
      }
      const existing=[...picker.options].find(o=>o.value===next.id);
      if(existing) existing.replaceWith(option(next));else picker.add(option(next),1);
      picker.value=next.id;
      paintResult(host,row,filter,key);
    }
    async function read() {
      clearTimeout(timer);
      if(!live() || busy || !current)return;
      const seq=++sequence;
      try {
        const next=await api("/api/batches/"+encodeURIComponent(current),{cache:"no-store"});
        if(!live()||seq!==sequence)return;
        display(next);
        if(err.dataset.read){delete err.dataset.read;error();}
      } catch(e) {
        if(!live()||seq!==sequence)return;
        error(e.message);err.dataset.read="1";
      } finally {
        const delay=pollDelay(row,document.hidden,err.dataset.read);
        if(delay && live() && seq===sequence)timer=setTimeout(read,delay);
      }
    }
    function open(id,detail,remember=true) {
      clearTimeout(timer); ++sequence; current=id;filter="all";row=null;
      if(remember){
        const url=new URL(location.href);
        if(id)url.searchParams.set("batch",id);else url.searchParams.delete("batch");
        history.replaceState(history.state,"",url);
      }
      picker.value=id; error();editor.hidden=!!id;results.hidden=!id;create.hidden=!id;
      limitsForm.hidden=true;find("#batch-approved").checked=false;
      if (!id) return;
      find(".batch-steps").replaceChildren();
      find(".batch-steps")._markup=null;
      find("#batch-status").textContent=t("读取中…","Loading…");
      find("#batch-status")._markup=null;
      find("[data-batch=export]").disabled=true;
      if(detail?.steps)display(detail);
      timer=setTimeout(read,detail?.steps?2000:0);
    }
    async function action(fn) {
      if(busy||!live())return;
      clearTimeout(timer); ++sequence;lock(true);error();
      try{ await fn(); }
      catch(e){if(live())error(e.message);}
      finally {
        if(live()) {
          lock(false);
          if(current){clearTimeout(timer);timer=setTimeout(read,350);}
        }
      }
    }
    async function control(command,extra={}) {
      const result=await post("/api/batches/control",{id:current,action:command,...extra});
      if(!live())return;
      if(result.steps)display(result);
      limitsForm.hidden=true;
    }
    function localize() {
      if(!live())return;
      for(const opt of picker.options)if(opt.value)opt.textContent=opt.dataset.name+" · "+label(opt.dataset.state);
      if(row)display(row);
      else {
        estimate();
        if (preview)find("#batch-preview-panel").innerHTML=previewView(preview);
        if (mode==="existing") library();
      }
    }
    host.localize=localize;
    host.refresh=cid=>{
      if(!cid || row?.case_ids?.includes(cid))read();
    };
    create.onclick=()=>open("");
    picker.onchange=()=>open(picker.value);
    form.oninput=e=>{
      if(e.target===f.search){library();return;}
      if(e.target===f.upload) find("#batch-file-name").textContent=f.upload.files[0]?.name||"CSV · XLSX · JSON　≤ 2 MiB";
      if(e.target.closest(".batch-library")){
        if(e.target.checked&&selected.size>=100){e.target.checked=false;error(t("最多选择 100 张。","Choose up to 100."));return;}
        if(e.target.checked)selected.add(e.target.value);else selected.delete(e.target.value);
        find("#batch-selected").value=selected.size+" / 100";
      }
      invalidate();
    };
    form.onsubmit=e=>{
      e.preventDefault();
      action(async()=>{
        invalidate();
        const data={name:f.title.value.trim(),source:await sourcePayload(form,mode,selected),
          reference_policy:mode!=="existing"&&f.reference.checked?"auto":"text",...readLimits(form)};
        if(!live())return;
        const plan=await post("/api/batches/preview",data);
        if(!live())return;
        if(!Array.isArray(plan.items)||!plan.items.length||!plan.preview_id) throw new Error(t("预览无效，请重试。","Invalid preview. Try again."));
        receipt={...data,preview_id:plan.preview_id,request_id:crypto.randomUUID().replaceAll("-","")};
        preview=plan;localize();
        find("#batch-preview-panel").scrollIntoView({block:"nearest"});
      });
    };
    limitsForm.onsubmit=e=>{e.preventDefault();action(()=>control("limits",readLimits(limitsForm)));};
    find("#batch-approved").onchange=()=>{if(row)paintResult(host,row,filter,key);};
    host.onclick=e=>{
      const button=e.target.closest("button");
      if(!button||button.disabled||busy)return;
      const {batch,source,filter:next}=button.dataset;
      if (source) return switchMode(source);
      if (next&&row){filter=next;paintResult(host,row,filter,key);return;}
      if(!batch) return;
      if(batch==="template") {
        const csv='title,prompt,case_id,edit_1,edit_2\r\nRace 01,"Chase camera in a mountain road race, speed 140 km/h",,Change speed to 128 km/h,Add one rival car\r\n';
        return downloadFile({filename:"image-batch.csv",blob:new Blob(["\ufeff",csv],{type:"text/csv;charset=utf-8"})});
      }
      if(batch==="start"&&preview?.can_start&&receipt)return action(async()=>{
        const result=await post("/api/batches",receipt);
        if(!live())return;
        if(!result.id)throw new Error(t("未确认提交结果，请检查批次记录。","Check the batch list to confirm submission."));
        state.catalogReady=false;catalog=null;selected.clear();form.reset();switchMode("prompt");
        find("#batch-file-name").textContent="CSV · XLSX · JSON　≤ 2 MiB";
        open(result.id,result);
        host.scrollIntoView({block:"nearest"});
      });
      if(!row)return;
      if(batch==="limits"){
        if(limitsForm.hidden)limitsForm.innerHTML=limits(row)+`<button class="btn secondary" type="submit">保存上限</button>`;
        limitsForm.hidden=!limitsForm.hidden;
        return;
      }
      if(batch==="export"){
        const approved=find("#batch-approved").checked,ids=exportIds(row,approved);
        if(!ids.length)return;
        return action(async()=>{
          const result=await api("/api/cases",{cache:"no-store"});
          if (live()) trainingExportModal("batch",{ids,approved,records:result.cases});
        });
      }
      if(batch==="cancel"&&!window.confirm(t("取消剩余步骤？已提交的步骤可以继续完成。","Cancel remaining steps? Submitted work may still finish.")))return;
      if(batch==="retry"&&!window.confirm(t("重试该步骤可能产生费用，确认继续？","Retrying this step may incur charges. Continue?")))return;
      action(()=>control(batch,batch==="retry"?{item:Number(button.dataset.item),step:Number(button.dataset.step)}:{}));
    };
    switchMode("prompt");
    open("",null,false);
    action(async()=>{
      const data=await api("/api/batches",{cache:"no-store"});
      if(!live())return;
      picker.replaceChildren(new Option("新建批次",""),...data.batches.map(option));
      const requested=new URLSearchParams(location.search).get("batch");
      if(requested && /^[a-f0-9]{32}$/.test(requested))open(requested);
      else if(data.batches.length)open(data.batches[0].id);
    });
  }
  document.addEventListener("framelab:language",()=>document.querySelector("#batch-studio")?.localize());
  document.addEventListener("visibilitychange",()=>{if(!document.hidden)document.querySelector("#batch-studio")?.refresh();});
  // Review opens in a separate tab. Only exchange a change notice. The
  // authoritative vote and its current revision are read back from the server.
  let reviews;
  try {
    if(typeof BroadcastChannel==="function") {
      reviews=new BroadcastChannel("imagelab-review-v1");
      reviews.onmessage=event=>{
        if(typeof event.data==="string")document.querySelector("#batch-studio")?.refresh(event.data);
      };
    }
  } catch { /* Visibility changes still refresh profiles without channel access. */ }
  function reviewChanged(cid) {
    try { reviews?.postMessage(cid); } catch { /* A saved vote must survive a tab closing. */ }
  }
  return {mount,previewView,stepCard,sourcePayload,exportIds,controls,readLimits,progress,pollDelay,reviewChanged};
})();
