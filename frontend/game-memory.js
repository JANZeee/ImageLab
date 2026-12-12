"use strict";

const memoryTerms = {
  first_person:"第一人称", third_person:"第三人称", top_down:"俯视", isometric:"等距", side_view:"侧视", rhythm_lane:"音轨",
  pixel:"像素字体", condensed_sans:"窄体无衬线", sans:"无衬线", serif:"衬线", monospace:"等宽",
  transparent_overlay:"透明叠层", translucent_panels:"半透明面板", opaque_panels:"不透明面板", mixed:"混合",
  sparse:"稀疏", moderate:"适中", dense:"密集", unknown:"未确定",
  top_left:"左上", top_center:"顶部中央", top_right:"右上", middle_left:"左侧中央", middle_center:"屏幕中央",
  middle_right:"右侧中央", bottom_left:"左下", bottom_center:"底部中央", bottom_right:"右下",
  radar:"雷达", minimap:"小地图", health:"生命值", armor:"护甲", ammo:"弹药", shield:"护盾", energy:"能量",
  speed:"速度", timer:"计时器", score:"比分", combo:"连击", currency:"金钱", lap:"圈数", position:"排名",
  alive_count:"存活人数", roster:"队员名单", slot_key:"栏位按键", weapon:"武器", message_log:"消息记录",
  ship_status:"飞船状态", toolbar:"工具栏", turn:"回合", resources:"资源", compass:"罗盘",
  digits:"数字", clock:"时钟", numeric_pair:"成对数字", short_key:"短按键", text:"文本", gauge_only:"仅仪表", icon_only:"仅图标",
};
FrameI18n.add({
  ...Object.fromEntries(Object.entries(memoryTerms).map(([key,label]) => [label,key.replaceAll("_"," ")])),
  "游戏记忆":"Game memory","使用匹配的游戏记忆":"Use matching game memory","实机来源":"Gameplay sources",
  "从实机截图学习":"Learn from gameplay screenshots","暂时停用":"Disable","重新启用":"Enable",
  "这个游戏还没有记忆。":"No memory for this game yet.","正在读取游戏记忆…":"Loading game memory…",
  "正在分析实机参考…":"Inspecting gameplay references…","已停用":"Disabled","非游玩画面":"Not gameplay",
  "实机截图来源":"Screenshot source","界面特征":"UI traits","显示形式":"Readout type",
  "每张新实机截图独立读取两次，仅使用一致的特征。":"Each new gameplay reference is read twice independently. Only matching observations are used.",
  "已记录的参考图":"Saved references","暂无可辨识的 HUD":"No identifiable HUD",
  "游戏记忆已更新。":"Game memory updated.","已检查现有参考。":"Existing references checked.",
  "记住本图的复读问题":"Remember reading issues from this frame","历史复读问题":"Past reading issues",
  "字符未读全":"Incomplete reading","文字与盲读不一致":"Conflicting transcription","查看来源成图":"View source frame",
});

function memoryCard(row) {
  const tr = key => `<span>${h(memoryTerms[key] || key)}</span>`;
  const traits = row.traits;
  const source = safeUrl(row.source_url);
  const path = packUrl("/api/game-memory/" + encodeURIComponent(row.game) + "/" + encodeURIComponent(row.sha256) + ".png");
  const visible = traits.widgets.map(w => `<tr><td>${tr(w.widget)}</td><td>${tr(w.region)}</td><td>${tr(w.readout)}</td></tr>`).join("");
  return `<article class="memory-card"><div class="memory-summary">
    <a href="${h(path)}" target="_blank" rel="noopener"><img src="${h(path)}" loading="lazy" alt=""></a>
    <div><strong>界面特征</strong><p>${[traits.camera,traits.typography,traits.panels,traits.density].filter(v=>v!=="unknown").map(tr).join(" · ") || "—"}</p>
    ${source ? `<a href="${h(source)}" target="_blank" rel="noopener noreferrer">实机截图来源</a>` : ""}
    <small data-i18n-skip>${h(row.model)} / ${h(row.crosscheck_model)} · ${h(row.sha256.slice(0,10))}</small></div></div>
    ${visible ? `<table><thead><tr><th>HUD</th><th>屏幕区域</th><th>显示形式</th></tr></thead><tbody>${visible}</tbody></table>` : '<p class="fine">暂无可辨识的 HUD</p>'}
    <div class="memory-actions">${!traits.gameplay ? '<span>非游玩画面</span>' :
      `${row.enabled ? "" : '<small>已停用</small>'}<button type="button" class="text-btn" data-memory-toggle="${h(row.sha256)}" data-enable="${!row.enabled}">${row.enabled ? "暂时停用" : "重新启用"}</button>`}</div></article>`;
}

