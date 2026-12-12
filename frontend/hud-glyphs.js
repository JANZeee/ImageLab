"use strict";

FrameI18n.add({
  "HUD 字符校对": "HUD text proofing", "放大核对数字和字母，局部修正": "Inspect small digits and letters and correct their pixels",
  "在成图上点击或框选字符。拖动放大图可微调边界。": "Click or drag around text in the frame. Drag in the magnified crop to refine its bounds.",
  "新增选区类型": "New region type", "自定义字符": "Custom text", "队友序号 1–4": "Squad slots 1–4",
  "装备栏字符": "Equipment text", "选择字符选区": "Select a text region", "选区详情": "Region details",
  "手动输入坐标": "Enter coordinates", "删除选区": "Remove region", "放大查看原始像素": "Magnified source pixels",
  "尚未选择字符": "No text selected", "请在成图上框选一个数字或字母。": "Select a number or letter on the frame.",
  "预期字符": "Expected text", "不确定时留空": "Leave blank if unknown", "确认此文字并用于修图": "Confirm this text for repair",
  "盲读全部选区": "Read all regions", "另存修正版": "Save corrected version", "正在盲读局部字符…": "Reading the selected crops…",
  "正在保存修正版…": "Saving the corrected version…", "无法读取上次校对记录。": "Could not load the previous inspection.",
  "局部字符修正版已保存。": "Saved the corrected version.", "请选择需要修正的字符。": "Select the text to repair.",
  "每次最多校对 12 个选区。": "Inspect up to 12 regions at a time.", "请从上到下依次选择四个队友序号。": "Select the four squad slots from top to bottom.",
  "四个队友序号均已选取。": "All four squad slots are selected.", "选区宽须为 4–320 像素，高须为 6–128 像素。": "Use a region 4–320 pixels wide and 6–128 pixels high.",
  "请填入不超过 16 位的英文、数字或常用符号。": "Enter up to 16 letters, digits or common symbols.",
  "队友序号须为 1 至 4。": "Enter a squad slot from 1 to 4.", "待修选区不能重叠。": "Regions selected for repair must not overlap.",
  "一致": "Match", "不一致": "Mismatch", "可辨读": "Readable", "待确认": "Uncertain", "尚未校对": "Not checked",
  "独立读数": "Independent reading", "校对结论": "Inspection", "区外变动像素": "Changed pixels outside regions",
  "新版本待独立复读。": "Read the corrected version to verify the text.", "校对记录与成图不符，请重新打开。": "The inspection does not match this frame. Reopen it.",
  "启用 Gemini 后可盲读选区。": "Configure Gemini to read the selected crops.",
  "标签类型": "Label type", "队友序号": "Squad slot",
  "保存后复核": "Verify after saving", "像素修改已保存，字符已复核。": "Saved and verified the corrected text.",
  "已保存，部分字符待复核。": "Saved. Some text still needs review.",
  "已保存，复核未完成，可重新盲读。": "Saved. Verification could not finish. Read the crops again to retry.",
  "无法载入这张成图。": "Could not load the final image.", "手动添加选区": "Add a region by coordinates",
  "数字自动检查": "Automatic digit check", "定位与盲读中…": "Locating and reading…",
  "检查这张图": "Check this frame", "未检出数字": "No digits located",
  "已抽查": "Sample checked", "有选区需复核": "Regions need review",
  "未完成": "Incomplete", "尚无自动检查": "No automatic check yet", "查看选区": "Inspect regions",
  "已抽查部分可见字段": "Additional fields are outside this sample", "检查记录": "Audit record",
  "序号重复": "Repeated squad slot", "序号超出 1–4": "Squad slot outside 1–4",
  "秒数越界": "Invalid seconds", "读数不确定": "Uncertain reading",
  "疑似异常": "Suspect", "修正版字符已独立复核": "Corrected text independently verified",
  "与指定时间不符": "Requested time differs", "未定位到指定计时器": "Requested timer not located",
});

const glyphStatuses = {match:"一致", mismatch:"不一致", readable:"可辨读", uncertain:"待确认", suspect:"疑似异常"};
const digitIssues = {duplicate_slot:"序号重复", slot_range:"序号超出 1–4", clock_seconds:"秒数越界", unreadable:"读数不确定",
  expected_mismatch:"与指定时间不符", timer_not_located:"未定位到指定计时器"};

