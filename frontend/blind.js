"use strict";

const $ = (id) => document.getElementById(id);
const pack = new URL(location.href).searchParams.get("pack");
const query = pack ? "?pack=" + encodeURIComponent(pack) : "";
const token = location.hash.slice(1);
let current = null;

function element(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  Object.entries(attrs).forEach(([k, v]) => {
    if (k === "onClick") node.addEventListener("click", v);
    else if (k === "class") node.className = v;
    else node.setAttribute(k, v);
  });
  node.append(...children);
  return node;
}
const div = (classes, ...items) => element("div", { class: classes }, ...items);
const text = (s) => element("p", { class: "meta" }, s);
const heading = (s) => element("h2", {}, s);
const link = (s, href) => element("a", { class: "btn secondary", href }, s);
const btn = (s, fn, kind = "secondary") =>
  element("button", { type: "button", class: "btn " + kind, onClick: fn }, s);
const title = (main, sub) => {
  $("heading").textContent = main;
  $("sub").textContent = sub;
};
const screen = (...nodes) => $("content").replaceChildren(...nodes);
const notice = (s = "") => {
  $("notice").hidden = !s;
  $("notice").textContent = s;
};
function apiPath(suffix = "") {
  return "/api/blind/" + token + suffix;
}
async function api(path, body) {
  const r = await fetch(
    path + query,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  const v = await r.json();
  if (!r.ok) throw Error(v.error || "请求失败。");
  return v;
}
function onSubmit(form, callback) {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const submitter = form.querySelector("[type=submit]");
    if (submitter.disabled) return;
    submitter.disabled = true;
    notice();
    try {
      await callback();
    } catch (error) {
      notice(error.message);
    } finally {
      submitter.disabled = false;
    }
  });
}
function inputLabel(label, name, attrs = {}) {
  return element(
    "label",
    {},
    label,
    element("input", { class: "input", name, ...attrs }),
  );
}
function submitButton(label) {
  return element("button", { type: "submit", class: "btn lime" }, label);
}
function shareLink(t) {
  return location.origin + "/blind" + query + "#" + t;
}
function shareField(label, t) {
  const input = element("input", {
    class: "input",
    readonly: "",
    value: shareLink(t),
    "aria-label": label,
  });
  input.onclick = () => input.select();
  return element(
    "label",
    {},
    label,
    input,
    btn(
      "复制链接",
      async (event) => {
        const button = event.currentTarget;
        try {
          await navigator.clipboard.writeText(input.value);
          button.textContent = "已复制";
        } catch {
          input.select();
        }
      },
      "secondary compact",
    ),
  );
}
async function setup() {
  const catalog = await api("/api/cases");
  const cases = catalog.cases.filter(c => c.source_kind !== "generated_scene");
  title(
    "创建盲评批次",
    "选定成图后分别分配给两位评审。提交会绑定到本次冻结的图像。",
  );
  $("actions").replaceChildren(link("返回工作台", "/" + query));
  const boxes = cases.map((c) =>
    element("input", { type: "checkbox", value: c.id }),
  );
  const names = div(
    "lane",
    heading("分配评审"),
    inputLabel("评审 A 代号", "a", { required: "", maxlength: "32" }),
    inputLabel("评审 B 代号", "b", { required: "", maxlength: "32" }),
    submitButton("创建批次并获取链接"),
  );
  const counter = element("p", { class: "meta", role: "status" }, "已选 0 项");
  const refresh = () => {
    counter.textContent =
      "已选 " + boxes.filter((b) => b.checked).length + " 项，最多 48 项";
  };
  boxes.forEach((b) => (b.onchange = refresh));
  const list = div(
    "case-list",
    ...cases.map((c, i) => {
      const shipped = ["procedural_game", "game_screenshot_composite", "public_reference", "licensed_game_composite"].includes(c.source_kind);
      const attrs = shipped ? {} : { "data-i18n-skip": "" };
      return element("label", { class: "check" }, boxes[i], element("span", attrs, c.title || c.id));
    }),
  );
  const form = element(
    "form",
    { class: "split" },
    div(
      "panel lane",
      heading("候选图像"),
      counter,
      div(
        "choices",
        ...["dev", "test"].map((split, i) =>
          btn(["选择开发集", "选择测试集"][i], () => {
            boxes.forEach((b, n) => (b.checked = cases[n].split === split));
            refresh();
          }),
        ),
      ),
      list,
    ),
    div("panel", names),
  );
  onSubmit(form, async () => {
    const resp = await api("/api/blind/batches", {
      case_ids: boxes.filter((b) => b.checked).map((b) => b.value),
      reviewers: [form.elements.a.value, form.elements.b.value],
    });
    location.hash = resp.manager_token;
  });
  screen(form);
}
const verdictName = {
  pass: "通过",
  fail: "不通过",
  uncertain: "看不清 / 无法确定",
};
function verdictSelect(title, name) {
  return element(
    "label",
    {},
    title,
    element(
      "select",
      { class: "input", required: "", name },
      element("option", { value: "" }, "请选择"),
      ...Object.entries(verdictName).map(([k, v]) =>
        element("option", { value: k }, v),
      ),
    ),
  );
}
function saveFile(value, filename) {
  const u = URL.createObjectURL(
    new Blob([JSON.stringify(value, null, 2)], { type: "application/json" }),
  );
  const a = element("a", { href: u, download: filename });
  a.click();
  setTimeout(() => URL.revokeObjectURL(u), 5000);
}
function manager() {
  const tasks = current.tasks;
  const paired = tasks.filter((t) => t.submitted === 2);
  const resolved = paired.filter((t) => t.decision);
  title(
    "盲评协调台",
    tasks.length +
      " 组图像 · " +
      paired.length +
      " 组双人已提交 · " +
      resolved.length +
      " 组已裁决",
  );
  $("actions").replaceChildren(
    link("返回工作台", "/" + query),
    btn("刷新进度", load),
  );
  const rows = tasks.map((t) => {
    const status = t.decision
      ? "已裁决"
      : t.submitted === 2
        ? "待裁决"
        : "已提交 " + t.submitted + " / 2";
    const pieces = [
      div("lane", element("strong", {}, t.case_id), text(status)),
    ];
    if (t.agreement) {
      const ag = t.agreement;
      pieces.push(
        text(
          (ag.intent_agrees ? "意图一致" : "意图有分歧") +
            " · " +
            (ag.background_agrees ? "背景一致" : "背景有分歧") +
            " · " +
            (ag.both_empty
              ? "双方均无框"
              : "同类框 F1 " + ag.box_f1_at_05.toFixed(2)),
        ),
      );
      if (!t.decision) pieces.push(btn("打开裁决", () => openTask(t)));
    }
    return div("item", ...pieces);
  });
  const exports = resolved.length
    ? [
        btn("导出已裁决参考", () =>
          saveFile(
            {
              protocol: "framelab-blind-v1",
              batch_id: current.batch_id,
              pack: pack || "base",
              paired_count: paired.length,
              adjudicated_count: resolved.length,
              cases: resolved.map((t) => ({
                case_id: t.case_id,
                instruction: t.instruction,
                before_sha256: t.before_sha256,
                after_sha256: t.after_sha256,
                width: t.width,
                height: t.height,
                reviews: t.reviews,
                agreement: t.agreement,
                adjudication: t.decision,
              })),
            },
            "blind-adjudications.json",
          ),
        ),
      ]
    : [];
  screen(
    div(
      "split",
      div(
        "panel lane",
        heading("批次进度"),
        ...rows,
        ...exports,
        text("裁决独立保存。导出的参考文件含候选图摘要，按需用于后续评测。"),
      ),
      div(
        "panel links",
        heading("本机席位链接"),
        text(
          "分别将 A、B 链接交给不同评审。请保存协调链接，以便稍后查看结果。",
        ),
        ...current.reviewers.map((r) =>
          shareField("评审 " + r.role + " · " + r.name, r.token),
        ),
        shareField("协调链接", token),
      ),
    ),
  );
}
function reviewer() {
  const pending = current.tasks.find((t) => !t.submitted);
  if (pending) return openTask(pending);
  title(
    "本轮已提交",
    "评审 " + current.name + " · 已完成 " + current.tasks.length + " 组图像",
  );
  $("actions").replaceChildren();
  screen(
    div(
      "panel lane",
      heading("提交已保存"),
      text("可以关闭本页，由协调者在两位评审完成后检查分歧。"),
    ),
  );
}
function openTask(task) {
  notice();
  const managing = current.role === "manager";
  const completed = current.tasks.filter((t) => t.submitted).length;
  title(
    managing ? "裁决独立标注" : "评审 " + current.name,
    managing
      ? task.case_id
      : "已提交 " + completed + " / " + current.tasks.length + " 组",
  );
  $("actions").replaceChildren(...(managing ? [btn("返回进度", manager)] : []));
  const makeImage = (frame, cls) =>
    element("img", {
      class: cls,
      src: apiPath("/" + task.id + "/" + frame) + query,
      alt: frame === "before" ? "编辑前图像" : "编辑后图像",
    });
  const canvas = element("canvas", {
    width: task.width,
    height: task.height,
    "aria-label": "在编辑后图像上拖动绘制边界框",
  });
  const after = makeImage("after", "frame");
  const imageArea = div("canvas-wrap", after, canvas);
  let objects = [],
    preview = null;
  const category = element("input", {
    class: "input",
    placeholder: "例如 vehicle",
    maxlength: "80",
    list: "known-categories",
  });
  const categories = element(
    "datalist",
    { id: "known-categories" },
    ...["vehicle", "robot", "character", "health_bar", "object"].map((v) =>
      element("option", { value: v }),
    ),
  );
  const boxList = div("lane"),
    refSummary = element(
      "details",
      { open: "" },
      element("summary", {}, "编辑前"),
      makeImage("before", "frame reference"),
    );
  const form = element("form", { class: "panel lane" });
  function paint() {
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const scale = canvas.width / (canvas.clientWidth || canvas.width);
    ctx.lineWidth = 2 * scale;
    const items = objects.map((o) => o.bbox_xyxy);
    if (preview) items.push(preview);
    items.forEach(([l, t, r, b], i) => {
      ctx.strokeStyle = i === objects.length ? "#76dbef" : "#adff54";
      ctx.strokeRect(l, t, r - l, b - t);
    });
  }
  function redraw() {
    boxList.replaceChildren(
      ...objects.map((o, i) =>
        div(
          "box-line",
          element("span", { class: "category", "data-i18n-skip": "" }, o.category),
          element("small", {}, o.bbox_xyxy.join(", ")),
          btn(
            "移除",
            () => {
              objects.splice(i, 1);
              redraw();
            },
            "secondary compact",
          ),
        ),
      ),
    );
    paint();
  }
  function point(event) {
    const rect = canvas.getBoundingClientRect();
    return [
      Math.round(
        Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)) *
          canvas.width,
      ),
      Math.round(
        Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height)) *
          canvas.height,
      ),
    ];
  }
  let start = null;
  const bounds = (a, b) => [
    Math.min(a[0], b[0]),
    Math.min(a[1], b[1]),
    Math.max(a[0], b[0]),
    Math.max(a[1], b[1]),
  ];
  canvas.onpointerdown = (e) => {
    if (!e.isPrimary || e.button !== 0) return;
    if (!category.value.trim()) {
      notice("请先填写框选类别。");
      category.focus();
      return;
    }
    notice();
    start = point(e);
    canvas.setPointerCapture(e.pointerId);
  };
  canvas.onpointermove = (e) => {
    if (e.isPrimary && start) {
      preview = bounds(start, point(e));
      paint();
    }
  };
  canvas.onpointercancel = () => {
    start = null;
    preview = null;
    paint();
  };
  canvas.onpointerup = (e) => {
    if (!e.isPrimary || !start) return;
    const b = bounds(start, point(e));
    start = null;
    preview = null;
    if (b[0] < b[2] && b[1] < b[3] && category.value.trim())
      objects.push({ category: category.value.trim(), bbox_xyxy: b });
    redraw();
  };
  after.onload = paint;
  const instruction = div(
    "lane",
    heading("编辑指令"),
    element("p", { "data-i18n-skip": "" }, task.instruction),
  );
  const fields = div(
    "pair",
    verdictSelect("意图达成", "intent"),
    verdictSelect("背景保持", "background"),
  );
  form.append(
    heading(managing ? "最终判断" : "独立判断"),
    fields,
    element("label", {}, "框选类别", category, categories),
    text(
      "先填写类别，再在成图拖动框选应标目标。同类目标请使用相同类别名。没有可见目标时保留空列表。",
    ),
    boxList,
    element(
      "label",
      {},
      "观察备注",
      element("textarea", { class: "input", name: "note", maxlength: "1000" }),
    ),
  );
  if (managing) {
    const reviewRows = ["A", "B"].map((role) => {
      const v = task.reviews[role];
      return div(
        "lane",
        heading("评审 " + role),
        text(
          "意图 " +
            verdictName[v.intent] +
            " · 背景 " +
            verdictName[v.background] +
            " · " +
            v.objects.length +
            " 个框",
        ),
        element("p", { class: "meta", "data-i18n-skip": "" }, v.note),
        btn(
          "载入 " + role + " 做裁决",
          () => {
            objects = v.objects.map((o) => ({ ...o }));
            form.elements.intent.value = v.intent;
            form.elements.background.value = v.background;
            form.elements.note.value = v.note;
            redraw();
          },
          "secondary compact",
        ),
      );
    });
    form.prepend(...reviewRows);
    form.append(
      element(
        "label",
        {},
        "裁决依据",
        element("textarea", {
          class: "input",
          name: "rationale",
          required: "",
          maxlength: "1000",
        }),
      ),
    );
  }
  form.append(submitButton(managing ? "确认并锁定裁决" : "提交本例并继续"));
  onSubmit(form, async () => {
    const data = Object.fromEntries(new FormData(form));
    data.objects = objects;
    await api(apiPath("/" + task.id), data);
    await load();
  });
  screen(
    div(
      "split",
      div("panel lane", instruction, refSummary, heading("编辑后"), imageArea),
      form,
    ),
  );
}
async function load() {
  try {
    notice();
    if (!token) return await setup();
    if (!/^[a-f0-9]{32}$/.test(token)) throw Error("席位链接格式无效。");
    current = await api(apiPath());
    current.role === "manager" ? manager() : reviewer();
  } catch (error) {
    notice(error.message);
  }
}
window.addEventListener("hashchange", () => location.reload());
load();
