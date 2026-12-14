"use strict";

FrameI18n.add({
  "预设人物框": "Plan people",
  "人物布局": "People layout",
  "附加人物轮廓图引导位置": "Guide placement with a silhouette image",
  "已附加轮廓图": "Silhouette guide used",
  "请先设置人物框再启用轮廓引导。": "Add a planned box before enabling the silhouette guide.",
  "恢复自动布局": "Reset to automatic",
  "预设框数量": "Planned boxes",
  "不预设": "Off",
  "人物（不限）": "Person",
  "行人": "Pedestrian",
  "玩家": "Player",
  "拖动框调整位置，拖动右下角缩放。标注以成图复核为准。":
    "Drag boxes to move or resize from the lower right. Labels are checked against the generated image.",
  "方向键移动，按住 Shift 调整大小": "Move with arrow keys. Hold Shift to resize.",
  "左、上、右、下，范围 0–1000": "Left, top, right, bottom on a 0–1000 scale",
  "人物框重叠过多，请调整位置。": "The planned boxes overlap too much. Move them apart.",
  "请检查人物框的类别。": "Check the label for each planned box.",
  "仅在游玩场景中规划人物框。": "People layout is available for gameplay scenes only.",
  "人物布局最多支持 8 个框。": "A layout supports up to 8 boxes.",
  "人物框越界或过小，请调整后重试。": "One of the boxes is too small or outside the image.",
  "人物框重叠过多，请调整后重试。": "The planned boxes overlap too much. Move them apart.",
}, [[/^预设人物框 × (\d+)$/, "People × $1"], [/^人物框 (\d+)$/, "Box $1"]]);

// Use half-open XYXY edges in thousandths of the frame, independent of display scale.
function movePersonBox([l,t,r,b], dx, dy, resize) {
  const clamp = (value, lo, hi) => Math.max(lo,Math.min(hi,Math.round(value)));
  if (resize) return [l,t,clamp(r+dx,l+24,1000),clamp(b+dy,t+55,1000)];
  const x = clamp(dx,-l,1000-r), y = clamp(dy,-t,1000-b);
  return [l+x,t+y,r+x,b+y];
}

function personConflict([l,t,r,b], [x,y,u,v]) {
  const intersection = Math.max(0,Math.min(r,u)-Math.max(l,x))*Math.max(0,Math.min(b,v)-Math.max(t,y));
  return intersection >= .6*Math.min((r-l)*(b-t),(u-x)*(v-y));
}

function personBoxCount(rows, count, category) {
  const next = rows.slice(0,count);
  for (let i=next.length; i<count; i++) {
    const centered = Math.round((i+.5)*1000/count);
    const candidates = [centered,500,250,750,125,375,625,875,65,935].flatMap(x =>
      [350,90,635].map(y => [x-46,y,x+46,y+295]));
    const box = candidates.find(b => next.every(row => !personConflict(b,row.bbox_xyxy)));
    next.push({category,bbox_xyxy:box || candidates[0]});
  }
  return next;
}