function bindDigitAudit(c) {
  const root = document.querySelector("[data-digit-audit]");
  if (!root || !c) return;
  const path = "/api/hud-digits/audit/" + encodeURIComponent(c.id);
  const valid = () => root.isConnected && getCase()?.id === c.id;
  async function load(retry=false) {
    try {
      if (retry) root.textContent = FrameI18n.t("定位与盲读中…");
      const result = retry ? await post("/api/hud-digits/audit", {case_id:c.id,after_sha256:c.after_sha256}) : await api(path);
      if (!valid()) return;
      const r = result.report;
      if (r && (r.case_id !== c.id || r.image_sha256 !== c.after_sha256)) throw new Error("校对记录与成图不符，请重新打开。");
      const statuses = {pending:"定位与盲读中…", needs_review:"有选区需复核", checked:"已抽查",
        no_digits:"未检出数字", incomplete:"未完成", error:"未完成"};
      const rows = r?.regions || [], issues = rows.filter(row => row.reasons?.length);
      const indicator = document.querySelector("[data-audit-indicator]");
      if (indicator) indicator.hidden = !(r?.status === "needs_review" || issues.length || r?.frame_issues?.length);
      root.innerHTML = `<div class="object-head"><strong>数字自动检查</strong><span class="pill">${h(statuses[r?.status] || "尚无自动检查")}</span></div>
        ${issues.length ? '<ul class="people-list">'+issues.map(row => `<li><button type="button" class="text-btn" data-digit-region="${h(row.id)}"><code data-i18n-skip>${h(row.id)} · ${h(row.observed_text || "?")}</code> ${row.reasons.map(key => `<span>${h(digitIssues[key] || key)}</span>`).join(" · ")}</button></li>`).join("")+"</ul>" : ""}
        ${(r?.frame_issues || []).map(key => `<p class="fine">${h(digitIssues[key] || key)}</p>`).join("")}
        ${r?.more_visible ? '<small class="fine">已抽查部分可见字段</small>' : ""}
        ${r?.error ? `<p class="fine">${h(r.error)}</p>` : ""}
        <div class="row">${rows.length ? '<button type="button" class="text-btn" data-digit-open>查看选区</button>' : ""}
        ${(!r || r.status==="error") ? '<button type="button" class="text-btn" data-digit-retry>检查这张图</button>' : ""}
        ${r && r.status!=="pending" ? `<a class="text-btn" href="${h(packUrl(path))}" download="hud-digit-audit.json">检查记录</a>` : ""}</div>`;
      root.querySelector("[data-digit-open]")?.addEventListener("click", () => openHudGlyphs(c,r));
      root.querySelectorAll("[data-digit-region]").forEach(button => {
        button.onclick = () => openHudGlyphs(c, r, button.dataset.digitRegion);
      });
      root.querySelector("[data-digit-retry]")?.addEventListener("click", () => load(true));
      if (r?.status === "pending") setTimeout(() => {if (valid()) load();}, 2800);
    } catch (error) {
      if (!valid()) return;
      root.innerHTML = `<strong>数字自动检查</strong><p class="fine">${h(error.message)}</p><button class="text-btn" type="button">重试</button>`;
      root.querySelector("button").onclick = () => load();
    }
  }
  load();
}
const glyphTextPattern = /^[A-Za-z0-9][A-Za-z0-9 .:/%+_-]{0,15}$/;
function glyphBoxOK(box, width, height) {
  if (!Array.isArray(box) || box.length !== 4 || !box.every(Number.isInteger)) return false;
  const [x,y,r,b] = box;
  return x >= 0 && y >= 0 && r <= width && b <= height && r-x >= 4 && r-x <= 320 && b-y >= 6 && b-y <= 128;
}
function glyphPoint(clientX, clientY, rect, crop) {
  const [x,y,r,b] = crop;
  const roundAt = (value, start, size, lo, hi) => Math.max(lo, Math.min(hi, Math.round(lo + (value-start)*(hi-lo)/size)));
  return [roundAt(clientX,rect.left,rect.width,x,r), roundAt(clientY,rect.top,rect.height,y,b)];
}
function glyphBounds(a, b) {
  return [Math.min(a[0],b[0]), Math.min(a[1],b[1]), Math.max(a[0],b[0]), Math.max(a[1],b[1])];
}
function glyphLoupe(box, width, height) {
  const padding = Math.max(8, Math.min(24, box[3]-box[1]));
  return [Math.max(0,box[0]-padding),Math.max(0,box[1]-padding),Math.min(width,box[2]+padding),Math.min(height,box[3]+padding)];
}
function glyphReportForFrame(c, report) {
  if (!report || report.case_id !== c.id || report.image_sha256 !== c.after_sha256 ||
      !Array.isArray(report.regions)) throw new Error("校对记录与成图不符，请重新打开。");
  return report;
}
function glyphSameRegion(row, entry) {
  return entry.id === row.id && entry.bbox_xyxy?.length === 4 && row.bbox_xyxy.every((n,i) => n === entry.bbox_xyxy[i]) &&
    (entry.expected_text || "") === row.text;
}
function glyphRequest(c, regions, repair, report) {
  const rows = repair ? regions.filter(r => r.apply) : regions;
  if (!rows.length) throw new Error("请选择需要修正的字符。");
  if (rows.length > 12) throw new Error("每次最多校对 12 个选区。");
  const payload = {case_id:c.id, after_sha256:c.after_sha256};
  for (const r of rows) {
    if (!glyphBoxOK(r.bbox_xyxy,c.width,c.height)) throw new Error("选区宽须为 4–320 像素，高须为 6–128 像素。");
    if ((r.text || repair) && (!glyphTextPattern.test(r.text) || r.text.endsWith(" ")))
      throw new Error("请填入不超过 16 位的英文、数字或常用符号。");
    if (repair && r.kind === "squad_slot" && !/^[1-4]$/.test(r.text)) throw new Error("队友序号须为 1 至 4。");
  }
  if (repair) {
    for (let i=0; i<rows.length; i++) {
      const [x,y,r,b] = rows[i].bbox_xyxy;
      if (rows.slice(i+1).some(({bbox_xyxy:[left,top,right,bottom]}) => x<right && r>left && y<bottom && b>top))
        throw new Error("待修选区不能重叠。");
    }
    payload.annotation_revision = c.label_revision || null;
    if (report?.id && report.case_id === c.id && report.image_sha256 === c.after_sha256 &&
        rows.every(row => report.regions.some(e => glyphSameRegion(row,e)))) payload.inspection_id = report.id;
  }
  payload.regions = rows.map(({id,bbox_xyxy,text,kind}) => repair
    ? {id,bbox_xyxy:[...bbox_xyxy],text,kind} : {id,bbox_xyxy:[...bbox_xyxy],...(text ? {expected_text:text} : {})});
  return payload;
}