function openGameMemory(c) {
  const games = (state.config.gameplay_fidelity_games || []).filter(key=>fidelityGames.has(key));
  const prompt = c?.generation?.prompt || c?.generation_origin?.prompt || c?.title || "";
  const currentGame = c?.generation?.game_memory?.game || inferFidelityGame(prompt,games);
  const selected = currentGame || games[0];
  modal("游戏记忆", `<section id="game-memory"><div class="memory-controls"><select aria-label="游戏" id="memory-game">
    ${games.map(key=>`<option value="${h(key)}" data-i18n-skip ${key===selected?"selected":""}>${h(fidelityGames.get(key))}</option>`).join("")}</select>
    <button type="button" class="btn lime" id="memory-learn">从实机截图学习</button></div>
    <p class="fine">每张新实机截图独立读取两次，仅使用一致的特征。</p>
    ${currentGame && c?.after_sha256 ? '<button type="button" id="memory-check" class="text-btn">记住本图的复读问题</button>' : ""}
    <p role="status"></p><div class="memory-cards"></div></section>`);
  const root=$("#game-memory",dialog), select=$("#memory-game",root), learn=$("#memory-learn",root);
  const status=$("[role=status]",root), cards=$(".memory-cards",root);
  const check=$("#memory-check",root);
  const pack=packId;
  let serial=0;
  async function update(action, extra={}) {
    const n=++serial, game=select.value;
    const current=()=>n===serial && root.isConnected && pack===packId;
    learn.disabled=true;
    select.disabled=Boolean(action);
    if(check){check.hidden=game!==currentGame;check.disabled=true;}
    cards.replaceChildren();
    status.textContent=FrameI18n.t(action==="learn"?"正在分析实机参考…":"正在读取游戏记忆…");
    try {
      const result=action ? await post("/api/game-memory/"+action,{game,...extra}) : await api("/api/game-memory/"+encodeURIComponent(game));
      if(!current()) return;
      const checks=(result.checks || []).map(row=>`<article class="memory-card"><strong>历史复读问题</strong>
        <ul>${row.issues.map(i=>`<li><span>${h(memoryTerms[i.field] || i.field)}</span> · <span>${i.reason==="incomplete_reading"?"字符未读全":"文字与盲读不一致"}</span></li>`).join("")}</ul>
        <a href="${h(packUrl("/?case="+encodeURIComponent(row.case_id)+"#workspace",row.pack))}">查看来源成图</a>
        <div class="memory-actions">${row.enabled?"":"<small>已停用</small>"}<button type="button" class="text-btn" data-kind="check" data-memory-toggle="${h(row.sha256)}" data-enable="${!row.enabled}">${row.enabled?"暂时停用":"重新启用"}</button></div></article>`);
      cards.innerHTML=[...result.observations.map(memoryCard),...checks].join("");
      status.textContent=cards.childElementCount ? action==="learn" ? FrameI18n.t(result.added ? "游戏记忆已更新。" : "已检查现有参考。") : "" : FrameI18n.t("这个游戏还没有记忆。");
    } catch(error) { if(current()) status.textContent=error.message; }
    finally { if(current()){select.disabled=false; learn.disabled=!state.config.gemini_available;if(check) check.disabled=false;} }
  }
  cards.onclick=e=>{
    const button=e.target.closest("[data-memory-toggle]");
    if(button) update("enable",{sha256:button.dataset.memoryToggle,enabled:button.dataset.enable==="true",kind:button.dataset.kind || "observation"});
  };
  select.onchange=()=>update();
  if(check) check.onclick=()=>update("check",{case_id:c.id,after_sha256:c.after_sha256});
  learn.onclick=()=>update("learn", c?.id ? {case_id:c.id} : {});
  update();
}