function bindPersonPlan(panel, summary, plan, ratio) {
  panel.hidden = false;
  panel.innerHTML = `<div class="person-plan-head">
      <button type="button" class="text-btn" data-person-add>预设人物框</button>
      <strong>人物布局</strong>
      <button type="button" class="text-btn" data-person-reset>恢复自动布局</button>
    </div>
    <div class="person-plan-body">
      <div class="person-plan-stage"></div>
      <div class="person-plan-side">
        <label>预设框数量<select data-person-count>
          <option value="0">不预设</option>
          ${Array.from({length:8},(_,i)=>`<option value="${i+1}">${i+1}</option>`).join("")}
        </select></label>
        <label><span data-person-selection></span><select data-person-category>
          <option value="person">人物（不限）</option><option value="player">玩家</option>
          <option value="pedestrian">行人</option>
        </select></label>
        <span title="左、上、右、下，范围 0–1000"><code data-person-coordinates></code></span>
      </div>
    </div>
    <p class="form-help">拖动框调整位置，拖动右下角缩放。标注以成图复核为准。</p>
    <label class="person-guide-option"><input type="checkbox" data-person-guide name="people_guide"><span>附加人物轮廓图引导位置</span></label>
    <p class="form-error" role="alert" hidden>人物框重叠过多，请调整位置。</p>`;
  const find = selector => panel.querySelector(selector);
  const stage = find(".person-plan-stage"), count = find("[data-person-count]");
  const category = find("[data-person-category]"), reset = find("[data-person-reset]");
  const add = find("[data-person-add]"), warning = find("[role=alert]");
  const initial = plan?.targets || [];
  stage.style.aspectRatio = ratio === "16:9" ? "16/9" : "3/2";
  let rows, active, dirty;

  function refresh() {
    let conflict = false;
    rows.forEach(({bbox_xyxy:box},i) => {
      const node = stage.children[i], [l,t,r,b] = box;
      node.setAttribute("aria-pressed", String(i === active));
      node.classList.toggle("overlap", rows.some((other,j) => i !== j && personConflict(box,other.bbox_xyxy)));
      if (node.classList.contains("overlap")) conflict = true;
      Object.assign(node.style,{left:l/10+"%",top:t/10+"%",width:(r-l)/10+"%",height:(b-t)/10+"%"});
    });
    warning.hidden = !conflict;
    reset.hidden = !dirty;
    if (!rows.length) return;
    find("[data-person-selection]").textContent = "人物框 " + (active+1);
    category.value = rows[active].category;
    find("[data-person-coordinates]").textContent = rows[active].bbox_xyxy.join(", ");
  }

  function render() {
    count.value = String(rows.length);
    summary.innerHTML = rows.length ? ` · <span>预设人物框 × ${rows.length}</span>` : "";
    add.hidden = Boolean(rows.length);
    find(".person-guide-option").hidden = !rows.length;
    if (!rows.length) find("[data-person-guide]").checked = false;
    for (const selector of ["strong",".person-plan-body",".form-help"]) find(selector).hidden = !rows.length;
    stage.innerHTML = rows.map((row,i) => `<button type="button" data-person-box="${i}"
      aria-label="人物框 ${i+1}" title="方向键移动，按住 Shift 调整大小">${i+1}<i></i></button>`).join("");
    refresh();
  }

  function automatic() {
    rows = initial.map(({category,bbox_xyxy})=>({category,bbox_xyxy:[...bbox_xyxy]}));
    active = 0;
    dirty = false;
    render();
  }
  function setCount(n) {
    rows = personBoxCount(rows,n,rows[active]?.category || "person");
    active = Math.max(0,n-1);
    dirty = true;
    render();
  }
  reset.onclick = automatic;
  add.onclick = () => setCount(1);
  count.onchange = () => setCount(Number(count.value));
  category.onchange = () => { rows[active].category = category.value; dirty = true; refresh(); };

  function update(box) {
    if (box.every((v,i)=>v===rows[active].bbox_xyxy[i])) return;
    rows[active].bbox_xyxy = box;
    dirty = true;
    refresh();
  }
  stage.addEventListener("focusin", event => {
    active = Number(event.target.dataset.personBox);
    refresh();
  });
  stage.onkeydown = event => {
    const delta = {ArrowUp:[0,-5], ArrowDown:[0,5], ArrowLeft:[-5,0], ArrowRight:[5,0]}[event.key];
    if (!delta) return;
    event.preventDefault();
    update(movePersonBox(rows[active].bbox_xyxy,...delta,event.shiftKey));
  };
  stage.onpointerdown = event => {
    const node = event.target.closest("[data-person-box]");
    if (!node || event.button !== 0 || !event.isPrimary) return;
    event.preventDefault();
    node.focus({preventScroll:true});
    node.setPointerCapture(event.pointerId);
    const box = rows[active].bbox_xyxy, resize = event.target.tagName === "I";
    const {width,height} = stage.getBoundingClientRect();
    node.onpointermove = move => {
      if (move.pointerId !== event.pointerId) return;
      update(movePersonBox(box,(move.clientX-event.clientX)*1000/width,(move.clientY-event.clientY)*1000/height,resize));
    };
    node.onlostpointercapture = () => { node.onpointermove = null; };
  };
  automatic();
  return () => {
    if (!dirty) return undefined;
    if (!warning.hidden) throw new Error("人物框重叠过多，请调整位置。");
    return rows.map(({category,bbox_xyxy})=>({category,bbox_xyxy:[...bbox_xyxy]}));
  };
}