function openHudGlyphs(c, audit=null, selectedId=null) {
  const prior = c.hud_glyph_edit;
  const rows = [];
  let activeId = "", report = audit, dirty = false, locked = false, ready = false, nextId = 1, crop = null;
  const pack = packId;
  modal("HUD 字符校对", `<section id="glyph-editor">
    <div class="glyph-workspace"><div class="glyph-scene">
      <p class="form-help">在成图上点击或框选字符。拖动放大图可微调边界。</p>
      <div class="glyph-stage"><div data-glyph-stage><img draggable="false" alt="成图" src="${h(mediaUrl(c.after_url))}">
        <div class="glyph-overlay" data-glyph-overlay></div></div></div>
      <div class="glyph-toolbar"><label><span>新增选区类型</span><select data-glyph-kind class="input">
        <option value="hud_text">自定义字符</option><option value="squad_slot">队友序号 1–4</option><option value="equipment_key">装备栏字符</option></select></label>
        <button type="button" data-glyph-manual class="text-btn">手动添加选区</button></div>
      <small class="fine" data-glyph-tip hidden>请从上到下依次选择四个队友序号。</small>
    </div><div class="glyph-controls">
      <div class="glyph-select"><label><span>选区详情</span><select class="input" aria-label="选择字符选区" data-glyph-pick></select></label>
        <button type="button" class="text-btn" data-glyph-remove>删除选区</button></div>
      <p class="form-help" data-glyph-empty>请在成图上框选一个数字或字母。</p>
      <div data-glyph-fields hidden>
        <div class="glyph-loupe"><canvas data-glyph-loupe aria-label="放大查看原始像素"></canvas></div>
        <details data-glyph-coordinates><summary>手动输入坐标</summary><div class="review-coords">${["左 X","上 Y","右 X","下 Y"].map((v,i) =>
          `<label><span>${v}</span><input class="input" type="number" min="0" step="1" data-glyph-coordinate="${i}"></label>`).join("")}</div></details>
        <div class="field-row"><label><span>标签类型</span><select class="input" data-glyph-role><option value="hud_text">自定义字符</option><option value="squad_slot">队友序号</option><option value="equipment_key">装备栏字符</option></select></label>
        <label><span>预期字符</span><input class="input" maxlength="16" data-glyph-text autocomplete="off" spellcheck="false" placeholder="不确定时留空"></label></div>
        <label class="check-option"><input type="checkbox" data-glyph-apply><span>确认此文字并用于修图</span></label>
        <div data-glyph-reading class="glyph-reading"></div>
      </div>
      ${prior?.verification ? `<p class="fine"><span>区外变动像素</span> · <b>${h(prior.verification.outside_changed_pixels ?? "—")}</b></p>` : ""}
    </div></div>
    <div class="glyph-foot"><div><p class="form-error" role="alert" data-glyph-error hidden></p><p class="fine" role="status" data-glyph-status></p></div>
      ${state.config.gemini_available ? '<label class="check-option"><input type="checkbox" data-glyph-recheck checked><span>保存后复核</span></label>' : ""}
      <button class="btn secondary" type="button" data-glyph-inspect>盲读全部选区</button>
      <button class="btn lime" type="button" data-glyph-save>另存修正版</button></div></section>`);
  const root = $("#glyph-editor",dialog), find = key => root.querySelector(`[data-glyph-${key}]`);
  const stage = find("stage"), image = stage.querySelector("img"), canvas = find("loupe"), overlay = find("overlay");
  const field = find("text"), apply = find("apply"), coords = [...root.querySelectorAll("[data-glyph-coordinate]")];
  const selected = () => rows.find(r => r.id === activeId);
  const current = () => root.isConnected && dialog.open && packId === pack && getCase()?.id === c.id && getCase()?.after_sha256 === c.after_sha256;
  const changed = () => { dirty = true; draftChanged = true; };
  const error = message => { find("error").textContent = message; find("error").hidden = !message; };
  const hasReader = Boolean(state.config.gemini_available);
  function fill(entries) {
    rows.length = 0;
    for (const entry of entries || []) {
      if (!glyphBoxOK(entry.bbox_xyxy,c.width,c.height)) continue;
      const old = prior?.regions?.find(r => r.id === entry.id);
      const kind = entry.kind || old?.kind;
      rows.push({id:entry.id,bbox_xyxy:[...entry.bbox_xyxy],text:entry.expected_text ?? entry.text ?? "",
        kind:["squad_slot","equipment_key"].includes(kind) ? kind : "hud_text",apply:false});
    }
    activeId = rows[0]?.id || "";
  }
  function renderImages(dragBox = null) {
    const boxes = rows.map(r => [r.bbox_xyxy,r.id === activeId]);
    if (dragBox) boxes.push([dragBox,true]);
    overlay.replaceChildren(...boxes.map(([[x,y,r,b],active]) => {
      const el = document.createElement("span");
      el.className = active ? "selected" : "";
      Object.assign(el.style,{left:100*x/c.width+"%",top:100*y/c.height+"%",width:100*(r-x)/c.width+"%",height:100*(b-y)/c.height+"%"});
      return el;
    }));
    const row = selected();
    crop = ready && row ? glyphLoupe(row.bbox_xyxy,c.width,c.height) : null;
    if (!crop) return;
    const [x,y,r,b] = crop, w = r-x, height = b-y, scale = Math.min(8,Math.max(1,Math.floor(640/w)));
    canvas.width = w*scale; canvas.height = height*scale;
    const ctx = canvas.getContext("2d");
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(image,x,y,w,height,0,0,canvas.width,canvas.height);
    const [left,top,right,bottom] = dragBox || row.bbox_xyxy;
    ctx.strokeStyle = "#44d62c"; ctx.lineWidth = 1.5;
    ctx.strokeRect((left-x)*scale,(top-y)*scale,(right-left)*scale,(bottom-top)*scale);
  }
  function paint() {
    const row = selected();
    const reading = row && report?.regions.find(e => glyphSameRegion(row,e));
    const pick = find("pick");
    pick.replaceChildren(...(rows.length ? rows.map(r => {
      const option = document.createElement("option");
      option.value = r.id; option.textContent = r.id + (r.text ? " · " + r.text : ""); option.dataset.i18nSkip = ""; return option;
    }) : [new Option("尚未选择字符","")]));
    pick.value = activeId;
    find("fields").hidden = !row; find("empty").hidden = Boolean(row);
    find("remove").disabled = !row || locked; pick.disabled = !row || locked;
    find("manual").disabled = !ready || locked;
    find("inspect").disabled = !hasReader || !rows.length || locked || !ready;
    find("save").disabled = locked || !ready || !rows.some(r => r.apply && r.text);
    if (!locked) {
      const verified = prior?.regions?.length && report && prior.regions.every(p =>
        report.regions.some(e => glyphSameRegion(p,e) && e.status === "match"));
      find("status").textContent = verified ? "修正版字符已独立复核" : !hasReader ? "启用 Gemini 后可盲读选区。" :
        prior && !report ? "新版本待独立复读。" : "";
    }
    root.querySelectorAll("input, [data-glyph-kind], [data-glyph-role]").forEach(el => { el.disabled = locked; });
    if (row) {
      if (field.value !== row.text) field.value = row.text;
      find("role").value = row.kind;
      apply.checked = row.apply; apply.disabled = !row.text || locked;
      coords.forEach((el,i) => {el.value = row.bbox_xyxy[i];});
      const conclusion = reading?.status === "readable" && reading.expected_text && reading.expected_text === reading.observed_text
        ? "一致" : glyphStatuses[reading?.status] || "尚未校对";
      find("reading").innerHTML = `<span>校对结论</span><strong>${h(conclusion)}</strong>` +
        (reading ? `<span>独立读数</span><code data-i18n-skip>${h(reading.observed_text || "—")}</code>
        ${(reading.reasons || []).map(key => `<small>${h(digitIssues[key] || key)}</small>`).join("")}
        <small data-i18n-skip>${h(reading.evidence || "")}</small>` : "");
    }
    renderImages();
  }
  function add(box) {
    if (rows.length >= 12) { error("每次最多校对 12 个选区。"); return; }
    if (!glyphBoxOK(box,c.width,c.height)) { error("选区宽须为 4–320 像素，高须为 6–128 像素。"); return; }
    const kind = find("kind").value;
    let id, text = "";
    if (kind === "squad_slot") {
      const n = [1,2,3,4].find(i => !rows.some(r => r.id === "squad_slot_"+i));
      if (!n) {error("四个队友序号均已选取。"); return;}
      id = "squad_slot_"+n; text = String(n);
    } else {
      do { id = kind+"_"+nextId++; } while (rows.some(r => r.id === id));
    }
    rows.push({id,kind,text,bbox_xyxy:box,apply:false}); activeId = id; changed(); error(""); paint();
  }
  function centredBox([x,y]) {
    const w=Math.min(c.width,12), height=Math.min(c.height,16);
    const left=Math.max(0,Math.min(c.width-w, x-Math.floor(w/2))), top=Math.max(0,Math.min(c.height-height,y-Math.floor(height/2)));
    return [left,top,left+w,top+height];
  }
  function bindDraw(el, isLoupe) {
    let start = null, frame = null;
    const point = e => glyphPoint(e.clientX,e.clientY,el.getBoundingClientRect(),frame);
    el.onpointerdown = e => {
      if (locked || !ready || e.button !== 0 || !e.isPrimary || (isLoupe && !crop)) return;
      frame = isLoupe ? [...crop] : [0,0,c.width,c.height]; start = point(e); el.setPointerCapture(e.pointerId);
    };
    el.onpointermove = e => {if (start) renderImages(glyphBounds(start,point(e)));};
    el.onpointercancel = () => {start = null; renderImages();};
    el.onpointerup = e => {
      if (!start) return;
      const end = point(e), box = glyphBounds(start,end), click = box[2]-box[0] < 3 && box[3]-box[1] < 3;
      start = null;
      if (isLoupe) {
        if (!click && glyphBoxOK(box,c.width,c.height)) {selected().bbox_xyxy = box; selected().apply=false; changed(); error("");}
        else if (!click) error("选区宽须为 4–320 像素，高须为 6–128 像素。");
        paint();
      } else {
        const hit = click && rows.find(({bbox_xyxy:[x,y,r,b]}) => end[0]>=x && end[0]<r && end[1]>=y && end[1]<b);
        if (hit) {activeId=hit.id; paint();} else add(click ? centredBox(end) : box);
        renderImages();
      }
    };
  }
  bindDraw(stage,false); bindDraw(canvas,true);
  find("manual").onclick = () => {add(centredBox([c.width>>1,c.height>>1])); find("coordinates").open = true; coords[0].focus();};
  find("pick").onchange = e => {activeId=e.target.value; error(""); paint();};
  find("kind").onchange = e => {find("tip").hidden = e.target.value !== "squad_slot";};
  find("remove").onclick = () => {const index = rows.findIndex(r => r.id === activeId); if (index<0) return;
    rows.splice(index,1); activeId=rows[Math.min(index,rows.length-1)]?.id || ""; changed(); error(""); paint();};
  field.oninput = () => {selected().text=field.value; selected().apply=false; changed(); error(""); paint();};
  find("role").onchange = e => {selected().kind=e.target.value; selected().apply=false; changed(); paint();};
  apply.onchange = () => {selected().apply=apply.checked; changed(); paint();};
  coords.forEach(el => { el.onchange = () => {
    const box = coords.map(input => input.valueAsNumber);
    if (glyphBoxOK(box,c.width,c.height)) {selected().bbox_xyxy=box; selected().apply=false; changed(); error(""); paint();}
    else error("选区宽须为 4–320 像素，高须为 6–128 像素。");
  };});
  async function run(repair) {
    if (locked || !current()) return;
    error("");
    try {
      if (selected() && coords.some((el,i) => el.valueAsNumber !== selected().bbox_xyxy[i]))
        throw new Error("选区宽须为 4–320 像素，高须为 6–128 像素。");
      const payload = glyphRequest(c,rows,repair,report);
      if (repair && find("recheck")?.checked) payload.recheck = true;
      dirty = true; locked = true; busy = true; paint();
      find("status").textContent = repair ? "正在保存修正版…" : "正在盲读局部字符…";
      const result = await post(repair ? "/api/edits/hud-glyphs" : "/api/hud-glyphs/inspect",payload);
      if (!current()) return;
      if (repair) {
        const saved = result.case;
        if (!saved?.id || saved.parent_case_id!==c.id || !saved.after_sha256)
          throw new Error("服务返回了无效的数据，请刷新后重试。");
        if (result.task) rememberTask(result.task);
        state.cases = [saved,...state.cases.filter(item => item.id!==saved.id)];
        let notice = "局部字符修正版已保存。";
        if (payload.recheck) {
          const verified = result.report;
          const bound = verified?.case_id===saved.id && verified.image_sha256===saved.after_sha256 && Array.isArray(verified.regions);
          if (!bound || result.recheck_error) notice = "已保存，复核未完成，可重新盲读。";
          else notice = payload.regions.every(r => verified.regions.some(e => glyphSameRegion(r,e) && e.status==="match"))
            ? "像素修改已保存，字符已复核。" : "已保存，部分字符待复核。";
        }
        draftChanged=false; dialog.close(); selectCase(saved.id); toast(notice);
      } else {
        report=glyphReportForFrame(c,result.report);
        draftChanged=rows.some(r => r.apply);
      }
    } catch (err) {if (current()) error(err.message);}
    finally {busy=false; locked=false; if (current()) paint();}
  }
  find("inspect").onclick = () => run(false); find("save").onclick = () => run(true);
  const loaded = () => {ready=image.naturalWidth===c.width && image.naturalHeight===c.height;
    if (!ready) error("无法载入这张成图。"); paint();};
  image.onload=loaded; image.onerror=() => {ready=false; error("无法载入这张成图。"); paint();};
  fill(audit ? [...audit.regions].sort((a,b) => Boolean(b.reasons?.length)-Boolean(a.reasons?.length)) : prior?.regions);
  if (selectedId && rows.some(row => row.id === selectedId)) activeId = selectedId;
  paint(); if (image.complete) loaded();
  if (audit) return;
  api("/api/hud-glyphs/inspections/"+encodeURIComponent(c.id),{cache:"no-store"}).then(({report:existing}) => {
    if (!existing || dirty || !current()) return;
    report=glyphReportForFrame(c,existing); fill(report.regions); paint();
  }).catch(() => {if (!dirty && current()) error("无法读取上次校对记录。");});
}
