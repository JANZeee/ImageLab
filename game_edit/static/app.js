// Generated with scripts/build_ui.py from frontend/.
/* RAZERImageLab interface locale. Catalogs are bundled locally for offline use. */
(() => {
  "use strict";
  const storageKey = "razerimagelab.ui.language";
  const supported = ["zh-CN", "en"];
  const selector = "#ui-language, [data-ui-language]";
  const skip = "script, style, noscript, pre, code, kbd, [contenteditable=true], [data-i18n-skip]";
  const attributes = ["title", "placeholder", "alt", "aria-label", "aria-description", "aria-valuetext"];
  const strings = new Map();
  const patterns = [];
  const textRecords = new WeakMap();
  const attrRecords = new WeakMap();
  const defaults = new WeakMap();
  const englishCache = new Map();
  let saved;
  try { saved = localStorage.getItem(storageKey) || localStorage.getItem("framelab.ui.language"); } catch { /* Private browsing. */ }
  const requested = new URLSearchParams(location.search).get("lang");
  let locale = [requested, saved].find(value => supported.includes(value)) || "zh-CN";

  function t(input) {
    if (locale !== "en" || typeof input !== "string") return input;
    const key = input.trim();
    if (!key) return input;
    let value = strings.get(key);
    if (value === undefined && /[\u3400-\u9fff]/u.test(key)) {
      value = englishCache.get(key);
      if (value === undefined) {
        for (const [pattern, replacement] of patterns) {
          if (pattern.test(key)) {
            value = key.replace(pattern, replacement);
            if (englishCache.size >= 1000) englishCache.clear();
            englishCache.set(key, value);
            break;
          }
        }
      }
    }
    if (value === undefined) return input;
    const start = input.indexOf(key);
    return input.slice(0, start) + value + input.slice(start + key.length);
  }

  // Preserve the authored value across switches, and notice when a view replaces
  // its own status, an accessibility label, or a validation message.
  function translated(records, key, current) {
    const old = records.get(key);
    const source = old && old.shown === current ? old.source : current;
    const shown = t(source);
    if (shown !== source) records.set(key, {source, shown});
    else records.delete(key);
    return shown;
  }

  function visit(node) {
    const el = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
    if (!el || el.closest(skip)) return;
    if (node.nodeType === Node.TEXT_NODE && (el.closest("textarea") || el.closest(selector))) return;
    if (node.nodeType === Node.TEXT_NODE) {
      const value = translated(textRecords, node, node.data);
      if (node.data !== value) {
        // An option without an explicit value uses its visible text in FormData.
        if (el.tagName === "OPTION" && !el.hasAttribute("value")) el.value = el.textContent;
        node.data = value;
      }
    } else if (node.nodeType === Node.ELEMENT_NODE) {
      for (const attr of attributes) {
        const original = el.getAttribute(attr);
        if (original === null) continue;
        let records = attrRecords.get(el);
        if (!records) attrRecords.set(el, records = new Map());
        const value = translated(records, attr, original);
        if (value !== original) el.setAttribute(attr, value);
      }
    }
  }

  function localize(root) {
    visit(root);
    if (root.nodeType !== Node.ELEMENT_NODE || root.closest(skip)) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode: node => node.nodeType === Node.ELEMENT_NODE && node.matches(skip)
        ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT
    });
    while (walker.nextNode()) visit(walker.currentNode);
  }

  // Only application-provided examples are switched. An edited value is a draft.
  function setExample(field, source) {
    const prior = defaults.get(field);
    if (field.value && (!prior || field.value !== prior.shown)) return;
    const shown = t(source);
    defaults.set(field, {source, shown});
    field.value = shown;
  }

  function selectLanguage(value, persist = true) {
    if (!supported.includes(value)) return;
    locale = value;
    if (persist) {
      try { localStorage.setItem(storageKey, value); } catch { /* Still works in this tab. */ }
      const url = new URL(location.href);
      if (url.searchParams.has("lang")) {
        url.searchParams.set("lang", value);
        history.replaceState(history.state, "", url);
      }
    }
    document.documentElement.lang = value;
    document.querySelectorAll(selector).forEach(el => { el.value = value; });
    document.querySelectorAll("input, textarea").forEach(el => {
      const example = defaults.get(el);
      if (example) setExample(el, example.source);
    });
    localize(document.documentElement);
    document.dispatchEvent(new CustomEvent("framelab:language", {detail: value}));
  }

  window.FrameI18n = {
    get locale() { return locale; },
    add(entries, replacements = []) {
      for (const [key, value] of Object.entries(entries)) strings.set(key, value);
      patterns.push(...replacements);
      englishCache.clear();
    },
    t, setLocale: selectLanguage, setExample,
    fillSavedValue(field, value) {
      defaults.delete(field);
      field.value = value;
    },
    sourceText(el) {
      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      const parts = [];
      while (walker.nextNode()) parts.push(textRecords.get(walker.currentNode)?.source ?? walker.currentNode.data);
      return parts.join("");
    }
  };
  document.addEventListener("click", event => {
    if (!event.target.closest?.(".skip-link")) return;
    const main = document.querySelector("main");
    if (!main) return;
    event.preventDefault();
    main.focus();
    main.scrollIntoView({block: "start"});
  });
  document.addEventListener("change", event => {
    if (event.target.matches(selector)) selectLanguage(event.target.value);
  });
  document.addEventListener("input", event => { defaults.delete(event.target); });
  window.addEventListener("storage", event => {
    if (event.key === storageKey && supported.includes(event.newValue)) selectLanguage(event.newValue, false);
  });
  const observer = new MutationObserver(mutations => {
    for (const change of mutations) {
      if (change.type === "childList") {
        change.addedNodes.forEach(node => {
          if (!node.isConnected) return;
          if (node.nodeType === Node.ELEMENT_NODE) {
            if (node.matches(selector)) node.value = locale;
            node.querySelectorAll(selector).forEach(el => { el.value = locale; });
          }
          localize(node);
        });
      } else if (change.target.isConnected) visit(change.target);
    }
  });
  function start() {
    selectLanguage(locale, supported.includes(requested));
    observer.observe(document.documentElement, {subtree: true, childList: true, characterData: true,
      attributes: true, attributeFilter: attributes});
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start, {once: true});
  else queueMicrotask(start);
})();
;
"use strict";

(() => {
  const labels = {
    "连接与模型": "Connections and models",
    "今天": "Today",
    "近 7 天": "Last 7 days",
    "近 30 天": "Last 30 days",
    "刷新": "Refresh",
    "预估费用 · USD": "Estimated cost \u00b7 USD",
    "已计价": "Priced",
    "已报告 Token": "Reported tokens",
    "输入": "Input",
    "输出": "Output",
    "模型响应": "Responses",
    "未返回用量": "Missing usage",
    "按模型统计": "By model",
    "响应": "Calls",
    "总 Token": "Tokens",
    "预估费用": "Est. cost",
    "最近 30 条响应": "Last 30 responses",
    "含缓存": "Cached",
    "含媒体": "Media",
    "含思考": "Thinking",
    "历史记录": "Historical",
    "正在读取用量…": "Loading usage\u2026",
    "官方单价 · USD / 百万 Token": "List prices \u00b7 USD per million tokens",
    "图片输入": "Image in",
    "缓存读取": "Cache read",
    "文字输出": "Text out",
    "媒体输出": "Media out",
    "模型": "Model",
    "视频": "Video",
    "图像": "Image",
    "视觉理解": "Vision",
    "部分响应缺少用量、计价明细或匹配的单价，未计入费用。": "Some responses have no usage, billing breakdown or matching rate. Their costs are excluded.",
    "暂无用量记录。完成一次模型调用后，在这里查看统计。": "No responses recorded for this period. Usage appears after a model call.",
    "表中为标准短上下文单价。DeepSeek 按当前时段显示，未校正中国节假日。自定义接口仅统计用量。": "Standard short-context rates. DeepSeek reflects the current time band without Chinese holiday adjustments. Custom endpoints show usage only.",
    "仅统计本机记录的响应，含连接测试。缓存属于输入，思考和媒体属于输出。价格为美元估算，未扣除免费额度、折扣或税费，以服务商账单为准。": "Local responses only, including connection tests. Input includes cache reads. Output includes thinking and media. Estimates exclude credits, discounts and taxes. Refer to your provider for actual charges.",
    "无法读取本机用量记录。": "Cannot read the local usage log.",
    "训练集导出": "Export training data", "按训练用途预检与导出": "Check and export training data",
    "训练用途": "Training purpose", "样本范围": "Sample selection", "当前成图": "Current image",
    "当前任务的全部版本": "All versions in this task", "当前数据包": "Current dataset",
    "HUD / UI 读数": "HUD / UI readings", "相对深度": "Relative depth", "分割": "Segmentation",
    "图像编辑对": "Image editing pairs", "目标检测": "Object detection",
    "导出通过核对的文字、数值、控件归属和像素坐标。": "Export checked text, values, associated controls and pixel coordinates.",
    "导出已核对的对象框或已确认的无目标样本。": "Export checked boxes and confirmed empty samples.",
    "检查分割图与成图是否对应，以及可用的分割复核证据。": "Check alignment and review evidence for segmentation masks.",
    "检查页面是否适合估计深度，以及深度图与成图是否对应。": "Check whether depth applies to this page and matches the RGB image.",
    "导出编辑前后图、编辑指令及各自的标注状态。": "Export before and after images, the edit instruction and each frame’s label status.",
    "运行预检": "Run preflight", "下载训练包": "Download training set", "可收录": "Eligible",
    "未收录": "Excluded", "数据划分": "Split", "打开对应成图 ↗": "Open image ↗",
    "对应成图上的字段位置": "Field locations on the image", "显示更多样本": "Show more samples",
    "此范围内没有样本。": "There are no samples in this selection.",
    "正在核对样本与标注…": "Checking samples and annotations…",
    "正在打包并读回校验…": "Building and reading back the training set…",
    "读回校验通过，训练包已开始下载。": "Readback passed. Your download has started.",
    "没有符合此用途的样本，展开样本可查看原因。": "No eligible samples for this purpose. Expand a sample to see why.",
    "预检结果无效，请重试。": "Invalid preflight result. Try again.",
    "已核对目标框": "Verified boxes", "待核对感知图": "Perception map for review",
    "画面复核": "Visual review", "复核未完成": "Review incomplete", "尚未复核": "Not yet reviewed",
    "此感知图已人工核对通过。": "This map has been approved by a reviewer.",
    "此感知图已标记为不通过。": "This map has been rejected by a reviewer.", "分割类别": "Segmentation classes",
    "当前图像还没有 HUD 读数。": "This frame has no HUD readings.",
    "没有同时核对文字、位置与归属的字段。可在人工审核中核对并保存。": "No fields have a checked value, position and owner. Verify fields in Human review.",
    "当前图像没有已核对的对象框或确认的空标注。": "No verified boxes or confirmed empty annotations for this frame.",
    "需要含输入图、编辑结果和指令的配对版本。": "An editing pair needs an input, a result and an instruction.",
    "当前页面不适用此类场景标注。": "This scene annotation does not apply to the page.",
    "图像、审核或标注已变化，请重新预检。": "The image, review or annotations changed. Run preflight again.",
    "尚无当前图像的感知数据包。": "This frame has no current perception bundle.",
    "核对通过": "Approve this map", "记录不通过": "Reject this map",
    "对照成图，检查远近顺序和有效区域。": "Compare depth ordering and valid regions with the image.",
    "对照成图，检查类别、边界及遮挡区域。": "Compare classes, boundaries and occlusion with the image.",
    "导出失败，请重新预检。": "Export failed. Run preflight again.",
    "导入成图": "Imported frame",
    "导出 HUD 读数记录": "Export HUD readings",
    "候选读数可供复核，像素复读标签可在导出范围中选择。": "Candidate readings are available for review. Choose pixel-checked HUD in the export scope for corroborated text.",
  "实机感独立复核":"Independent gameplay check","实机感复核未达成一致":"Gameplay checks did not agree",
  "导入数据包":"Import dataset","下载原始数据包":"Download original dataset","当前成图 · 像素复读 HUD":"Current image · Pixel-checked HUD",
  "选择工作台导出的 ZIP":"Select a workbench ZIP","导入并打开":"Import and open",
  "正在校验数据包…":"Validating dataset…","检查并复读":"Check and reread",
  "仅导出与当前成图局部盲读一致的文字及坐标。":"Export text and boxes that agree with a blind reading of the current image crop.",
  "已匹配":"Matched","待复核":"Needs review","下载已匹配标签":"Download matched labels",
  "数据包最大为 256 MiB。":"Dataset limit is 256 MiB.","读数":"Reading","无可核对字段":"No fields to cross-check",
    "工作区存储空间不足。请释放空间后重新打开任务，查看已保存的版本。": "The workspace is out of disk space. Free up some space, then reopen your task to see its saved versions.",
    "任务名称": "Task name",
    "拖入图像，或点击选择": "Drop an image here or click to browse",
    "PNG、JPEG 或 WebP，最大 8 MiB": "PNG, JPEG or WebP, up to 8 MiB",
    "点击更换图像": "Click to choose another image",
    "打开图像": "Open image",
    "无法读取这张图像，请重新选择。": "This image could not be opened. Choose another file.",
    "每个任务请选择一张起始图像。": "Choose one starting image per task.",
    "任务图像已保存": "Task image saved",
    "编辑版本已保存": "Edited version saved",
    "新建任务": "New task",
    "新任务": "New task",
    "最近任务": "Recent tasks",
    "任务导航": "Task navigation",
    "任务列表": "Task list",
    "暂无任务": "No tasks yet",
    "未命名任务": "Untitled task",
    "草稿": "Draft",
    "开始新任务": "Start a new task",
    "上传或生成图像，也可以从文字或参考图生成短视频。": "Upload an image, generate a new one, or create a short video.",
    "生成视频": "Generate video",
    "输入描述，可添加参考图": "Add a prompt and optional image",
    "生成中": "Generating",
    "默认仅生成视频。完成后可选择需要的逐帧分析项目。": "Only the video is generated. Choose optional frame analysis after you view the clip.",
    "标注中": "Labeling",
    "等待标注": "Queued for annotation",
    "正在逐帧标注": "Analyzing frames",
    "正在合成预览并打包": "Rendering the preview and packaging results",
    "标注进度": "Annotation progress",
    "正在本地处理，请保持工作台服务开启。": "Processing locally. Keep the workbench service running.",
    "视频预览": "Video preview",
    "原视频": "Original",
    "四宫格": "Four panels",
    "分析预览": "Analysis preview",
    "下载预览": "Download preview",
    "导出标注包": "Export dataset",
    "总帧数": "Frames",
    "人物框": "Person boxes",
    "人物轨迹": "Tracks",
    "OCR 文本框": "OCR boxes",
    "含稳定读数的帧": "Frames with consistent text",
    "压缩包包含原视频、分析预览、逐帧原图及所选数据。": "The ZIP includes the original video, preview, RGB frames and selected data.",
    "部分帧的 OCR 不可用。请在本地模型中安装并验证 PP-OCR。Windows 用户也可检查 OCR 语言包。": "OCR was unavailable on some frames. Install and verify PP-OCR in Local models. On Windows, also check your OCR language pack.",
    "切回原视频即可提取单帧。": "Switch to the original video to extract a frame.",
    "标注中断或失败，原视频已保留。请检查本地模型和磁盘空间。": "Annotation stopped. The original is safe. Check model availability and free disk space.",
    "逐帧分析（可选）": "Frame analysis (optional)",
    "调整分析项目": "Change analysis options",
    "全选项目": "Select all",
    "清空选择": "Clear all",
    "人物框与轨迹": "People & tracks",
    "OCR 文字框": "OCR text boxes",
    "相对深度图": "Relative depth",
    "语义与实例分割": "Semantic & instance masks",
    "本地逐帧计算较耗时，首次使用可能下载模型。仅处理勾选项。": "Local frame analysis can take time and may download models on first use. Only selected options run.",
    "开始分析": "Start analysis",
    "继续分析": "Resume analysis",
    "已是当前结果": "Current results",
    "打开已保存结果": "Load saved results",
    "已保存的组合": "Saved selections",
    "请至少选择一种有效的视频分析内容。": "Select at least one available video analysis option.",
    "无效的视频摘要。": "The video checksum is invalid.",
    "请提供视频任务和文件摘要。": "Supply the video task ID and checksum.",
    "视频尚未就绪或内容已变更。": "The video is still processing or has changed. Refresh and try again.",
    "视频正在分析，请等待当前任务完成。": "The video is already being analyzed. Wait for the current job to finish.",
    "请先在设置中连接 Google Gemini。": "Connect Google Gemini in settings first.",
    "添加参考图（可选）": "Add a reference image (optional)",
    "移除参考图": "Remove reference image",
    "视频描述": "Video prompt",
    "描述场景、人物动作和镜头变化…": "Describe the scene, movement and camera direction…",
    "视频时长": "Duration",
    "生成将调用 Gemini API，按服务商费率计费。": "Generation uses the Gemini API. Provider charges apply.",
    "视频未生成": "Video generation failed",
    "正在生成视频": "Generating video",
    "可以切换任务，生成完成后从左侧任务列表查看。": "You can switch tasks and return to the video from the sidebar.",
    "提取当前帧": "Extract frame",
    "请重启本地工作台，启用按需视频分析。": "Restart the local workbench to enable optional video analysis.",
    "正在保存当前帧并启动自动标注…": "Saving the frame and starting automatic annotation…",
    "下载 MP4": "Download MP4",
    "新建视频任务": "New video task",
    "提取单帧将新建图片任务并自动标注，可能产生 API 费用。": "Extracting a frame creates a new image task with automatic labels and may incur API charges.",
    "播放失败，请下载视频后查看。": "Playback failed. Download the video to view it.",
    "模型未返回有效的 MP4 视频。": "The model did not return a valid MP4 video.",
    "视频生成失败，请检查网络和本地存储空间。": "Video generation failed. Check network access and storage.",
    "视频任务中断，请检查 Google 任务记录。": "The video job was interrupted. Check your Google request history.",
    "视频生成超时，请检查 Google 任务记录。": "Video generation timed out. Check your Google request history.",
    "已有两个视频正在生成，请稍后再试。": "Two videos are being generated. Try again later.",
    "开始图像任务": "Start an image task",
    "在同一任务中编辑画面、比较版本并导出标注。": "Edit your scene, compare versions, and export annotations in one task.",
    "上传图像": "Upload image",
    "生成图像": "Generate image",
    "从文字描述或参考图开始": "Start with a prompt or reference",
    "选择开始方式": "Choose how to start",
    "版本记录": "Version history",
    "源图": "Source",
    "来自": "From",
    "当前版本": "Current version",
    "当前工作区找不到此任务。": "This task was not found in this workspace.",
    "当前任务中找不到此版本。": "This version was not found in the current task.",
    "此布局不属于当前任务。": "This layout does not belong to the current task.",
    "以此图为参考新建任务": "Start a task with this image as reference",
    "下一步想怎样修改这张图像？": "What would you like to change in this image?",
    "执行编辑": "Run edit",
    "正在编辑并审查画面…": "Editing and reviewing the image…",
    "Gemini 尚未配置，可在编辑工具中使用本地 HUD 和素材。": "Gemini is not configured. Local HUD and asset tools are available in Editing tools.",
    "编辑已保存为新版本。": "Edit saved as a new version.",
    "RAZERImageLab · 游戏图像工作台": "RAZERImageLab · Image studio",
    "ImageLab 工作台": "ImageLab studio",
    "打开主内容": "Skip to main content",
    "图像工作台": "Image studio",
    "素材库": "Asset library",
    "研究工具": "Research tools",
    "本地工作区": "Local workspace",
    "场景素材": "Scene assets",
    "打开截图": "Open screenshot",
    "打开一张截图即可开始编辑。": "Open a screenshot to start editing.",
    "下载当前图像": "Download current image",
    "编辑工具": "Editing tools",
    "调整 HUD、插入素材或使用模型": "Adjust HUDs, insert assets or use a model",
    "点选人物、画框或使用蒙版": "Pick a person, draw a box or use a mask",
    "绘制人物框，放置透明素材": "Draw character boxes and place sprites",
    "图像详情": "Image details",
    "对象标注": "Annotations",
    "待复核候选框": "Unreviewed box",
    "复核标注": "Review labels",
    "下载候选 JSON": "Download candidate JSON",
    "对象框坐标": "Object box coordinates",
    "本次审查未提供目标框，可在成图中标注。": "The review supplied no boxes. Annotate the result to add them.",
    "原图": "Original",
    "清除筛选": "Clear filters",
    "无法读取画面。": "The image could not be loaded.",
    "在固定图像对上比较定位策略。": "Compare localization strategies on fixed image pairs.",
    "服务返回了无效的数据，请刷新后重试。": "The service returned invalid data. Refresh and try again.",
    "当前服务版本不支持单张截图。请更新并重启服务。": "Update and restart the local service to open a single screenshot.",
    "选择截图": "Screenshot file",
    "支持 PNG、JPEG 和 WebP，最大 8 MiB。": "PNG, JPEG or WebP, up to 8 MiB.",
    "素材名称": "Asset name",
    "项目名称（可选）": "Project name (optional)",
    "留空使用创建时间": "Leave blank to use the creation time",
    "生成提示词": "Generation prompt",
    "添加到工作台": "Open in studio",
    "截图已添加到素材库": "Screenshot added to the asset library",
    "放弃尚未保存的更改？": "Discard your unsaved changes?",
    "当前截图": "Current screenshot",
    "编辑方式": "Editing method",
    "此模型尚未配置": "This model needs an API key",
    "主导航": "Main navigation",
    "界面语言": "Interface language",
    "语言": "Language",
    "图像预览": "Image preview",
    "本地运行": "Running locally",
    "离线工作区": "Offline workspace",
    "数据包": "Data pack",
    "当前数据包": "Current data pack",
    "基础配对集": "Base image pairs",
    "Stunt Rally 赛道": "Stunt Rally tracks",
    "正在读取本地数据…": "Loading local data…",
    "正在读取图像与实验记录…": "Loading images and experiment history…",
    "请启用 JavaScript 以查看本地实验工作台。": "Enable JavaScript to open the workspace.",
    "当前数据包中找不到指定样本。": "This sample could not be found in the current pack.",
    "工作台": "Workspace",
    "场景工作台": "Scene workspace",
    "数据集": "Dataset",
    "配对数据集": "Paired dataset",
    "实验记录": "Experiments",
    "盲评": "Blind review",
    "全图差异外接框": "Difference envelope",
    "连通区域定位": "Connected components",
    "双阈值连通区域": "Hysteresis components",
    "完整实例区域": "Full object regions",
    "全部": "All",
    "开发集": "Development set",
    "测试集": "Test set",
    "未分组": "Unassigned",
    "游戏场景": "Game scenes",
    "公开配对": "Public pairs",
    "本地样本": "Local samples",
    "本地": "Local",
    "人物布局": "Character layout",
    "冻结对照": "Frozen comparison",
    "导入图像对": "Import pair",
    "运行实验": "Run experiment",
    "暂无图像对。": "No image pairs yet.",
    "导入第一组样本": "Import your first pair",
    "画面对比": "Image comparison",
    "查看模式": "View mode",
    "滑动对比": "Compare slider",
    "关闭滑动对比": "Close comparison",
    "拖动绿线查看两张图": "Drag the green divider to compare the images",
    "参考图": "Reference",
    "对比": "Compare",
    "成图": "Result",
    "差异": "Difference",
    "目标框": "Boxes",
    "显示参考框、人物检测框或当前实验预测": "Show reference boxes, person detections, or predictions from this run",
    "编辑": "Edit",
    "编辑图像": "Edit image",
    "数据切分": "Split",
    "分析工具": "Analysis tools",
    "校验记录": "Verification",
    "公开游戏场景": "Public game scenes",
    "编辑当前样本": "Edit this sample",
    "全屏查看": "Enter fullscreen",
    "退出全屏": "Exit fullscreen",
    "样本浏览": "Sample browser",
    "查看全部": "View all",
    "向前浏览样本": "Previous samples",
    "向后浏览样本": "Next samples",
    "人物检测": "Person detection",
    "正在检测…": "Detecting…",
    "查看检测结果": "Show detections",
    "检测人物": "Detect people",
    "成图像素坐标 [左, 上, 右, 下)": "Result pixel coordinates [left, top, right, bottom)",
    "模型未检出人物。": "No people detected.",
    "加入标注草稿并复核": "Add to draft annotations for review",
    "导出 JSON": "Export JSON",
    "下载标框图": "Download annotated image",
    "检测结果与当前成图不匹配，请重新载入样本。": "The detections do not match the current image. Reload the sample.",
    "生成前布局 · 像素校验": "Planned layout · Pixel verified",
    "成图像素校验": "Verified from result pixels",
    "人工参考框": "Human reference boxes",
    "素材透明度参考框": "Asset alpha reference boxes",
    "VLM 候选框": "VLM proposals",
    "含待复核对象": "Contains unverified objects",
    "程序参考框": "Procedural reference boxes",
    "参考框": "Reference boxes",
    "已核对 · 无编辑目标": "Verified · No edit targets",
    "未标注": "Unannotated",
    "样本档案": "Sample details",
    "数据来源": "Source",
    "场景分组": "Scene group",
    "图像尺寸": "Image size",
    "标注来源": "Annotation source",
    "当前对象标注": "Object annotations",
    "为成图添加人工参考框": "Add human reference boxes to the result",
    "标注": "Annotate",
    "可为最终成图添加人工参考框。": "Add reference boxes to the edited image.",
    "对象": "Object",
    "前景素材 PNG": "Foreground PNG",
    "透明度蒙版 PNG": "Alpha mask PNG",
    "模型审查": "Model review",
    "通过": "Pass",
    "未通过": "Fail",
    "待复核": "Needs review",
    "未启用": "Disabled",
    "服务异常": "Service error",
    "来源与授权": "Source and license",
    "查看来源": "View source",
    "本地提供": "Provided locally",
    "本地导入": "Local import",
    "用户提供": "User provided",
    "用户管理": "User-managed license",
    "用户提供 用户管理": "User provided · User-managed license",
    "本地 HUD 编辑器": "Local HUD editor",
    "本地意图编辑器": "Local instruction editor",
    "本地透明素材合成": "Local alpha compositing",
    "用户人物素材": "User-provided character asset",
    "编辑前图像": "Image before editing",
    "编辑后图像": "Image after editing",
    "目标位置": "Object locations",
    "左右图像比较分界位置": "Comparison slider position",
    "编辑前": "Before",
    "编辑后": "After",
    "像素差异": "Pixel difference",
    "逐像素绝对差": "Absolute difference per pixel",
    "图像尺寸不同，无法直接计算像素差": "Pixel difference requires images of the same size",
    "运行参考": "Run reference",
    "参考": "Reference",
    "搜索样本名称、指令或来源": "Search names, instructions, or sources",
    "搜索样本": "Search samples",
    "没有符合条件的样本。": "No matching samples.",
    "暂无实验记录。选择定位策略与评测切分即可运行本地基准。": "No experiments yet. Select a localization strategy and dataset split to run a local benchmark.",
    "运行首个实验": "Run first experiment",
    "运行历史": "Run history",
    "正在加载实验详情…": "Loading experiment details…",
    "定位精确率": "Localization precision",
    "定位召回率": "Localization recall",
    "匹配框平均 IoU": "Mean matched IoU",
    "按所有已评分目标汇总": "Across all scored objects",
    "尺寸不同 · 已跳过": "Skipped · Size mismatch",
    "无参考框": "No reference boxes",
    "已评分": "Scored",
    "组": "pairs",
    "保护区保留率": "Protected area preserved",
    "耗时": "Elapsed",
    "运行与数据版本": "Run and dataset details",
    "运行 ID": "Run ID",
    "数据摘要": "Dataset hash",
    "策略参数": "Strategy parameters",
    "逐样本结果": "Per-sample results",
    "选择样本查看框的位置": "Select a sample to inspect its boxes",
    "图像对": "Image pair",
    "来源": "Source",
    "预测框": "Predicted boxes",
    "命中 / 多检 / 漏检": "TP / FP / FN",
    "以 IoU 0.5 匹配": "Matched at IoU 0.5",
    "重试": "Retry",

    // Blind review
    "RAZERImageLab · 独立盲评": "RAZERImageLab · Blind review",
    "独立盲评": "Blind review",
    "正在载入本地工作区…": "Loading local workspace…",
    "请求失败。": "The request failed.",
    "复制链接": "Copy link",
    "已复制": "Copied",
    "创建盲评批次": "Create a review batch",
    "选定成图后分别分配给两位评审。提交会绑定到本次冻结的图像。": "Choose images for two independent reviewers. Each submission is tied to a frozen copy of the images.",
    "返回工作台": "Back to workspace",
    "分配评审": "Assign reviewers",
    "评审 A 代号": "Reviewer A alias",
    "评审 B 代号": "Reviewer B alias",
    "创建批次并获取链接": "Create batch and get links",
    "候选图像": "Candidate images",
    "选择开发集": "Select development set",
    "选择测试集": "Select test set",
    "不通过": "Fail",
    "看不清 / 无法确定": "Unclear / uncertain",
    "请选择": "Select a verdict",
    "盲评协调台": "Review coordinator",
    "刷新进度": "Refresh progress",
    "已裁决": "Adjudicated",
    "待裁决": "Awaiting adjudication",
    "意图一致": "Edit intent agrees",
    "意图有分歧": "Edit intent differs",
    "背景一致": "Background agrees",
    "背景有分歧": "Background differs",
    "双方均无框": "Neither reviewer drew boxes",
    "打开裁决": "Adjudicate",
    "导出已裁决参考": "Export adjudicated references",
    "批次进度": "Batch progress",
    "裁决独立保存。导出的参考文件含候选图摘要，按需用于后续评测。": "Decisions are saved separately. The reference export includes image hashes for use in future evaluations.",
    "本机席位链接": "Local review links",
    "分别将 A、B 链接交给不同评审。请保存协调链接，以便稍后查看结果。": "Give the A and B links to different reviewers. Save the coordinator link to check results later.",
    "协调链接": "Coordinator link",
    "本轮已提交": "Review complete",
    "提交已保存": "Submissions saved",
    "可以关闭本页，由协调者在两位评审完成后检查分歧。": "You can close this page. The coordinator will check disagreements once both reviewers finish.",
    "裁决独立标注": "Adjudicate annotations",
    "返回进度": "Back to progress",
    "在编辑后图像上拖动绘制边界框": "Drag on the edited image to draw bounding boxes",
    "例如 vehicle": "e.g. vehicle",
    "移除": "Remove",
    "请先填写框选类别。": "Enter a category before drawing a box.",
    "编辑指令": "Edit instruction",
    "意图达成": "Edit intent fulfilled",
    "背景保持": "Background preserved",
    "最终判断": "Final assessment",
    "独立判断": "Independent assessment",
    "框选类别": "Box category",
    "先填写类别，再在成图拖动框选应标目标。同类目标请使用相同类别名。没有可见目标时保留空列表。": "Enter a category, then drag on the edited image to draw a box around each target. Use the same name for targets of the same category. Leave the list empty if no targets are visible.",
    "观察备注": "Review notes",
    "裁决依据": "Decision rationale",
    "确认并锁定裁决": "Confirm and lock decision",
    "提交本例并继续": "Submit and continue",
    "席位链接格式无效。": "This review link is invalid.",

    // Titles and instructions supplied with the built-in packs
    "霞谷赛道 · 橙色跑车": "Sunset Valley · Orange sports car",
    "霞谷赛道 · 远处车辆": "Sunset Valley · Distant car",
    "霞谷赛道 · 65% 能量表": "Sunset Valley · 65% energy",
    "霞谷赛道 · 双目标": "Sunset Valley · Two targets",
    "暮蓝山口 · 橙色跑车": "Twilight Pass · Orange sports car",
    "暮蓝山口 · 远处车辆": "Twilight Pass · Distant car",
    "暮蓝山口 · 30% 能量表": "Twilight Pass · 30% energy",
    "露天机库 · 巡检机器人": "Open Hangar · Inspection robot",
    "露天机库 · 远处巡检机器人": "Open Hangar · Distant robot",
    "露天机库 · 65% 能量表": "Open Hangar · 65% energy",
    "夜幕中继站 · 巡检机器人": "Night Relay · Inspection robot",
    "夜幕中继站 · 远处巡检机器人": "Night Relay · Distant robot",
    "夜幕中继站 · 30% 能量表": "Night Relay · 30% energy",
    "夜幕中继站 · 双目标": "Night Relay · Two targets",
    "沙漠赛道 · 能量表": "Desert Circuit · Energy meter",
    "像素湖畔 · 能量表": "Pixel Lakeside · Energy meter",
    "海面上的海豚": "Dolphin at sea",
    "猫与狗": "Cat and dog",
    "海上的游轮": "Cruise ship at sea",
    "街头巴士": "City bus",
    "座椅上的猫": "Cat on a seat",
    "白色消防栓": "White fire hydrant",
    "笔记本屏幕": "Laptop screen",
    "巴士前方车辆": "Car in front of a bus",
    "在近处赛道上添加一辆橙色跑车，保持天空和路面标线。": "Add an orange sports car in the foreground. Preserve the sky and the track markings.",
    "在远处赛道上添加一辆小型橙色跑车。": "Add a small orange sports car on the track in the distance.",
    "在画面远处左右两侧各添加一辆橙色跑车。": "Add two orange sports cars in the distance, one on each side.",
    "在机库地面中央添加一名琥珀色巡检机器人。": "Add an amber inspection robot at the center of the hangar floor.",
    "在远处地坪右侧添加一名小型巡检机器人。": "Add a small inspection robot on the right side of the floor in the distance.",
    "在画面远处左右两侧各添加一名巡检机器人。": "Add two inspection robots in the distance, one on each side.",
    "在画面左上角添加 80% 能量表，保留原有赛道和赛车。": "Add an 80% energy meter in the upper left. Preserve the track and race cars.",
    "在湖面画面的右上角添加显示 90% 的绿色能量表。": "Add a green energy meter reading 90% in the upper right of the lake scene.",
    "水晶石阶上的探险玩家": "Explorer on crystal steps",
    "无界面洞穴添加探险状态栏": "Expedition HUD for a crystal cave",
    "会战空地上的传令玩家": "Courier on the battlefield",
    "无界面海岛聚落添加资源面板": "Resource panels for an island settlement",
    "客厅地毯上的两名玩家": "Two players on the living room rug",
    "在右侧近景紫色石台上添加一名原创体素探险玩家，身体朝左观察洞穴，双脚站在同一平面。与洞穴低分辨率像素材质、暗部亮度和青蓝晶体反光协调，保留左侧岩浆瀑布和所有背景。": "Add an original voxel explorer on the purple ledge in the right foreground, facing left into the cave with both feet on the same plane. Match the cave’s low-resolution textures, shadows, and blue-green crystal reflections. Preserve the lava fall on the left and the entire background.",
    "在原本没有 HUD 的水晶洞穴右上角添加紧凑的探险状态栏，显示生命 72/100、耐力 60/100。保留视野中央和左侧岩浆瀑布。": "Add a compact expedition HUD in the upper right of the HUD-free crystal cave, showing health at 72/100 and stamina at 60/100. Preserve the central view and the lava fall on the left.",
    "在画面下半部两列队伍之间的空地添加一名由玩家操控的古代传令员，空手持一卷小信函，蓝灰色短袍与土色皮鞋，正往左上方走。按周围单位的大小、俯视角、日光和旧式即时战略游戏纹理渲染。保留原有单位、植被和两角的游戏标识。": "Add a player-controlled ancient courier in the clearing between the two formations in the lower half. Give the courier a small rolled message, a blue-gray tunic, and earth-colored leather shoes, walking toward the upper left. Match the scale of nearby units, the overhead perspective, daylight, and vintage real-time strategy textures. Preserve the existing units, vegetation, and game logos in the corners.",
    "在原本没有 HUD 的群岛聚落画面左上方海面添加两块策略游戏资源面板，显示木材 240、人口 18/30，保留聚落建筑、岸线和场景里的原有单位。": "Add two strategy-game resource panels over the water in the upper left of the HUD-free island settlement. Show 240 wood and population 18/30. Preserve the buildings, shoreline, and existing units.",
    "在蓝金地毯上放两名原创体素玩家。近处的玩家面对后方同伴，远处的同伴朝左前方转身回应。脚底贴地，服装采用低对比的像素纹理，方形四肢与游戏家具同属一个低多边形世界；匹配昏暗暖色顶灯。保留家具、地毯和其余画面。": "Place two original voxel players on the blue-and-gold rug. The nearer player faces the other, who turns toward the front left in response. Keep both players grounded. Use low-contrast pixel textures on their clothing, blocky limbs that match the low-poly furniture, and dim, warm overhead lighting. Preserve the furniture, rug, and rest of the scene.",
    "添加能量条": "Add an energy bar",
    "小型路线标记": "Small route marker",
    "双路线标记": "Two route markers",
    "分段导航环": "Segmented navigation ring",
    "调整能量读数": "Adjust the energy reading",
    "传输压缩对照": "Compression control",
    "在画面中部的导航层添加一个小型橙色菱形路线标记。": "Add a small orange diamond route marker to the navigation overlay in the center.",
    "在画面中部并排添加橙色和蓝色两个路线标记。": "Add two route markers side by side in the center, one orange and one blue.",
    "在画面中部添加一个由四段圆弧和中心指示点组成的导航环。": "Add a navigation ring in the center with four arc segments and a central dot.",
    "降低截图 JPEG 传输质量，保持画面中已有元素，不添加新对象。": "Reduce the screenshot’s JPEG transmission quality. Preserve existing elements and leave the object count unchanged.",

    // Server validation shown in the workspace and reviewer forms
    "请在启动工作台的环境中配置 OPENAI_API_KEY。": "Set OPENAI_API_KEY in the environment that starts RAZERImageLab.",
    "OpenAI 编辑支持成图像素检查，暂不支持此语义审查选项。": "OpenAI edits support result pixel checks. Semantic review is unavailable.",
    "当前没有配置 Gemini API Key，可使用本地 HUD 编辑。": "A Gemini API key is required for this edit. Local HUD editing is available.",
    "审查选项必须为布尔值。": "The review option must be a boolean.",
    "自动识别人物选项必须为布尔值。": "The automatic person detection option must be a boolean.",
    "每次请选择一个数据包。": "Select one data pack at a time.",
    "工作台只接受本地请求。": "The workspace accepts local requests only.",
    "工作台只接受同源本地请求。": "The workspace accepts same-origin local requests only.",
    "找不到资源。": "Resource not found.",
    "需要 application/json 请求。": "Send the request as application/json.",
    "请求过大或缺少内容。": "The request is too large or empty.",
    "需要 JSON 对象。": "A JSON object is required.",
    "有实验正在进行，请稍后重试。": "An experiment is running. Try again in a moment.",
    "找不到操作。": "Action not found.",
    "找不到案例或文件。": "Sample or file not found.",
    "图片与清单摘要不一致，请核对数据。": "The image hash does not match the manifest. Check the data.",
    "请选择 1 至 48 个不同的案例。": "Choose between 1 and 48 distinct samples.",
    "请填写两位评审的代号。": "Enter an alias for each reviewer.",
    "两位评审需要使用不同代号。": "Use a different alias for each reviewer.",
    "找不到评审席位。": "Review seat not found.",
    "找不到当前批次的任务。": "This task could not be found in the current batch.",
    "请分别判断意图达成和背景保持。": "Choose a verdict for both edit intent and background preservation.",
    "每张图最多提交 256 个目标。": "Submit up to 256 objects per image.",
    "目标标注格式有误。": "Invalid object annotation format.",
    "目标框应位于成图内，使用半开整数坐标。": "Use integer box coordinates within the result image, with exclusive right and bottom edges.",
    "备注最多 1000 字。": "Notes must be 1,000 characters or fewer.",
    "需要两份独立提交后才能裁决。": "Both reviewers must submit before adjudication.",
    "该席位已提交，本次提交未覆盖之前的记录。": "This reviewer has already submitted. The saved submission is unchanged.",
    "找不到盲评资源。": "Blind review resource not found.",
    "不支持这个操作。": "This action is unsupported.",
    "无效的数据包 ID。": "Invalid data pack ID.",
    "指定的数据包不存在。": "Data pack not found.",
    "不支持的数据集版本。": "Unsupported dataset version.",
    "找不到案例。": "Sample not found.",
    "数据清单中有无效的图片路径。": "The manifest contains an invalid image path.",
    "需要图片文件。": "Select an image file.",
    "支持 PNG、JPEG 和 WebP 图片。": "Use a PNG, JPEG, or WebP image.",
    "每张图片最多 8 MiB。": "Each image must be 8 MiB or smaller.",
    "图片最多 1600 万像素。": "Each image must be 16 megapixels or smaller.",
    "图片无法解码。": "The image could not be decoded.",
    "配对样本需要相同的显示尺寸。": "The two images must have the same display dimensions.",
    "无法保存未知类型的合成素材。": "This compositing asset type is unsupported.",
    "图片与多个场景或数据集合匹配，无法作为同一场景导入。": "These images match multiple scenes or splits and cannot be imported as one scene.",
    "标注已更新，请重新打开案例，核对后保存。": "The annotations have changed. Reopen the sample and review the changes before saving.",
    "标注必须是数组，每图最多 256 项。": "Annotations must be an array with at most 256 items per image.",
    "对象标注格式无效。": "Invalid object annotation format.",
    "边界框需要四个整数。": "A box requires four integer coordinates.",
    "边界框越界或面积为零。": "The box is outside the image or has zero area.",
    "对象 ID 不属于该案例。": "The object ID does not belong to this sample.",
    "同一对象 ID 只能出现一次。": "Each object ID must be unique.",
    "请保留此标注关联的所属对象，或同时删除这两项。": "Keep the owner of this annotation, or remove both together.",
    "请选择原图、成图或上传的截图。": "Select the original image, the result, or an uploaded screenshot.",
    "血量和坐标须为整数。": "Health and coordinates must be integers.",
    "血条必须位于图像内，血量范围是 0–100。": "The health bar must fit inside the image with health between 0 and 100.",
    "请选择当前成图中已经标注的所属对象。": "Select an annotated object from the current result as the owner.",
    "所属对象的关联记录无效。": "Invalid owner association.",
    "血条完全遮挡了关联对象，请调整位置。": "The health bar covers the entire associated object. Adjust its position.",
    "该成图还没有人物检测记录。": "This result has no person detections yet.",
    "检测器返回了无效的人物框。": "The detector returned an invalid person box.",
    "人物置信度须在 0 到 1 之间。": "Person detection confidence must be between 0 and 1.",
    "成图或标注已更新，请刷新后重试。": "The result or annotations have changed. Refresh and try again.",
    "检测期间成图发生变化，请刷新后重试。": "The result changed during detection. Refresh and try again.",
    "下载的人物检测模型 SHA-256 与发布版本不符。": "The downloaded person detector’s SHA-256 does not match the release.",
    "人物检测需要 1600 万像素以内的单帧截图。": "Use a single-frame screenshot of 16 megapixels or less for person detection.",
    "无法读取截图。请使用有效的 PNG、JPEG 或 WebP。": "The screenshot could not be opened. Use a valid PNG, JPEG, or WebP.",
    "外部预测需要 version=1、method 和 cases。": "External predictions require version=1, method, and cases.",
    "外部预测缺少 case_id。": "External predictions are missing a case_id.",
    "定位策略参数包含未知字段。": "The localization parameters contain an unknown field.",
    "连通区域参数要求通道阈值 1–255、正整数像素面积、奇数窗口 1/3/5/7。": "Connected components require a channel threshold of 1–255, a positive integer area, and a window size of 1, 3, 5, or 7.",
    "low_threshold 需要介于 1 与 channel_threshold 之间。": "low_threshold must be between 1 and channel_threshold.",
    "blur_radius 应为 1 至 5 像素。": "blur_radius must be 1–5 pixels.",
    "数据集资产路径必须位于数据目录内。": "Dataset asset paths must be inside the data directory.",
    "允许编辑区必须为与成图同尺寸的 0/255 二值图。": "The allowed edit mask must be a binary 0/255 image matching the result dimensions.",
    "无效的实验 ID。": "Invalid experiment ID.",
    "未知的定位策略或数据划分。": "Unknown localization strategy or dataset split.",
    "external 策略需要提供预测文件，内置像素策略仅接受图像对。": "The external strategy requires a predictions file. Built-in pixel strategies accept image pairs.",
    "需要版本 1 的图像对索引。": "A version 1 image-pair index is required.",
    "图像对索引包含重复 ID。": "The image-pair index contains duplicate IDs.",
    "同一来源场景必须属于同一个有效划分。": "All samples from the same scene must belong to one valid split.",
    "所选划分没有图像对。": "The selected split contains no image pairs.",
  };

  const patterns = [
    [/^(图像工作台|素材库|实验记录) · RAZERImageLab$/, (_, title) => labels[title] + " · RAZERImageLab"],
    [/^当前数据包中有 (\d+) 个素材$/, (_, count) => count + (count === "1" ? " asset in this collection" : " assets in this collection")],
    [/^(OpenAI(?: \/ Gemini)?|Gemini) 已配置$/, "$1 configured"],
    [/^请求失败（(\d+)）$/, "Request failed ($1)"],
    [/^(\d+) 组图像对\s*\/\s*(\d+) 组有参考标注$/, "$1 image pairs / $2 with reference annotations"],
    [/^(\d+) 组图像对\s*\/\s*按来源浏览和检查编辑样本$/, "$1 image pairs / Browse edit samples by source"],
    [/^(\d+) 次本地运行\s*\/\s*固定图像对上的目标定位评测$/, "$1 local runs / Object localization on fixed image pairs"],
    [/^(游戏场景|公开配对|本地样本) · (.+)$/, (_, group, source) => labels[group] + " · " + (labels[source] || source)],
    [/^归属 (.+)$/, "Owner $1"],
    [/^置信度 (.+)$/, "Confidence $1"],
    [/^(.+) · 待人工复核 · (\d+) 人$/, "$1 · Awaiting human review · People detected: $2"],
    [/^共 (\d+) 个，打开标注可查看全部。$/, "$1 objects. Open annotations to see all."],
    [/^实验 (\S+) · 蓝色预测 (\d+) 个框。\s*(绿色为当次参考框。|这次运行未保存参考框。)$/, (_, id, n, info) => `Run ${id} · Predicted boxes in blue: ${n}. ${info.startsWith("绿色") ? "Reference boxes are green." : "No reference boxes were saved for this run."}`],
    [/^(.+) · (测试集|开发集|全部|未分组) · (\S+)$/, (_, date, split, id) => `${date} · ${labels[split]} · ${id}`],
    [/^(\d+) 命中 \/ (\d+) 个已评分预测$/, "$1 matches / $2 scored predictions"],
    [/^(\d+) 命中 \/ (\d+) 个参考框$/, "$1 matches / $2 reference boxes"],
    [/^仅统计 (\d+) 个命中框$/, "Matched boxes only ($1)"],
    [/^较上次 ([+−-]?[\d.]+) 个百分点$/, "$1 percentage points since last run"],
    [/^（(\d+) 组有保护区）$/, " ($1 pairs with protected areas)"],
    [/^变化值相对同一数据切分的上次运行 · (.+)$/, (_, strategy) => "Change from the previous run on the same split · " + (labels[strategy] || strategy)],
    [/^已选 (\d+) 项$/, "$1 selected"],
    [/^已选 (\d+) 项，最多 48 项$/, "$1 of 48 selected"],
    [/^(\d+) 组图像 · (\d+) 组双人已提交 · (\d+) 组已裁决$/, "$1 image pairs · $2 reviewed by both · $3 adjudicated"],
    [/^已提交 (\d+) \/ (\d+)(?: 组)?$/, "Submitted $1 / $2"],
    [/^(意图一致|意图有分歧) · (背景一致|背景有分歧) · (双方均无框|同类框 F1 [\d.]+)$/, (_, intent, bg, boxes) => [labels[intent], labels[bg], labels[boxes] || boxes.replace("同类框", "Same-category box")].join(" · ")],
    [/^意图 (通过|不通过|看不清 \/ 无法确定) · 背景 (通过|不通过|看不清 \/ 无法确定) · (\d+) 个框$/, (_, intent, bg, boxes) => `Intent: ${labels[intent]} · Background: ${labels[bg]} · Boxes: ${boxes}`],
    [/^评审 ([\s\S]+) · 已完成 (\d+) 组图像$/, "Reviewer $1 · Completed image pairs: $2"],
    [/^评审 ([\s\S]+)$/, "Reviewer $1"],
    [/^载入 ([AB]) 做裁决$/, "Use review $1 for adjudication"],
    [/^在画面左上角添加显示 (\d+)% 的薄荷绿色能量表，保留场景。$/, "Add a mint-green energy meter reading $1% in the upper left. Preserve the rest of the scene."],
    [/^([A-Za-z]+\d+-[A-Za-z0-9]+) · (添加能量条|小型路线标记|双路线标记|分段导航环|调整能量读数|传输压缩对照)$/, (_, track, edit) => track + " · " + labels[edit]],
    [/^在画面左上区域添加一个 (\d+)% 的能量条，保持赛道画面。$/, "Add an energy bar reading $1% in the upper left. Preserve the track scene."],
    [/^将现有能量条从 (\d+)% 调整到 (\d+)%，保留外框与其他画面。$/, "Change the energy bar from $1% to $2%. Preserve its frame and the rest of the image."],
    [/^缺少人物检测运行环境。请运行 (.+)，并使用 people 扩展启动网页。$/, "The person detection runtime is missing. Run $1 and start the workspace with the people extra."],
    [/^人物检测模型缺失或摘要不符。请运行 (.+)$/, "The person detector is missing or its hash does not match. Run $1"],
    [/^本机人物检测失败：(.+)$/, "Local person detection failed: $1"],
    [/^重复或无效的案例 ID：(.+)$/, "Duplicate or invalid sample ID: $1"],
    [/^(评审代号|裁决依据|类别|标题|编辑指令)需要 1–(\d+) 个字符。$/, (_, field, n) => ({ "评审代号": "Reviewer alias", "裁决依据": "Decision rationale", "类别": "Category", "标题": "Title", "编辑指令": "Edit instruction" })[field] + ` must be between 1 and ${n} characters.`],
    [/^(\S+) 的 has_object_reference 应为 JSON 布尔值。$/, "has_object_reference for $1 must be a JSON boolean."],
    [/^(\S+) 缺少实例参考列表。$/, "$1 is missing the list of object references."],
    [/^(\S+) 的目标实例引用无效。$/, "$1 has an invalid object reference."],
    [/^(\S+) 的边界框无效或超出最终图像。$/, "$1 has a box that is invalid or outside the result image."],
    [/^外部预测包含未知或重复的样本 (\S+)。$/, "External predictions contain an unknown or duplicate sample: $1."],
    [/^(\S+) 的外部预测未绑定正确的成图摘要。$/, "The external predictions for $1 are linked to the wrong result hash."],
    [/^(\S+) 的 predictions 必须是框数组。$/, "The predictions for $1 must be an array of boxes."],
    [/^所选划分缺少 (\d+) 条外部预测，包括 (\S+)。没有检测到目标时请显式提交空列表。$/, "This split is missing $1 external predictions, including $2. Submit an empty list for images without detected objects."],
    [/^(\S+) 的 (\S+) 图像摘要与记录不符。$/, "The $2 image hash for $1 does not match the record."],
    [/^(\S+) 的宽高与显示方向下的成图不符。$/, "The dimensions for $1 do not match the oriented result image."],
    [/^(\S+) 的外部预测与实际成图摘要不一致。$/, "The external predictions for $1 do not match the result image hash."],
  ];

  FrameI18n.add(labels, patterns);
})();
;
"use strict";

// English copy for experiment dialogs, image editors and their validation results.
(() => {
  const labels = {
    "数据标注": "Labels", "质量复核": "Review", "有数字需复核": "HUD digits need review",
    "当前图像没有已保存的对象框。": "No object boxes are saved for this image.",
    "保留游戏原生 HUD，读数和坐标单独保存。": "Preserve the native HUD and save readings and coordinates separately.",
    "感知数据": "Perception data", "相对深度": "Relative depth", "语义分割": "Semantic masks",
    "场景监督有效区": "Valid world pixels", "界面布局 JSON": "UI layout JSON",
    "此页面仅输出界面布局和读数。": "This page provides UI layout and readouts.",
    "可见场景范围未确认，仅保留界面证据。": "Visible world bounds are uncertain. UI evidence is available.",
    "实例候选": "Instance candidates", "复查支持": "Supported", "复查后的实例": "Reviewed instances",
    "实例复查未完成，原始预测已保存。": "Instance review is incomplete. Raw predictions are available.",
    "实例分割": "Instance masks", "HUD 覆盖区": "Known HUD coverage", "语义类别": "Classes",
    "可见实例": "Instances", "感知包内 HUD": "HUD in layer ZIP", "下载感知数据包": "Download dataset",
    "深度越亮越近。已定位的 HUD 遮挡区不参与场景标注。": "Brighter depth is nearer. Localized HUD regions are excluded from scene labels.",
    "查看标签 JSON": "View labels JSON", "正在生成深度与分割…": "Estimating depth and segmentation…",
    "生成感知数据": "Generate perception data", "重试感知标注": "Retry annotations",
    "深度估计未完成，可单独重试感知标注。": "Depth estimation did not finish. Retry annotations.",
    "分割估计未完成，可单独重试感知标注。": "Segmentation did not finish. Retry annotations.",
    "HUD 读数未完成，其余感知数据可用。": "HUD reading is incomplete. Other perception outputs are available.",
    "导出范围": "Export scope",
    "范围内已审核通过": "Approved in this selection",
    "当前成图 · 已保存标注": "Current frame · Saved annotations",
    "当前成图 · 仅审核通过": "Current frame · Approved only",
    "当前数据包 · 仅审核通过": "Current dataset · Approved only",
    "ZIP 保存已通过的成图和人工审核后的标签。仅含 HUD 的样本单独保存。": "The ZIP includes approved frames and their reviewed labels. HUD-only samples are stored separately.",
    "当前成图没有有效的审核通过记录。请先保存人工审核。": "This frame has no current approval. Save an approved review first.",
    "当前数据包没有可导出的审核通过成图。": "This dataset has no approved frames to export.",
    "审核记录在导出期间发生变化，请重新导出。": "A review changed during the export. Export again.",
    "成图在导出期间发生变化，请重新审核。": "The frame changed during the export. Review it again.",
    "审核记录与成图尺寸或格式不匹配。": "The image dimensions or format do not match the review.",
    "没有可下载的有效候选框。": "There are no valid candidate boxes to download.",
    "无效的编辑请求 ID。": "Invalid edit request ID.",
    "此编辑正在处理，请稍后查看或重试。": "This edit is still running. Check again shortly.",
    "此编辑请求 ID 已用于其他图像或指令。": "This request ID already belongs to another image or instruction.",
    "已保存的编辑图像与记录不一致。": "The saved edit does not match its record.",
    "标注或审查记录与已保存的成图不一致。": "The annotations or review do not match the saved image.",
    "上次编辑没有可恢复的成图。再次提交会发起新的模型调用。": "No image could be recovered from the previous edit. Submitting again will start a new model call.",
    "编辑中断，未取得可恢复的成图。再次提交会发起新的模型调用。": "The edit was interrupted before an image could be recovered. Submitting again will start a new model call.",
    "已恢复成图，审查未完成，可在工作台重新核验。": "Image recovered. Run the review again in the workbench.",
    "尚无已保存的人物检测结果。": "No person detections have been saved yet.",
    "生成后联网校对": "Compare with gameplay screenshots after generation",
    "联网实机校对": "Gameplay reference review",
    "对照游戏": "Reference game",
    "选择游戏": "Select a game",
    "校对方式": "Review mode",
    "仅校对": "Review only",
    "允许一次修正": "Allow one revision",
    "对照玩家实机截图。允许修正时，可执行一次局部修改或整图重绘。": "Compare against screenshots captured by players. A revision may edit one region or redraw the frame.",
    "正在生成并校对游戏画面…": "Generating and reviewing the frame…",
    "请选择用于对照的游戏。": "Select a game to compare against.",
    "已通过，保留原图": "Passed · original kept",
    "可比证据不足": "Insufficient comparable evidence",
    "仅校对，保留原图": "Reviewed · original kept",
    "证据不足，保留原图": "Insufficient evidence · original kept",
    "已采用修正版": "Revision accepted",
    "保留原图": "Original kept",
    "校对未完成，保留原图": "Review incomplete · original kept",
    "正在校对": "Review in progress",
    "发现偏差": "Differences found",
    "局部修改": "Local edit",
    "整图重绘": "Full redraw",
    "无需修正": "No revision needed",
    "盲评得分": "Blind review scores",
    "修正建议": "Revision instruction",
    "截图证据": "Screenshot evidence",
    "画面所见": "Visible in the frame",
    "差异判断": "Inferred difference",
    "实机截图对照": "Gameplay comparison",
    "可比较维度": "Comparable aspects",
    "镜头视角": "Camera viewpoint",
    "物体尺度": "Object scale",
    "构图": "Composition",
    "光照": "Lighting",
    "材质": "Materials",
    "可读性": "Readability",
    "与原始提示词的偏差": "Differences from the original prompt",
    "盲评中的原图反馈": "Original frame in the blind review",
    "打开参考截图": "Open reference screenshot",
    "已排除": "Excluded",
    "实机参考": "Gameplay references",
    "初次对照": "Initial comparison",
    "修正候选": "Candidate",
    "修正前": "Before revision",
    "修正后": "After revision",
    "修正后复查": "Revision review",
    "打开采用的版本": "Open accepted version",
    "可重新检索的时间": "Search available again at",
    "继承的对象标注": "Object labels carried over",
    "需复核的对象标注": "Object labels to review",
    "需重新读取 HUD": "Read HUD values again",
    "正在读取校对记录…": "Loading review…",
    "重新读取报告": "Reload review",
    "运行联网校对": "Run gameplay review",
    "正在检索截图并校对画面…": "Finding screenshots and reviewing the frame…",
    "校对结果与当前版本不匹配，请重新打开报告。": "This review belongs to a different frame. Reload the review.",
    "原始成图已保存。请在成图中查看校对状态，或单独运行实机校对。": "The original image was saved. Open its review or run a separate gameplay review.",
    "请选择支持的游戏。": "Select a supported game.",
    "截图检索已超时。": "The screenshot search timed out.",
    "Steam 正在限制截图请求，请稍后重试。": "Steam is limiting screenshot requests. Try again later.",
    "未能从 Steam 获取玩家截图。": "Could not retrieve a player screenshot from Steam.",
    "Steam 截图资源超过读取上限。": "The Steam screenshot exceeds the download limit.",
    "截图尺寸不适合画面对照。": "The screenshot dimensions are unsuitable for comparison.",
    "玩家截图无法解码。": "The player screenshot could not be decoded.",
    "此游戏暂无可核实的玩家截图，请稍后重试。": "No player screenshots could be verified for this game. Try again later.",
    "对照审查没有返回有效的 JSON。": "The reviewer returned invalid JSON.",
    "对照审查格式无效。": "The reviewer returned an invalid report.",
    "实机对照审查缺少有效的结论、证据或修正区域。": "The review lacks a valid conclusion, evidence or revision region.",
    "修正画面的宽高比偏离输入过大，已保留原图。": "The revision changed the aspect ratio too much. The original was kept.",
    "修正违反了局部区域约束。": "The revision changed pixels outside its allowed region.",
    "修正期间底图已发生变化。": "The source frame changed during revision.",
    "修正版本与审查记录不一致。": "The revised frame does not match the review record.",
    "成图已变化，请刷新后再审查。": "The frame has changed. Refresh before reviewing.",
    "实机对照正在运行，请稍后刷新。": "A gameplay review is in progress. Refresh in a moment.",
    "上次对照在运行中中断，已保留原图和调用记录。": "The last review was interrupted. The original and call history were saved.",
    "本次实机对照预算已用完。": "This gameplay review has reached its call budget.",
    "请在 API 设置中配置 Gemini 后再对照审查。": "Configure Gemini in API settings before starting the review.",
    "实机截图摘要无效。": "The gameplay screenshot hash is invalid.",
    "未找到可用的实机截图。": "No usable gameplay screenshot was found.",
    "HUD 标注": "HUD labels",
    "更新 HUD 标注": "Update HUD labels",
    "可见字段数": "Visible field count",
    "界面类型": "Screen type", "查看像素": "View pixels", "成图局部": "Final frame detail",
    "相邻标识": "Nearby indicator", "可辨片段": "Legible fragment", "所属实例": "Owner or instance",
    "未发现可标注的 HUD 字段。": "No HUD fields were detected in this frame.",
    "部分区域尚未读完，可以重试。": "Some regions could not be read. Retry to check them again.",
    "这张成图尚未读取 HUD。": "This frame’s HUD has not been read yet.",
    "存活总人数": "Players alive",
    "本地玩家击杀数": "Local player kills",
    "小地图": "Minimap",
    "罗盘": "Compass",
    "准星": "Crosshair",
    "生命条": "Health bar",
    "小队成员": "Squad member",
    "队伍列表": "Squad roster",
    "可见": "Visible",
    "读取 HUD 数值": "Read HUD values",
    "正在读取 HUD…": "Reading HUD…",
    "重试读取": "Retry reading",
    "归属待核": "Ownership unconfirmed",
    "复核标签归属": "Check field ownership",
    "更新标签定位": "Update field locations",
    "使用当前模型读取": "Read with current model",
    "导出 HUD JSON": "Export HUD JSON",
    "模型读数": "Model reading",
    "回合倒计时": "Round timer",
    "左侧比分": "Left score",
    "右侧比分": "Right score",
    "当前武器": "Active weapon",
    "剩余金钱": "Money",
    "生命值": "Health",
    "护甲": "Armor",
    "弹匣弹药": "Magazine ammo",
    "备用弹药": "Reserve ammo",
    "玩家得分": "Player score",
    "击杀数": "Kills",
    "死亡数": "Deaths",
    "助攻数": "Assists",
    "地图位置": "Map location",
    "回合数": "Round number",
    "左侧存活人数": "Players alive (left)",
    "右侧存活人数": "Players alive (right)",
    "左侧队名": "Left team",
    "右侧队名": "Right team",
    "圈数": "Lap",
    "比赛排名": "Race position",
    "生成时规划的 HUD": "HUD planned at generation", "像素已核对": "Pixel-checked",
    "自动规划 HUD 文字与位置，成图后逐项复读。": "HUD text and positions are planned automatically, then checked against the final frame.",
    "比赛计时": "Race time", "车速": "Vehicle speed", "车速单位": "Speed unit", "漂移奖励": "Drift bonus",
    "对手距离": "Rival distance", "追逐状态": "Pursuit status", "追逐目标": "Pursuit objective",
    "通缉热度指示": "Heat indicator", "氮气表": "Nitrous gauge", "标记实例": "Marker instance",
    "HUD 读数响应格式无效。": "Gemini returned an invalid HUD reading.",
    "HUD 界面文字格式无效。": "The interface reader returned invalid text.",
    "HUD 界面缺少名称。": "The interface reader omitted a label.",
    "HUD 界面字段标识无效。": "The interface reader returned an invalid field ID.",
    "HUD 界面条目格式无效。": "The interface reader returned an invalid entry.",
    "HUD 界面未返回有效的像素证据位置。": "The interface reader did not locate the evidence in the image.",
    "HUD 界面字段类型或状态无效。": "The interface reader returned an invalid field type or status.",
    "HUD 界面区域响应格式无效。": "The interface reader returned an invalid region list.",
    "HUD 界面区域标识重复。": "The interface reader returned duplicate region IDs.",
    "HUD 界面读数列表无效。": "The interface reader returned an invalid list of readings.",
    "HUD 字段标识、标签、区域、归属或单位无效。": "The HUD field has an invalid ID, name, region, owner or unit.",
    "HUD 的位置、原文或可见依据无效。": "The HUD field has an invalid location, transcription or evidence.",
    "HUD 读数字段不完整。": "Gemini returned incomplete HUD fields.",
    "HUD 读数包含无效字段值。": "Gemini returned an invalid HUD field value.",
    "HUD 读数重复或缺少对应玩家。": "The HUD readings contain a duplicate field or are missing a player.",
    "无法辨认": "Unreadable",
    "未显示": "Not visible",
    "HUD 读数与当前成图不匹配，请重新读取。": "The HUD readings do not match this frame. Read the values again.",
    "请提供案例 ID 和成图摘要以读取 HUD。": "Select a saved frame before reading its HUD.",
    "成图已更改，请刷新后读取 HUD。": "The result image has changed. Refresh it before reading the HUD.",
    "此成图正在读取 HUD，请稍后刷新。": "A HUD reading is in progress for this frame. Refresh it shortly.",
    "HUD 读取尚未完成，请稍后刷新或重试读取。": "HUD reading is incomplete. Refresh or retry the reading shortly.",
    "请先在 API 设置中配置 Gemini，再读取 HUD。": "Connect Gemini in API settings before reading HUD values.",
    "HUD 读数未能保存，请稍后重试。": "The HUD readings could not be saved. Try again shortly.",
    "此成图的 HUD 数值可直接导出为 JSON。": "Export this frame’s HUD readings as a JSON file.",
    "ZIP 包含成图、已保存的对象标注和 HUD 数值 JSON。": "The ZIP includes the result image, saved object labels and HUD readings as JSON.",
    "打开新版工作台设置": "Open settings in the updated workbench",
    "在新版中打开 API 设置": "Open API settings in the updated workbench",
    "此窗口连接了旧版工作台。启动新版 RAZERImageLab 后可在此重试。": "This window is connected to an older workbench. Start the updated RAZERImageLab and try again here.",
    "生成场景": "Generate scene",
    "Gemini 尚未配置": "Gemini not configured",
    "Gemini 会自动对照原图与编辑指令审查成图。": "Gemini automatically checks the result against the source image and your instructions.",
    "成图后使用 Gemini 检测人物": "Detect people with Gemini after editing",
    "生成后会核对场景描述，并标注成图中可见的 HUD。": "The generated frame is checked against your scene description and its visible HUD is labeled.",
    "Gemini 生成横向图像后，将自动核对场景描述与成图。": "Gemini generates a landscape image and checks it against your scene description.",
    "新场景使用 Gemini 生成。": "New scenes use Gemini.",
    "Gemini 场景生成不接受随机种子。": "Gemini scene generation does not accept a seed.",
    "移除对象使用 Gemini 修复引擎。": "Object removal uses Gemini inpainting.",
    "生成记录": "Generation details",
    "已生成图像": "Generated image",
    "生成图像已添加到素材库": "Generated image added to the asset library",
    "请更新并重启本地工作台服务，以启用整幅场景生成。": "Update and restart the local workbench service to enable scene generation.",
    "打开截图或生成场景，即可开始编辑。": "Open a screenshot or generate a scene to start editing.",
    "场景模板": "Scene template",
    "描述版本": "Prompt version",
    "完整描述": "Full prompt",
    "简短描述": "Short prompt",
    "我的修改": "My draft",
    "参考游戏截图": "Reference game screenshot",
    "生成参考图": "Generation reference",
    "生成方式": "Generation mode",
    "预览暂不可用": "Preview unavailable",
    "待核对字段": "Fields to inspect",
    "恢复自动识别": "Reset to automatic",
    "生成计划": "Generation plan",
    "页面类型": "Page type",
    "识别中…": "Identifying…",
    "游戏待识别": "Unidentified game",
    "游戏名称": "Game name",
    "全场景": "Entire scene",
    "可见场景区域": "Visible world only",
    "自动识别": "Automatic",
    "按成图识别": "Discover from image",
    "已手动调整": "Manually adjusted",
    "分割": "Segmentation",
    "不适用": "Not applicable",
    "设置项名称": "Setting name",
    "设置项的值": "Setting value",
    "选中的标签页": "Selected tab",
    "菜单标题": "Menu title",
    "菜单项": "Menu entry",
    "选中的菜单项": "Selected entry",
    "结算标题": "Results heading",
    "参赛者": "Participant",
    "得分或用时": "Score or time",
    "商品名": "Item name",
    "商品价格": "Item price",
    "选中的商品": "Selected item",
    "可用货币": "Available currency",
    "选项名称": "Option name",
    "当前选项": "Selected option",
    "选项属性": "Option attribute",
    "操作按钮": "Action button",
    "状态信息": "Status",
    "场景对象": "World object",
    "界面读数": "Screen readout",
    "比赛名次": "Race position",
    "道具栏": "Item slot",
    "赛车": "Kart",
    "车手名": "Racer name",
    "完赛时间": "Finish time",
    "车辆名称": "Vehicle name",
    "购买费用": "Purchase cost",
    "运行费用": "Running cost",
    "公司资金": "Company funds",
    "单位类型": "Unit type",
    "招募费用": "Recruit cost",
    "可用金币": "Available gold",
    "选中的单位": "Selected unit",
    "经验值": "Experience",
    "名次": "Rank",
    "车站": "Station",
    "车辆": "Vehicle",
    "日期": "Date",
    "回合": "Turn",
    "金币": "Gold",
    "车速": "Speed",
    "相对深度": "Relative depth",
    "生成计划只支持调整游戏和页面类型。": "Only the game and page type can be adjusted.",
    "请输入有效的游戏名称（最多 80 个字符）。": "Enter a valid game name (up to 80 characters).",
    "请选择有效的页面类型。": "Select a valid page type.",
    "纯文本": "Text only",
    "使用参考图": "Reference image",
    "参考图来源": "Reference source",
    "从图库自动匹配": "Match from the screenshot library",
    "生成后检查": "Post-generation checks",
    "联网对照实机截图": "Compare with gameplay screenshots online",
    "按游戏和页面匹配实机截图": "Match a screenshot by game and page",
    "生成页型": "Planned page",
    "主菜单": "Main menu",
    "设置页面": "Settings page",
    "商城或采购": "Shop or procurement",
    "结算页面": "Results page",
    "选择页面": "Selection page",
    "游玩画面": "Gameplay",
    "待识别页面": "Unclassified page",
    "当前实机镜头校对只支持游玩页面。请查看此界面的生成审查。": "Camera comparison supports gameplay pages. See the generation review for this interface.",
    "预览匹配": "Preview match",
    "正在匹配参考图…": "Matching a gameplay reference…",
    "选图记录": "Reference selection",
    "查看截图来源": "View screenshot source",
    "参考图策略须为 auto、none 或 random。": "Choose auto, none or random for the reference policy.",
    "随机选图种子仅适用于 random 策略，且须为 1–128 个字符。": "Reference seeds must be 1–128 characters and apply only to random selection.",
    "知识库参考图与选图记录不一致。": "The library image does not match its selection record.",
    "参考图选取记录与生成输入不一致。": "The selection record does not match the saved generation input.",
    "知识库参考图格式或尺寸无效。": "The library reference has an invalid format or dimensions.",
    "请提供场景描述以预览匹配结果。": "Enter a scene brief to preview the match.",
    "模板参考资料": "Template source",
    "仅使用文字描述": "Text only",
    "当前案例成图": "Current result",
    "当前案例原图": "Original input",
    "上传参考图": "Upload reference image",
    "参考图文件": "Reference image file",
    "画面比例": "Aspect ratio",
    "生成参考图预览": "Generation reference preview",
    "查看生成参考图": "View generation reference",
    "从生成图中移除对象": "Remove from generated scene",
    "撤去刚添加的对象": "Remove last insertion",
    "从添加前的图层还原": "Restore the original pixels",
    "打开移除前的案例": "Open source case",
    "打开生成底图": "Open generated scene",
    "移除方式": "Removal method",
    "还原添加前的画面": "Restore the pre-insertion frame",
    "本次修复出图次数": "Image model calls",
    "下载扩展前的选区": "Download selection before padding",
    "请选择参考案例帧或上传参考图。": "Choose a case frame or upload a reference image.",
    "参考图的来源参数不完整或互相冲突。": "Provide one complete reference source.",
    "请指定有效的参考案例 ID。": "Choose a valid reference case.",
    "参考帧的 SHA-256 无效。": "The reference frame has an invalid SHA-256 digest.",
    "参考帧内容已改变，请刷新案例再生成。": "The reference frame has changed. Reload the case and try again.",
    "参考图最多 1600 万像素。": "Reference images can contain up to 16 megapixels.",
    "找不到该次生成绑定的参考图。": "The reference image for this generation is missing.",
    "已保存的参考图与生成记录不一致。": "The saved reference image differs from the generation record.",
    "添加案例的底图、成图或图层摘要发生变化，请重新核对。": "The source, result or inserted layer changed. Check the case again.",
    "未找到与该人物绑定的轮廓或投影。": "The saved silhouette or shadow for this actor could not be found.",
    "保存的图层尺寸或通道无法与成图对齐。": "The saved layer dimensions or channels do not match the result.",
    "添加前的底图与来源案例不符。": "The pre-insertion image differs from its source case.",
    "原底图还原需要从添加案例的成图选择单个新增对象。": "Select one inserted object in the edited frame to restore its original pixels.",
    "该成图缺少可独立还原的单一新增对象；可使用掩膜移除。": "This frame has no single reversible insertion. Use masked removal.",
    "添加前后的图像尺寸不一致。": "The image dimensions changed during insertion.",
    "成图变化与保存的对象或投影范围不一致。": "Changed pixels fall outside the saved object and shadow.",
    "还原期间成图或标注发生变化。": "The result or annotations changed during restoration.",
    "已保存的添加前底图": "Saved pre-insertion frame",
    "自定义场景": "Custom scene",
    "场景描述": "Scene prompt",
    "生成引擎": "Generation engine",
    "本地扩散模型": "Local diffusion",
    "图像模型": "Image model",
    "API 服务商": "API provider",
    "API 基础地址": "API base URL",
    "视觉模型 ID": "Vision model ID",
    "图像模型 ID（可选）": "Image model ID (optional)",
    "粘贴 API 密钥": "Paste your API key",
    "测试并连接": "Test & connect",
    "可混用已连接服务的模型。保存后应用于后续任务。": "Mix models from connected providers. Changes apply to future tasks.",
    "DeepSeek 负责读图与复核。生成和编辑请搭配图像服务。": "DeepSeek handles vision and review. Connect an image provider for generation and editing.",
    "用内置小图测试视觉和 JSON 响应，不会调用绘图。": "Tests vision and JSON output with a small image. No image generation is requested.",
    "请先在 API 与模型设置中连接图像服务。": "Connect an image provider in API & model settings.",
    "API 已配置": "API configured",
    "API 尚未配置": "API not configured",
    "模型复查": "Model review",
    "模型编辑": "Model edit",
    "重新检测人物": "Detect people again",
    "连接视觉模型即可检测人物。": "Connect a vision model to detect people.",
    "成图后检测人物": "Detect people after editing",
    "视觉模型会对照原图与编辑指令审查成图。": "The vision model checks the result against the source and instructions.",
    "API 连接失败或响应无效。": "Connection failed or the API returned an invalid response.",
    "请填写 HTTPS 服务地址，或本机 HTTP 地址，包含 API 路径。": "Enter an HTTPS or local HTTP URL including the API path.",
    "当前账号缺少兼容的视觉模型。": "No compatible vision model is available to this account.",
    "模型未通过视觉与结构化输出校验，请核对模型访问权限后重试。": "Vision and JSON verification failed. Check model access.",
    "请填写兼容服务的视觉模型 ID。": "Enter a vision model ID for this service.",
    "API 未返回模型列表。": "The service did not return a model list.",
    "API 密钥已更改或不可用，请重新测试连接。": "The API key changed or is unavailable. Test the connection again.",
    "视觉模型未返回完整的 JSON。": "The vision model returned incomplete or invalid JSON.",
    "请先配置图像去除模型和密钥。": "Configure an image removal model and key first.",
    "API 与模型设置": "API & model settings",
    "打开 API 与模型设置": "Open API & model settings",
    "请从左下角的 API 与模型设置连接 Gemini。": "Connect Gemini in API & model settings at the bottom left.",
    "已通过冒烟测试": "Smoke test passed",
    "本次测试失败": "Smoke test failed",
    "新密钥未通过": "New key failed verification",
    "新密钥待校验": "New key pending verification",
    "已配置 · 待校验": "Configured · unverified",
    "尚未连接": "Not connected",
    "API 密钥": "API key",
    "输入新密钥可更换当前连接": "Enter a new key to replace the current connection",
    "粘贴 Gemini API 密钥": "Paste your Gemini API key",
    "运行冒烟测试": "Run smoke test",
    "测试并启用": "Test & enable",
    "使用内置测试图校验 Gemini。新密钥通过后立即启用。": "A built-in test image verifies Gemini. A new key takes effect once it passes.",
    "密钥来源": "Key source",
    "工作台安全存储": "Secure workbench storage",
    "环境变量": "Environment",
    "Windows 凭据管理器": "Windows Credential Manager",
    "macOS 钥匙串": "macOS Keychain",
    "上次通过": "Last passed",
    "冒烟模型": "Probe model",
    "Agent 模型分配": "Agent models",
    "视觉理解模型": "Vision models",
    "整图生成": "Scene generation",
    "图像编辑": "Image editing",
    "对象去除": "Object removal",
    "空间规划": "Spatial planning",
    "结果审查": "Result review",
    "独立复查": "Independent recheck",
    "选择模型": "Select a model",
    "此密钥没有可选的兼容模型。": "This key has no compatible models in this group.",
    "通过密钥校验后可调整各角色的模型。": "Verify the key to change the model for each role.",
    "选择当前密钥可用的模型，更改将用于后续调用。": "Choose models available to this key. Changes apply to future calls.",
    "关闭": "Close",
    "保存模型配置": "Save model settings",
    "正在读取连接设置…": "Loading connection settings…",
    "重新读取设置": "Reload settings",
    "正在校验密钥、模型目录和视觉响应…": "Checking the key, model catalog, and visual response…",
    "正在保存模型配置…": "Saving model settings…",
    "冒烟测试通过，可以调整角色模型。": "Smoke test passed. You can now change the agent models.",
    "模型配置已保存。": "Model settings saved.",
    "设置已保存。请刷新工作台以更新运行状态。": "Settings saved. Refresh the workbench to update its runtime status.",
    "设置已更新，请重新读取后再修改。": "Settings changed in another session. Reload before editing.",
    "连接测试正在进行，请稍后重试。": "A connection test is already running. Try again shortly.",
    "无法访问本机配置或凭据存储，请检查当前用户的存储权限和可用空间。": "Cannot access local settings or credentials. Check storage permissions and available space.",
    "请从本机工作台打开 API 设置后重试。": "Open API settings on the local workbench and try again.",
    "请为全部六个角色选择相应类别的可用模型。": "Choose an available model of the matching type for all six roles.",
    "请输入有效的 Gemini API Key。": "Enter a valid Gemini API key.",
    "模型服务无法完成连接测试，请核对密钥后重试。": "The provider could not complete the connection test. Check the key and try again.",
    "Gemini 模型目录超过大小上限。": "The Gemini model catalog exceeds the size limit.",
    "无法连接 Gemini 模型目录，请检查网络后重试。": "Could not reach the Gemini model catalog. Check your network and try again.",
    "Gemini 返回的模型目录格式无效。": "Gemini returned an invalid model catalog.",
    "Gemini 返回的模型目录分页无效。": "Gemini returned invalid model catalog pagination.",
    "账户目录缺少工作台所需的图像生成或视觉推理模型，请检查模型权限。": "This key needs access to both image generation and vision models. Check its model permissions.",
    "Gemini 未通过视觉与结构化输出校验，请核对模型访问权限后重试。": "Gemini failed the visual and structured output check. Check model access and try again.",
    "设置请求缺少版本或包含未知字段。": "The settings request is missing its revision or contains unrecognized fields.",
    "设置正在更新，请稍后重试。": "Settings are being updated. Try again shortly.",
    "设置已更新，请重新打开设置并重试。": "Settings have changed. Reopen them and try again.",
    "请先运行 API 冒烟测试，再配置模型。": "Run the API smoke test before configuring models.",
    "Google 未接受此密钥。": "Google did not accept this key.",
    "Google 报告密钥已过期。": "Google reports that this key has expired.",
    "密钥的 API 使用限制阻止了此服务。": "This service is blocked by the key’s API restrictions.",
    "密钥的 IP 使用限制阻止了此请求。": "This request is blocked by the key’s IP restrictions.",
    "密钥的来源限制阻止了此请求。": "This request is blocked by the key’s origin restrictions.",
    "项目未启用 Generative Language API。": "Enable the Generative Language API for this project.",
    "项目计费未启用。": "Billing is disabled for this project.",
    "请核对密钥所属的 Google Cloud 项目。": "Check the Google Cloud project associated with this key.",
    "Google 已报告此密钥泄露并拒绝调用，请在 AI Studio 换用新密钥。": "Google reports this key has been leaked and rejected it. Replace it in AI Studio.",
    "Google 要求为密钥所属项目启用计费。": "Google requires billing to be enabled for this key’s project.",
    "Google 报告当前模型至少一项请求配额为 0。": "Google reports at least one request quota for this model is zero.",
    "描述场景中的地点、人物、视角、光照和界面元素。": "Describe the setting, characters, camera angle, lighting and HUD.",
    "素材名称（可选）": "Asset name (optional)",
    "尚未配置": "Not configured",
    "已配置": "Configured",
    "请在服务端设置密钥并重启服务。": "Set the API key on the server and restart it.",
    "重新检查配置": "Check configuration again",
    "尚未安装": "Not installed",
    "请在本机安装生成模型。": "Install the generation model on this computer.",
    "本机生成一张 768 × 512 图像。": "Generates one 768 × 512 image on this computer.",
    "每次请求生成一张横向图像，服务商可能收费。": "Each request generates one landscape image and may incur provider charges.",
    "请在成图中核对人数、文字和 HUD 数值。": "Check character counts, text and HUD values in the result.",
    "正在等待模型生成场景…": "Waiting for the model to generate the scene…",
    "场景提示词需要 1–8000 个字符。": "Enter a scene prompt between 1 and 8000 characters.",
    "随机种子": "Seed",
    "随机种子（可选）": "Seed (optional)",
    "留空以随机生成": "Leave blank for a random seed",
    "请在启动工作台的环境中配置 GEMINI_API_KEY 或 GOOGLE_API_KEY。": "Set GEMINI_API_KEY or GOOGLE_API_KEY in the environment that starts RAZERImageLab.",
    "本机场景生成器或模型尚未安装。": "Install the local scene generator and model.",
    "请先运行 RAZERImageLab --install-scene-model 安装本地生成模型。": "Run RAZERImageLab --install-scene-model to install the local scene model.",
    "本地绘图模型正忙，请等待当前任务完成。": "The local model is busy. Wait for the current image to finish, then retry.",
    "本地生成超过五分钟，请检查显存和显卡驱动后重试。": "Local generation timed out after five minutes. Check GPU memory and drivers, then retry.",
    "本地绘图引擎未能生成画面，请检查可用内存、显卡驱动和模型安装。": "The local engine could not generate the image. Check available memory, graphics drivers and the model installation.",
    "本地绘图引擎返回了错误的画面尺寸。": "The local engine returned an image with unexpected dimensions.",
    "本地生成文件无法读写，请检查运行时和可用磁盘空间。": "Could not read or write a local generation file. Check the runtime and available disk space.",
    "同一请求 ID 已用于不同的场景生成参数。": "This request ID was already used with different scene settings.",
    "本次生成正在进行或上次生成被中断。请刷新案例库查看结果。": "This request is in progress or was interrupted. Refresh the asset library to check for the result.",
    "已保存的场景图片与生成记录不一致。": "The saved scene image differs from its generation record.",
    "场景生成请求包含未知参数。": "The scene generation request contains unknown parameters.",
    "标题和提示词需要有效的 Unicode 文本。": "Enter valid Unicode text for the title and prompt.",
    "请选择可用的场景生成服务。": "Choose an available generation engine.",
    "只有本地生成支持随机种子，请填写 0–2147483647 的整数。": "Local generation accepts a seed between 0 and 2147483647.",
    "场景预设不存在。": "The selected scene template could not be found.",
    "请求 ID 须为 1–64 位字母、数字、下划线或连字符。": "The request ID must contain 1–64 letters, digits, underscores or hyphens.",
    "OpenAI 场景生成需要 API Key、模型 ID 和提示词。": "OpenAI scene generation requires an API key, model ID and prompt.",
    "Gemini 场景生成需要有效的模型 ID 和提示词。": "Gemini scene generation requires a valid model ID and prompt.",
    "Gemini 未返回完整的场景图片，请检查提示词和图像模型。": "Gemini did not return a complete scene image. Check the prompt and image model.",
    "Gemini 返回的图片无法解码为有效的单帧图片。": "Gemini did not return a valid single-frame image.",
    "Gemini 返回的图片超过 1600 万像素。": "The image from Gemini exceeds 16 megapixels.",
    "关闭对话框": "Close dialog",
    "取消": "Cancel",
    "导出标注": "Export annotations",
    "参考对象": "Reference objects",
    "导出格式": "Export format",
    "每个参考框保存为类别编号、归一化中心点和宽高。类别顺序见 classes.txt。": "Each label stores a class ID, normalized center coordinates, width and height. Class names are listed in classes.txt.",
    "instances.json 包含类别、图像信息和像素坐标框 [左, 上, 宽, 高]。": "instances.json contains categories, image details and pixel boxes in [left, top, width, height] format.",
    "manifest.json 保留对象 ID、像素边界框、属性和归属关系。": "manifest.json preserves object IDs, pixel bounding boxes, attributes and owner relationships.",
    "数据包类别": "Dataset classes",
    "类别名称": "Class name",
    "当前成图对象数": "Objects in image",
    "此数据包暂无参考类别。": "This dataset has no reference classes yet.",
    "ZIP 包含当前成图原文件，仅导出已保存的对象标注。其他场景对象和检测候选框需先经人工复核并保存。": "The ZIP contains the edited image file and its saved object annotations. To include other scene objects or detector candidates, review and save their boxes first.",
    "已核对为空，此样本将导出零个参考框。": "This sample was verified empty and will export with zero reference boxes.",
    "下载 ZIP": "Download ZIP",
    "正在校验成图并准备 ZIP…": "Verifying the edited image and preparing the ZIP…",
    "ZIP 下载已开始。": "ZIP download started.",
    "标注或类别表已更新，请核对后重新下载。": "The annotations or class list changed. Review the updated details and download again.",
    "当前样本已变化，请重新打开导出窗口。": "The current sample changed. Reopen the export dialog.",
    "导出失败，请检查本地连接后重试。": "Export failed. Check the local connection and try again.",
    "请先保存此成图的参考标注。": "Save reference annotations for this image before exporting.",
    "请先复核并保存候选框。": "Review and save the candidate boxes before exporting.",
    "样本 ID 无效。": "The sample ID is invalid.",
    "成图尺寸无效。": "The edited image dimensions are invalid.",
    "参考对象列表无效。": "The reference object list is invalid.",
    "对象 ID 缺失或重复。": "An object ID is missing or duplicated.",
    "对象类别无效。": "An object class is invalid.",
    "参考框越界或面积无效。": "A reference box is outside the image or has an invalid area.",
    "对象关联或编辑目标 ID 无效。": "An object relationship or edit target ID is invalid.",
    "不支持此导出格式。": "This export format is unsupported.",
    "数据包类别表无效。": "The dataset class list is invalid.",
    "无法读取成图，请重试。": "Could not read the edited image. Try again.",
    "成图需要是有效的 PNG、JPEG 或 WebP。": "The edited image must be a valid PNG, JPEG or WebP file.",
    "成图尺寸与标注不一致，请刷新样本。": "The image dimensions differ from the annotations. Refresh the sample.",
    "成图摘要与样本记录不一致，请刷新样本。": "The image hash differs from the saved sample. Refresh the sample.",
    "此浏览器无法校验成图摘要。": "This browser cannot verify the image hash.",
    "导出文件过大。": "The export file is too large.",
    "运行定位实验": "Run localization experiment",
    "在固定的编辑前后图上预测变化区域，用已有参考框核对定位结果。此次运行在本机完成。": "Predict changed regions in the before-and-after images and compare them with the reference boxes. This experiment runs locally.",
    "定位策略": "Localization strategy",
    "评测切分": "Evaluation split",
    "开发集": "Development set",
    "测试集": "Test set",
    "全部样本": "All samples",
    "开始运行": "Start run",
    "此对照尚无运行记录。": "This comparison has no runs yet.",
    "定位器": "Localizer",
    "命中": "Hits",
    "多检": "False positives",
    "漏检": "Misses",
    "冻结参数对照": "Fixed-parameter comparison",
    "对照方法": "Methods to compare",
    "两种定位器在当前数据包随附的测试图上使用相同输入。实验沿用冻结参数，个人导入和修改的标签不参与本次复测。": "Both localizers use the same test images and fixed parameters from this dataset pack. The comparison excludes personal imports and label edits.",
    "在测试集运行": "Run on test set",
    "正在读取最近记录…": "Loading the latest run…",
    "导入图像对": "Import pair",
    "样本名称": "Sample name",
    "例如：雨夜赛道上的蓝色赛车": "e.g. Blue race car on a rainy track at night",
    "编辑指令": "Edit instruction",
    "描述原图到成图发生的修改": "Describe what changed between the two images",
    "编辑前": "Before",
    "编辑后": "After",
    "选择显示尺寸一致的单帧 PNG、JPEG 或 WebP，每张最多 8 MiB。导入后可添加人工参考框。": "Choose two single-frame PNG, JPEG or WebP images with the same dimensions, up to 8 MiB each. You can add reference boxes after import.",
    "保存图像对": "Save image pair",
    "输入版本": "Input image",
    "原图（编辑前）": "Original image (before edit)",
    "成图（继续编辑）": "Edited image (continue editing)",
    "上传新截图": "Upload a new screenshot",
    "新截图": "New screenshot",
    "编辑样本": "Edit sample",
    "按指令改数值": "Edit bar value",
    "本地 HUD": "Local HUD",
    "插入素材": "Insert asset",
    "移除对象": "Remove object",
    "用于移除对象的输入画面": "Source image for object removal",
    "拖动绘制移除区域": "Drag to draw the removal region",
    "修复区域": "Area to inpaint",
    "修复引擎": "Inpainting engine",
    "本地 Big-LaMa": "Big-LaMa (local)",
    "云端修复模型": "Cloud inpainting model",
    "Gemini 根据黑白参考蒙版修复截图。工作台只合成蒙版内的像素。": "Gemini uses a black-and-white reference mask to edit the screenshot. The workbench blends only the pixels inside the mask.",
    "正在修复所选区域…": "Inpainting the selected region…",
    "请选择本地、OpenAI 或 Gemini 修复引擎。": "Select local, OpenAI or Gemini inpainting.",
    "OpenAI 返回的图像尺寸与请求的修复画布不一致。": "The OpenAI image dimensions do not match the requested inpainting canvas.",
    "Gemini 返回的图像尺寸与请求的修复画布不一致。": "The Gemini image dimensions do not match the requested inpainting canvas.",
    "无法读取 OpenAI 返回的单帧修复画布。": "Could not read a single-frame inpainting result from OpenAI.",
    "无法读取 Gemini 返回的单帧修复画布。": "Could not read a single-frame inpainting result from Gemini.",
    "编辑掩膜须与输入图像同尺寸，同时包含透明编辑区和不透明保护区。": "Use a mask with the same dimensions as the image, a transparent region to edit and an opaque region to preserve.",
    "无法读取图像或 PNG 编辑掩膜。": "Could not read the image or its PNG editing mask.",
    "移除区域": "Removal region",
    "删除指令（可选）": "Removal instruction (optional)",
    "描述要删除的对象和需要保留的细节": "Describe what to remove and which details to preserve",
    "模型参考范围": "Model context",
    "自动（有指令时参考整图）": "Auto (full frame with instructions)",
    "局部放大与蒙版": "Magnified region and mask",
    "整幅截图": "Full screenshot",
    "调整上次选区": "Refine previous selection",
    "保存调整结果": "Save refined result",
    "匹配选区边缘色调": "Match color to the edge of the mask",
    "调整选区并复用生成图": "Refine mask with the saved generation",
    "修改上次蒙版，无需重新生成": "Brush the previous mask without regenerating",
    "正在合成调整后的选区…": "Compositing the refined selection…",
    "无法读取已保存的选区。": "The saved selection could not be loaded.",
    "画笔调整上次的最终蒙版。保存时复用原始生成图，无需再次调用模型。": "Brush the previous final mask. Saving reuses the original generated image with no additional model call.",
    "使用整幅场景修复时，请描述要移除的目标和背景。": "Describe the target and background for full-frame removal.",
    "Gemini 改变了选区周围的整体画面，无法安全回贴。": "Gemini changed the surrounding scene too much to align the edit.",
    "Gemini 返回的画面比例发生变化，无法与原图配准。": "The generated aspect ratio changed too much to align with the source.",
    "为站立人物添加脚底接触阴影": "Add contact shadows beneath standing characters",
    "点选人物与投影": "Click a person and shadow",
    "点选人物或调整蒙版": "Click a person or brush the mask",
    "点击要移除的人物内部以预览选区。": "Click inside the person you want to remove to preview the selection.",
    "Gemini 正在分割点选人物和投影…": "Gemini is segmenting the selected person and shadow…",
    "仅有人物粗框。请用画笔校正边缘并核对投影后再移除。": "Only a coarse person box is available. Refine its edges with the brush and check the shadow before removing.",
    "人物已选中。投影待人工核对，可用画笔补选。": "Person selected. Review the shadow and add it with the brush if appropriate.",
    "点选人物以请求 Gemini 预览，或直接用画笔绘制选区。": "Click a person to request a Gemini preview, or brush the selection by hand.",
    "配置 Gemini 密钥即可点选人物。也可用画笔绘制选区。": "Configure a Gemini key to select a person by clicking. You can also draw a mask with the brush.",
    "检查人物与投影。可用画笔调整，或再次点选人物。": "Review the person and cast shadow. Brush to adjust or click another person.",
    "未找到明确投影。可用画笔补充选区，或再次点选人物。": "No clear cast shadow found. Add pixels with the brush or click another person.",
    "包含投影": "Include cast shadow",
    "人物": "Person",
    "投影": "Cast shadow",
    "扩展区域": "Padding",
    "蒙版工具": "Mask tools",
    "点选人物": "Pick person",
    "Gemini 检测人物": "Detect people with Gemini",
    "用 Gemini 重新检测": "Detect again with Gemini",
    "配置 Gemini 密钥即可检测人物。": "Configure a Gemini key to detect people.",
    "画笔添加": "Add",
    "画笔擦除": "Erase",
    "画笔直径（原图 px）": "Brush diameter (source px)",
    "撤销一笔": "Undo stroke",
    "重置画笔": "Reset strokes",
    "点选蒙版与当前输入不匹配，请重新点选。": "The selection does not match this image. Click the person again.",
    "未选中人物，请在人物内部重新点选。": "No person selected. Click again inside the person.",
    "点选蒙版无法读取，请重新点选。": "Could not read the proposed mask. Click the person again.",
    "请先确认有效的人物选区。": "Review a valid person selection first.",
    "点选位置必须是原图范围内的整数像素坐标。": "Choose a pixel inside the source image.",
    "未能定位点选的主体，请在主体内部重新点选。": "Could not find the selected subject. Click again inside it.",
    "投影掩膜尺寸与截图不匹配。": "The cast shadow mask dimensions do not match the screenshot.",
    "点选确认需要提供预览编号和投影开关。": "Select a new preview and confirm whether to include the cast shadow.",
    "点选预览已失效，请重新点选主体。": "The preview expired. Click the subject again.",
    "点选预览与当前底图或标注版本不一致，请重新点选。": "The source image or annotations changed. Reload and click the subject again.",
    "绘制矩形": "Draw a rectangle",
    "上传蒙版 PNG": "Upload a PNG mask",
    "在画面上拖出矩形，或输入原图像素坐标。": "Drag a rectangle on the image or enter source pixel coordinates.",
    "蒙版包含此对象及其关联对象。": "The mask includes this object and the objects it owns.",
    "蒙版 PNG": "PNG mask",
    "蒙版须与输入图像同尺寸。白色标出要移除的像素，黑色或透明区域保留。": "Match the source image dimensions. Mark pixels to remove in white and pixels to keep in black or transparent.",
    "蒙版向外扩展（px）": "Mask padding (px)",
    "首次使用请在服务所在电脑安装 LaMa 权重。": "Install the LaMa weights on the server before the first removal.",
    "LaMa 正在本机修复所选区域…": "LaMa is inpainting the selected region locally…",
    "移除并保存": "Remove and save",
    "请选择 PNG 蒙版。": "Choose a PNG mask.",
    "蒙版尺寸与输入图像不一致。": "The mask dimensions must match the source image.",
    "蒙版须包含要移除和要保留的像素。": "The mask must contain both pixels to remove and pixels to keep.",
    "选择一张截图以框定移除区域。": "Choose a screenshot to select the removal region.",
    "移除结果已保存，可点击「滑动对比」查看变化。": "Removal saved. Select Compare slider to see the change.",
    "重新载入输入图像与标注": "Reload image and annotations",
    "移除校验": "Removal verification",
    "移除区域标注待复核": "Review annotations in the removal region",
    "修复模型": "Inpainting model",
    "蒙版像素": "Pixels in mask",
    "已改变像素": "Changed pixels",
    "蒙版外改变像素": "Changed pixels outside mask",
    "下载移除蒙版": "Download removal mask",
    "请安装或修复本地 LaMa 模型，再重试移除。\nuv run --extra inpaint python -m game_edit.inpaint_engine --install": "Install or repair the local LaMa model, then retry.\nuv run --extra inpaint python -m game_edit.inpaint_engine --install",
    "无法连接本地工作台，请检查服务后重试。": "Could not reach the local workbench. Check the server and try again.",
    "移除框必须是图像内的四个整数坐标，且面积大于零。": "Enter four integer coordinates for a nonempty box inside the image.",
    "移除掩膜需要白色选区的 PNG 图片。": "Choose a PNG mask with the removal area in white.",
    "掩膜必须是 1600 万像素以内的单帧图片。": "Choose a single-frame mask of up to 16 megapixels.",
    "无法读取移除掩膜。": "Could not read the removal mask.",
    "掩膜尺寸必须与底图完全一致。": "Match the mask dimensions to the source image.",
    "请选择一个已保存对象、绘制一个框或提供一张移除掩膜。": "Select a saved object, draw a box or upload a removal mask.",
    "请选择当前成图中已核对的对象。": "Choose a verified object in the current edited image.",
    "移除掩膜没有选中任何像素。": "The mask selects no pixels.",
    "请在移除区域外保留一些背景像素。": "Leave some background pixels outside the removal region.",
    "移除区域与其他已标注对象重叠，请缩小边距或绘制精确掩膜。": "The region overlaps another annotated object. Reduce the padding or draw a more precise mask.",
    "当前底图或标注已变更，请重新打开案例。": "The source image or annotations changed. Reload them before continuing.",
    "移除边距必须是 0 至 32 的整数像素。": "Enter an integer mask padding between 0 and 32 pixels.",
    "羽化宽度必须是 0 至 16 的整数像素。": "Enter an integer feather width between 0 and 16 pixels.",
    "本地修复模型返回了错误的画面尺寸。": "The local inpainting model returned unexpected image dimensions.",
    "移除掩膜外出现了像素变化。": "Pixel verification found changes outside the removal mask.",
    "选区内没有像素变化，请调整移除区域。": "The selected pixels did not change. Adjust the removal region.",
    "所选对象或关联对象没有像素变化，请核对移除区域。": "A selected object or its linked object did not change. Check the removal region.",
    "OpenAI 编辑": "OpenAI edit",
    "Gemini 编辑": "Gemini edit",
    "人物布局": "Character layout",
    "审查成图并生成候选标注": "Review the edited image and suggest annotations",
    "编辑会调用一次图像模型，启用审查会额外调用一次 VLM。": "Editing makes one image model call. Enabling review adds one vision-language model call.",
    "请在运行 RAZERImageLab 的环境中设置": "Set the environment variable",
    "，重启服务后刷新页面。": " where RAZERImageLab runs, then restart the service and refresh this page.",
    "图像模型 ·": "Image model ·",
    "描述要编辑的对象与目标效果": "Describe the object and the change you want",
    "成图后在本机检测人物（people）": "Detect people locally after editing",
    "生成编辑图": "Generate edited image",
    "关联对象（可选）": "Linked object (optional)",
    "不关联": "None",
    "对象": "Object",
    "血条预览，点击画面设置左上角位置": "Health bar preview. Click to place its top-left corner.",
    "点击预览设置血条左上角，或输入像素坐标。": "Click the preview to place the top-left corner of the health bar, or enter pixel coordinates.",
    "血量（%）": "Health (%)",
    "横坐标 X": "X coordinate",
    "纵坐标 Y": "Y coordinate",
    "宽度（px）": "Width (px)",
    "本地绘制 HUD，并同步记录血量与像素框。": "Draw the HUD locally and save its health value and bounding box in pixels.",
    "保存编辑结果": "Save edit",
    "选择一张新截图以预览血条。": "Choose a new screenshot to preview the health bar.",
    "正在读取截图…": "Loading screenshot…",
    "截图尺寸过小，无法放置血条。": "The screenshot is too small for a health bar.",
    "无法读取图片。": "Could not read the image.",
    "请选择可解码的单帧截图。": "Choose a readable, single-frame screenshot.",
    "标注最终成图": "Annotate edited image",
    "在成图上拖出矩形，或直接输入 [左, 上, 右, 下) 像素坐标。保存后此样本使用人工参考框。": "Drag a rectangle on the image, or enter pixel coordinates as [left, top, right, bottom), excluding the right and bottom edges. Saving makes these boxes the reference for this sample.",
    "拖动绘制对象边界框": "Drag to draw an object bounding box",
    "对象类别": "Object category",
    "左 X": "Left X",
    "上 Y": "Top Y",
    "右 X": "Right X",
    "下 Y": "Bottom Y",
    "加入列表": "Add to list",
    "保存标注": "Save annotations",
    "请输入类别与图像范围内的有效矩形。": "Enter a category and a valid rectangle within the image.",
    "应用调整": "Apply changes",
    "请选择不超过 8 MiB 的 PNG、JPEG 或 WebP 图片。": "Choose a PNG, JPEG or WebP image up to 8 MiB.",
    "读取图片失败。": "Could not read the image.",
    "处理中…": "Processing…",
    "实验已完成": "Experiment complete",
    "请先将填写的坐标加入列表。": "Add the current coordinates to the list before saving.",
    "人工标注已保存": "Manual annotations saved",
    "成图已保存，请在人物检测区重试。": "Image saved. Retry in the people detection panel.",
    "成图与人物检测结果已保存": "Image and people detection results saved",
    "已保存新样本": "New sample saved",
    "当前图片与运行快照不匹配，已隐藏历史预测。": "Past predictions are hidden because the current image differs from the run snapshot.",
    "此样本暂无可显示的目标框": "This sample has no boxes to display",
    "当前浏览器不支持全屏查看": "This browser does not support fullscreen",
    "退出全屏": "Exit fullscreen",
    "全屏查看": "Enter fullscreen",

    // Bar editing and verification.
    "能量条": "Energy bar",
    "血条": "Health bar",
    "当前成图中的血条局部": "Close-up of the health bar in the edited image",
    "当前成图中的能量条局部": "Close-up of the energy bar in the edited image",
    "由指令指定": "Specify in the instruction",
    "打开可编辑样本": "Open an editable sample",
    "这张成图没有已标注的血条。执行时会从像素中查找已知纯色样式。": "This image has no annotated health bars. The editor will look for known solid-color bars in the image.",
    "添加本地 HUD": "Add a local HUD",
    "Gemini 视觉规划": "Gemini visual planning",
    "Gemini 视觉规划（未配置）": "Gemini visual planning (not configured)",
    "修改已有血条": "Edit an existing bar",
    "目标对象": "Target object",
    "指令解析方式": "Instruction parser",
    "本地规则": "Local rules",
    "已提交截图与指令，正在等待 Gemini 返回编辑计划": "Screenshot and instruction submitted. Waiting for the Gemini edit plan…",
    "修改并校验": "Edit and verify",
    "载入最新目标并保留指令": "Reload targets and keep instruction",
    "把能量条改为65%": "Set energy to 65%",
    "把选中角色的血量改为65%": "Set the selected character's health to 65%",
    "把血量改为65%": "Set health to 65%",
    "选择一个目标以预览当前成图局部，也可在指令中填写具体对象 ID。": "Select a target to preview it in the edited image, or enter an object ID in the instruction.",
    "支持已知纯色条形样式。存在多条时可输入“把最左侧的血量改为65%”。仅凭像素定位的条形暂不关联角色。": "The editor recognizes known solid-color bars. For multiple bars, try “Set the leftmost health bar to 65%”. Bars found from pixels alone have no character association.",
    "基于当前成图修改填充量，保存时重新读取像素并核对边框和背景。": "The editor changes the fill in the current image, then checks the pixels, border and background when saving.",
    "待查找血条的画面": "Image to scan for health bars",
    "运行视觉模型并编辑": "Run vision model and edit",
    "所属对象": "Owner",
    "未关联": "None",
    "指令目标": "Requested value",
    "像素读回": "Measured value",
    "填充像素": "Filled pixels",
    "完整目标框": "Full target box",
    "实际变化框": "Changed region",
    "无像素变化": "No pixels changed",
    "填充区外": "Outside the fill",
    "像素一致": "Pixels match",
    "需核对": "Needs review",
    "填充宽度取整到像素列，实际比例由成图读回。": "Fill width is rounded to whole pixel columns. The measured percentage comes from the edited image.",
    "血量": "Health",
    "能量": "Energy",
    "数值": "Value",
    "模型推理": "Model inference",
    "视觉模型": "Vision model",
    "返回计划": "Model plan",
    "模型耗时": "Inference time",
    "成图校验": "Image verification",
    "通过": "Pass",
    "待核对": "Needs review",

    // Transparent asset placement.
    "请选择带透明背景的 PNG 素材。": "Choose a PNG asset with a transparent background.",
    "透明素材": "Transparent asset",
    "例如 vehicle": "e.g. vehicle",
    "放置方式": "Placement method",
    "画面点选与坐标": "Click or enter coordinates",
    "中文位置指令": "Placement instruction",
    "位置指令": "Placement instruction",
    "把上传的车辆素材放在右侧": "Place the uploaded vehicle on the right",
    "素材位置预览，点选画面设置素材图层左上角": "Placement preview. Click to set the top-left corner of the asset layer.",
    "图层宽度（px）": "Layer width (px)",
    "保存合成样本": "Save composite",
    "选择透明 PNG 素材后，可点击画面设置位置。": "Choose a transparent PNG, then click the image to place it.",
    "填写类别和位置指令后，查看素材放置预览。": "Enter a category and a placement instruction to preview the asset.",
    "请调整位置和宽度，将整个素材图层放在画面内。": "Adjust the position and width to fit the entire asset layer inside the image.",
    "每张图片最多 1600 万像素。": "Each image can contain up to 16 megapixels.",
    "此素材比例无法放入当前截图。": "The asset cannot fit in this screenshot at its original aspect ratio.",
    "请检查所选图片。": "Check the selected images.",
    "图片无法读取。": "Could not read the image.",

    // Person layout planner, frozen layouts and rendering.
    "生成前的人物布局": "Planned person positions",
    "像素校验通过": "Pixel verification passed",
    "查看冻结布局与标注": "View frozen layout and annotations",
    "已冻结布局": "Frozen layouts",
    "选择已保存的布局…": "Choose a saved layout…",
    "输入画面": "Input image",
    "背景截图": "Background screenshot",
    "输入画面，拖动以画出人物目标框": "Input image. Drag to draw a bounding box for each person.",
    "在图上拖动，画出每个人物的边界。": "Drag on the image to outline each person.",
    "在指定位置添加人物，匹配场景的光照与透视。": "Add people at the marked positions, matching the scene’s lighting and perspective.",
    "让 Gemini 建议位置": "Suggest positions with Gemini",
    "请先配置 Gemini API Key。": "Configure a Gemini API key first.",
    "建议人数": "Number of people",
    "根据输入画面建议位置": "Suggest positions from the image",
    "使用空白布局开始。模型返回后可调整每个框。": "Start with an empty layout. You can adjust each suggested box.",
    "＋ 输入坐标": "+ Enter coordinates",
    "最多 6 人，人物框可相邻。以原始像素填写 [左，上，右，下)，右边和下边不包含在框内。": "Add up to 6 people. Boxes can share an edge. Enter original pixel coordinates as [left, top, right, bottom), excluding the right and bottom edges.",
    "冻结布局并查看标注": "Freeze layout and view annotations",
    "编辑前原图": "Original image",
    "编辑后成图": "Edited image",
    "上传截图": "Uploaded screenshot",
    "冻结布局预览": "Frozen layout preview",
    "在原始背景上绘制的生成前人物目标框": "Planned person boxes over the original background",
    "下载布局 JSON": "Download layout JSON",
    "下载标框图": "Download annotated image",
    "布局链接": "Layout link",
    "布局与来源标识": "Layout and source identifiers",
    "布局 SHA-256": "Layout SHA-256",
    "输入 SHA-256": "Input SHA-256",
    "下载输入画面": "Download input image",
    "生成前标注": "Planned annotations",
    "编辑副本": "Edit a copy",
    "人物素材来源": "Person asset source",
    "本地透明 PNG": "Local transparent PNGs",
    "Gemini 生成人物素材图": "Generate a character sheet with Gemini",
    "（未配置）": "(not configured)",
    "Gemini 生成人物素材图（未配置）": "Generate a character sheet with Gemini (not configured)",
    "使用已保存的素材图，或调用一次图像模型生成所有人物的透明素材，再按冻结框合成。": "Use a saved asset sheet, or make one image model call to generate transparent assets for everyone. The editor places them in the frozen boxes.",
    "按冻结布局生成": "Render frozen layout",
    "重新请求一张人物素材图（额外调用模型）": "Request a new asset sheet (one extra model call)",
    "请先选择输入画面。": "Choose an input image first.",
    "暂时无法读取已保存的布局": "Could not load saved layouts",
    "请填写编辑指令。": "Enter an edit instruction.",
    "左 X₁": "Left X₁",
    "上 Y₁": "Top Y₁",
    "右 X₂": "Right X₂",
    "下 Y₂": "Bottom Y₂",
    "移除": "Remove",
    "人物外观（可选）": "Appearance (optional)",
    "服饰、姿态或朝向": "Clothing, pose or facing direction",
    "正在载入画面…": "Loading image…",
    "请选择背景截图。": "Choose a background screenshot.",
    "图片最多 1600 万像素。": "The image can contain up to 16 megapixels.",
    "无法显示输入画面。": "Could not display the input image.",
    "每个布局最多可放置六个人物。": "Each layout can contain up to six people.",
    "Gemini 正在查看输入画面…": "Gemini is analyzing the image…",
    "建议坐标与当前输入尺寸不匹配。": "The suggested coordinates do not match the current image dimensions.",
    "正在保存生成前布局…": "Saving the planned layout…",
    "在本地重新解析已保存的素材图": "Reprocess saved asset sheet locally",
    "正在按冻结布局渲染并校验像素…": "Rendering the frozen layout and checking pixels…",
    "正在请求新的素材图并渲染…": "Requesting a new asset sheet and rendering…",
    "每个人物都需要带透明背景的 PNG 素材。": "Each person needs a PNG asset with a transparent background.",
    "成图与冻结布局已保存": "Edited image and frozen layout saved",
    "正在读取冻结布局…": "Loading frozen layout…",

    // Image import, paired experiments and pixel validation.
    "请从动画中导出需要编辑的单帧图片。": "Export a single frame from the animation to edit.",
    "无法读取输入图片，请使用有效的 PNG、JPEG 或 WebP 截图。": "Could not read the image. Choose a valid PNG, JPEG or WebP screenshot.",
    "期望单帧图片。": "Choose a single-frame image.",
    "编辑结果无法解码为有效的单帧图片。": "The edited result could not be decoded as a single-frame image.",
    "未知的冻结对照。": "Unknown fixed-parameter comparison.",
    "两次实验的输入指纹不同。": "The two runs have different input fingerprints.",
    "配对实验的案例或参考版本不一致。": "The paired experiments use different samples or reference versions.",
    "血条编辑只接受单帧截图。": "Choose a single-frame screenshot to edit a health bar.",
    "自动查找最多支持 1600 万像素，请裁剪画面或提供完整框。": "Automatic detection supports up to 16 megapixels. Crop the image or supply the full bounding box.",
    "无法解码血条截图。": "Could not decode the bar screenshot.",
    "血条边界框需要四个整数。": "The bar box needs four integer coordinates.",
    "血条边界框为空或超出成图。": "The bar box is empty or extends beyond the edited image.",
    "无法识别完整血条。支持工作台纯色血条和赛道能量条，请核对完整外框。": "Could not recognize a complete bar. Check its outer box. Supported styles include the workspace’s solid-color health bar and the racing energy bar.",
    "完整血条的外框与像素不一致，请核对边界框。": "The full bar outline differs from the image pixels. Check its bounding box.",
    "槽内存在遮挡、文字或非连续填充，无法可靠读取血量。": "An obstruction, text or a gap in the fill prevents a reliable health reading.",
    "血量必须是 0 至 100 的整数百分比。": "Enter a whole-number health percentage from 0 to 100.",
    "候选纹理过多，无法完整自动查找，请手动选择已有对象或框定血条。": "Too many textures match for a complete automatic search. Select an existing object or draw a box around the bar.",
    "成图与原图的显示尺寸不一致。": "The original and edited images have different display dimensions.",
    "成图血条样式、槽位置或填充像素与指令不一致。": "The edited bar’s style, slot position or filled pixels differ from the instruction.",
    "成图的填充槽以外出现了像素变化。": "Pixels changed outside the bar’s fill slot.",
    "请使用 0% 至 100% 的整数百分比。": "Use a whole-number percentage from 0% to 100%.",
    "数值须在 0% 至 100% 之间。": "The value must be between 0% and 100%.",
    "对象 ID 和百分比数字中间不能有空格。": "Keep object IDs and percentage values free of internal spaces.",
    "请输入单一的数值修改，例如「把选中角色的血量改为65%」或「把能量条设为30%」。": "Enter one change, such as “Set the selected character's health to 65%” or “Set energy to 30%”.",
    "当前标注包含重复的对象 ID。": "The current annotations contain duplicate object IDs.",
    "所选对象不在当前成图标注中。": "The selected object is missing from the current image annotations.",
    "画面中没有可核验的对应血条或能量条。": "The image has no matching health or energy bar that can be verified.",
    "请先选择所属对象或已关联的血条。": "Select the owner or its linked bar first.",
    "无法唯一识别指令中的对象，请使用已有对象 ID 或选择对象后修改。": "The instruction matches more than one object or no object. Select a target or enter its object ID.",
    "请先选择要修改的对象。": "Select the object to edit.",
    "没有符合指令的已标注血条或能量条，请核对资源类型与所属对象。": "No annotated health or energy bar matches. Check the bar type and owner.",
    "有多个候选条，请选择具体的条或填写其对象 ID。": "Several bars match. Select one or enter its object ID.",
    "现有血条的归属引用无效。": "The bar’s owner reference is invalid.",
    "当前血条的最大血量无效。": "The health bar has an invalid maximum value.",
    "当前资源条的最大值无效。": "The resource bar has an invalid maximum value.",
    "请选择当前成图或上传一张截图。": "Select the current edited image or upload a screenshot.",
    "源成图与记录的摘要不一致。": "The source image hash differs from the recorded hash.",
    "当前成图或标注已变更，请重新打开案例。": "The edited image or its annotations changed. Reopen the sample.",
    "模型计划与指令中的资源类型或百分比不一致，已停止编辑。": "Editing stopped because the model’s bar type or percentage differs from the instruction.",
    "指令中的原数值与源图可见填充不符。": "The starting value in the instruction differs from the fill in the source image.",
    "指令的升降方向与源图当前的可见血量不一致。": "The requested increase or decrease conflicts with the health shown in the source image.",
    "请选择已完成的本地血条意图编辑。": "Select a completed local bar edit.",
    "已保存的图像或掩膜与摘要不一致。": "A saved image or mask differs from its recorded hash.",
    "当前标注与已执行的对象或归属不一致。": "The annotations differ from the object or owner used in this edit.",
    "原验证记录与当前边界框或成图不一致。": "The recorded verification differs from the current box or edited image.",
    "允许编辑区域与成图的完整填充槽不一致。": "The allowed edit region differs from the bar’s full fill slot.",
    "当前标注中缺少所属对象。": "The owner is missing from the current annotations.",
    "标注的填充宽度与成图不一致。": "The annotated fill width differs from the edited image.",
    "标注数值与已执行的目标不一致。": "The annotated value differs from the value applied in the edit.",
    "Gemini 未返回有效且完整的编辑计划。": "Gemini returned an invalid or incomplete edit plan.",
    "Gemini 无法识别该指令对应的血条或能量条。": "Gemini could not identify the health or energy bar in this instruction.",
    "请选择已配置的 Gemini 规划模型。": "Select the configured Gemini planner model.",
    "请选择已配置的 Gemini 图像模型。": "Select the configured Gemini image model.",

    // Asset decoding and placement errors.
    "可输入「把上传的车辆素材放在右侧」或「将素材放到左上角」。": "Try “Place the uploaded vehicle on the right” or “Place the asset in the top left”.",
    "位置指令中的素材类别与所填对象类别不一致。": "The asset in the instruction does not match the object category.",
    "请选择一个明确位置，例如右侧、上方、中央或左上角。": "Choose a specific position such as right, top, center or top left.",
    "画布和素材尺寸必须为有效显示像素。": "Enter valid canvas and asset dimensions in display pixels.",
    "图层宽度须为不超过画布宽度的正整数。": "Enter a positive whole-number layer width within the canvas width.",
    "等比缩放后的完整素材超出画布，请调整宽度。": "The scaled asset extends beyond the canvas. Adjust its width.",
    "素材已占满该方向，无法体现指令位置，请缩小宽度或改为居中。": "The asset fills the canvas in that direction. Reduce its width or place it in the center.",
    "素材需要透明 PNG。": "Choose a transparent PNG asset.",
    "素材最多 8 MiB。": "Assets can be up to 8 MiB.",
    "素材数据无法解码。": "Could not decode the asset data.",
    "素材最多 1600 万像素。": "Assets can contain up to 16 megapixels.",
    "请从动画中导出单帧 PNG 素材。": "Export a single PNG frame from the animation.",
    "素材文件无法解码为 PNG。": "Could not decode the asset as a PNG.",
    "素材需要包含透明或半透明像素。": "The asset needs transparent or translucent pixels.",
    "素材完全透明。": "The asset is completely transparent.",
    "请选择坐标或位置指令。": "Choose coordinates or a placement instruction.",
    "坐标与位置指令不能同时使用。": "Use one placement method at a time.",
    "图层宽度须为正整数。": "Enter a positive whole-number layer width.",
    "位置须为非负整数。": "Enter whole-number coordinates of zero or greater.",
    "素材的完整图层必须位于画面内，请调整位置或宽度。": "The whole asset layer must fit inside the image. Adjust its position or width.",
    "缩放后素材完全透明，请增大宽度。": "The scaled asset is completely transparent. Increase its width.",
    "素材与背景合成后没有可见变化。": "Placing the asset on this background produces no visible change.",

    // Layout validation and model-generated asset sheets.
    "此布局正在生成，请稍后查看。": "This layout is being rendered. Check again shortly.",
    "复用上传底图时只需提供对应的布局和摘要。": "To reuse an uploaded background, supply its layout and hash.",
    "保存的上传底图与布局不一致。": "The saved background does not match the layout.",
    "底图已变化，请重新核对布局。": "The background changed. Check the layout again.",
    "底图过大。": "The background image is too large.",
    "布局需要 1 至 6 个独立人物。": "A layout needs 1 to 6 separate people.",
    "当前严格布局支持 people 类别。": "Use the people category for this layout.",
    "实例 ID 必须唯一，使用字母、数字、下划线或连字符。": "Give each instance a unique ID using letters, numbers, underscores or hyphens.",
    "每个人物框需要四个整数像素坐标。": "Each person box needs four integer pixel coordinates.",
    "人物描述最多 500 个字符。": "Person descriptions can contain up to 500 characters.",
    "新人物 ID 与底图已标注对象重复，请使用新的实例 ID。": "A person ID is already used by an object in the background. Choose a new instance ID.",
    "布局 ID 无效。": "Invalid layout ID.",
    "冻结布局的摘要校验失败。": "The frozen layout failed its hash check.",
    "请指定 1 至 6 个人物。": "Specify 1 to 6 people.",
    "模型未给出完整且互不重叠的布局，请重试或手动框选。": "The model returned an incomplete layout or overlapping boxes. Retry or draw the boxes manually.",
    "执行需要与当前冻结布局一致的 plan_sha256。": "The submitted plan_sha256 must match the current frozen layout.",
    "底图快照与冻结布局不一致。": "The saved background differs from the frozen layout.",
    "重新请求人物素材图仅适用于 Gemini，且需要布尔值。": "Requesting a new asset sheet requires the Gemini provider and a Boolean value.",
    "请为布局中的每个人物提供一份透明 PNG 素材。": "Choose a transparent PNG asset for each person in the layout.",
    "人物素材须为透明 PNG。": "Person assets must be transparent PNGs.",
    "生成外观时无需同时提交自备素材。": "Omit local assets when generating character appearances.",
    "请选择 assets 或 gemini 作为人物外观来源。": "Select assets or gemini as the character asset source.",
    "已有成图或其底图与保存记录不一致。": "The existing output or its background differs from the saved record.",
    "保存的人物素材校验失败。": "The saved person assets failed verification.",
    "Gemini 外观生成需要配置 Gemini API Key。": "Configure a Gemini API key to generate character assets.",
    "人物外观未覆盖冻结布局中的全部 ID。": "Some IDs in the frozen layout are missing person assets.",
    "成图几何与冻结布局未通过一致性检查。": "The edited image geometry differs from the frozen layout.",
    "布局的画布尺寸与原图的显示尺寸不符。": "The layout canvas dimensions differ from the original image.",
    "布局中至少需要一个人物框。": "Add at least one person box to the layout.",
    "布局只接受 people 类别的人物框。": "All person boxes must use the people category.",
    "每个人物框需要唯一的实例 ID。": "Each person box needs a unique instance ID.",
    "素材的实例 ID 必须与布局中的人物一一对应。": "Give each person one asset with the same instance ID.",
    "预定布局框以外出现了像素变化。": "Pixels changed outside the planned layout boxes.",
    "素材图缺少透明背景，四边也未呈现指定的纯品红抠像底色。": "The asset sheet needs a transparent background or solid magenta along all four edges.",
    "素材图四边颜色不一致，无法验证纯品红抠像背景。": "The sheet’s four edges have different colors, so the magenta key background could not be verified.",
    "素材图缺少足够连续的品红背景，无法分离人物。": "There is too little continuous magenta background to isolate the people.",
    "人物素材需要 1 至 6 个独立实例 ID。": "Person assets need 1 to 6 distinct instance IDs.",
    "人物素材图需要 1600 万像素以内的单帧 PNG。": "Use a single-frame PNG asset sheet of up to 16 megapixels.",
    "人物素材图无法解码为 PNG。": "Could not decode the person asset sheet as a PNG.",
    "人物素材图缺少透明背景或清晰可见的前景。": "The asset sheet needs a transparent background and a clearly visible foreground.",
    "人物素材的底图与冻结布局的摘要不符。": "The person assets’ background differs from the frozen layout hash.",
    "底图尺寸与冻结画布不一致，或不是有效单帧。": "The background dimensions differ from the frozen canvas, or the file is not a valid single frame.",
    "冻结底图无法解码为 PNG。": "Could not decode the frozen background as a PNG.",

    // Provider and image review responses.
    "请设置 GEMINI_API_KEY 环境变量。": "Set the GEMINI_API_KEY environment variable.",
    "请指定可用的 Gemini 模型 ID。": "Enter an available Gemini model ID.",
    "请检查请求格式、模型支持的输入和凭据。": "Check the request format, supported inputs and credentials.",
    "请检查 Gemini API Key。": "Check the Gemini API key.",
    "请检查 API Key 权限与模型可用性。": "Check the API key permissions and model availability.",
    "请检查模型 ID 和该模型的访问权限。": "Check the model ID and your access to that model.",
    "请缩小输入图片后重试。": "Reduce the input image size and try again.",
    "请检查配额，稍后重试。": "Check the quota and try again later.",
    "请检查服务状态后重试。": "Check the service status and try again.",
    "未能接收完整的 Gemini 响应，请检查网络连接后重试。": "The Gemini response was interrupted. Check your connection and try again.",
    "Gemini 请求或响应的编码无效，请检查配置。": "The Gemini request or response has invalid encoding. Check the configuration.",
    "Gemini 未完成本次请求。": "Gemini did not complete the request.",
    "Gemini 响应缺少步骤列表。": "The Gemini response has no list of steps.",
    "Gemini 模型输出的内容格式无效。": "Gemini returned content in an invalid format.",
    "Gemini 未返回模型输出。": "Gemini returned no model output.",
    "Gemini 返回的图片缺少内联数据。": "The Gemini response contains no inline image data.",
    "Gemini 返回的图片数据编码无效。": "Gemini returned invalid image data encoding.",
    "Gemini 未返回编辑后的图片，请检查模型是否支持图像输出。": "Gemini returned no edited image. Check that the model supports image output.",
    "请设置 OPENAI_API_KEY 环境变量。": "Set the OPENAI_API_KEY environment variable.",
    "请指定可用的 OpenAI 图像模型 ID。": "Enter an available OpenAI image model ID.",
    "请输入编辑意图。": "Enter an edit instruction.",
    "请提供 PNG、JPEG 或 WebP 截图。": "Choose a PNG, JPEG or WebP screenshot.",
    "OpenAI 返回了无效的 JSON 响应。": "OpenAI returned an invalid JSON response.",
    "OpenAI 未返回编辑后的图片。": "OpenAI returned no edited image.",
    "OpenAI 返回的图片缺少内联数据。": "The OpenAI response contains no inline image data.",
    "OpenAI 返回的图片须为 1600 万像素以内的单帧 PNG。": "The OpenAI image must be a single-frame PNG of up to 16 megapixels.",
    "OpenAI 返回的图片无法解码为有效的 PNG。": "The image from OpenAI could not be decoded as a valid PNG.",
    "请检查输入图片、指令和模型 ID。": "Check the input image, instruction and model ID.",
    "请检查 OPENAI_API_KEY。": "Check OPENAI_API_KEY.",
    "请检查项目权限与模型可用性。": "Check the project permissions and model availability.",
    "请缩小输入图片。": "Reduce the input image size.",
    "请检查项目额度和速率限制。": "Check the project quota and rate limits.",
    "未能接收完整的 OpenAI 响应，请检查网络连接。": "The OpenAI response was interrupted. Check your network connection.",
    "OpenAI 请求编码无效，请检查配置。": "The OpenAI request has invalid encoding. Check the configuration.",
    "OpenAI 响应超过大小上限。": "The OpenAI response exceeds the size limit.",
    "审查标注必须是对象。": "Each review annotation must be an object.",
    "审查标注缺少对象 ID 或类别。": "A review annotation is missing an object ID or category.",
    "审查标注的对象 ID 重复。": "The review annotations contain duplicate object IDs.",
    "审查标注的 owner_id 无效。": "A review annotation has an invalid owner_id.",
    "审查标注的框应包含四个归一化整数。": "Each review box needs four normalized integer coordinates.",
    "审查标注的框超出最终图像或面积为零。": "A review box extends beyond the image or has zero area.",
    "审查标注的属性无效。": "A review annotation has invalid attributes.",
    "审查标注的文本属性无效。": "A review annotation has an invalid text attribute.",
    "审查标注的血量百分比无效。": "A review annotation has an invalid health percentage.",
    "审查标注包含未知字段。": "A review annotation contains unknown fields.",
    "审查标注的对象关联存在循环或引用了未知对象。": "An object link in the review annotations forms a cycle or references an unknown object.",
    "VLM 未返回文本审查结果。": "The vision-language model returned no review text.",
    "VLM 返回了无效的审查 JSON。": "The vision-language model returned invalid review JSON.",
    "VLM 审查报告的字段不完整或未知。": "The model review contains missing or unknown fields.",
    "VLM 审查报告的检查项或判定无效。": "The model review contains invalid checks or verdicts.",
    "VLM 审查报告缺少可读的判定依据。": "The model review has no readable explanation for its verdict.",
    "VLM 审查报告的 annotations 应为数组。": "The annotations field of the model review must be an array.",
  };

  const patterns = [
    [/^队列第 (\d+) 行$/u, "Roster row $1"],
    [/^(.{1,900}。)再次提交会发起新的模型调用。$/u, (_, reason) => FrameI18n.t(reason) + " Submitting again will start a new model call."],
    [/^(.{1,512}) · 区域移除$/u, (_, title) => FrameI18n.t(title) + " · Object removal"],
    [/^(.{1,512}) · 还原新增对象$/u, (_, title) => FrameI18n.t(title) + " · Insertion removed"],
    [/^移除新增的 ([\w-]{1,64})，还原添加前的画面。$/u, "Remove the inserted $1 and restore the previous frame."],
    [/^移除 指定区域 并修复背景。$/u, "Remove the selected region and inpaint its background."],
    [/^移除 (.{1,128}) 并修复背景。$/u, "Remove $1 and inpaint its background."],
    // Experiment summaries use the strategy and split names from the main catalog.
    [/^本次评测 (\d+) 组图像对。$/u, (_, count) => count + (count === "1" ? " image pair" : " image pairs") + " in this evaluation."],
    [/^(v1-v2|v2-v3) · (连通区域定位|双阈值连通区域) → (双阈值连通区域|完整实例区域)$/u,
      (_, pair, first, second) => pair + " · " + FrameI18n.t(first) + " → " + FrameI18n.t(second)],
    [/^含目标样本 F1 为 (—|\d+(?:\.\d+)?%) → (—|\d+(?:\.\d+)?%)。(?:空目标样本中，(双阈值连通区域|完整实例区域)有 (\d+) \/ (\d+) 组出现误报。)?$/u,
      (_, first, second, strategy, falseAlarms, negatives) => {
        const f1 = "F1 on samples with targets: " + first + " → " + second + ".";
        return strategy ? f1 + " " + FrameI18n.t(strategy) + " reported false positives on " + falseAlarms + " of " + negatives + " samples without targets." : f1;
      }],
    [/^(测试集|开发集|全部|未分组) · (\d+) 组有参考 · ([^\r\n·]{1,64})$/u,
      (_, split, count, date) => FrameI18n.t(split) + " · " + count + " with references · " + date],
    [/^正在等待 ([\w./:+-]{1,160}) 返回编辑结果…$/u, "Waiting for $1 to return the edited image…"],
    [/^(\d+) × (\d+) 像素 · 点击预览设置血条左上角。$/u, "$1 × $2 px · Click to place the top-left corner of the health bar."],
    [/^调整第 (\d+) 个框$/u, "Adjust box $1"],
    [/^删除第 (\d+) 个框$/u, "Delete box $1"],
    [/^成图已保存。人物检测失败，可在此重试。([\s\S]{0,2048})$/u,
      (_, detail) => "Image saved. People detection failed. You can retry here." + (detail ? " " + FrameI18n.t(detail) : "")],

    // Keep user-provided categories, object identifiers and case titles intact.
    [/^所属对象 · ([^\r\n]{1,80}) · ([^\r\n]{1,160})$/u, "Owner · $1 · $2"],
    [/^(血条|能量条) · ([^\r\n]{1,160})$/u, (_, kind, id) => labels[kind] + " · " + id],
    [/^成图局部 · ([^\r\n]{1,160})$/u, "Image detail · $1"],
    [/^(\d+) \/ (\d+) 列$/u, "$1 / $2 columns"],
    [/^(血量|能量|数值) → (—|\d+(?:\.\d+)?%)$/u, (_, kind, value) => labels[kind] + " → " + value],
    [/^图层左上角 \((\d+), (\d+)\) · (\d+) × (\d+) 像素。边缘留白最多为画布的 5%。$/u, "Layer origin ($1, $2) · $3 × $4 px. Edge margins are at most 5% of the canvas."],
    [/^(\d+) × (\d+) 像素 · 点击画面设置素材图层左上角。$/u, "$1 × $2 px · Click to place the top-left corner of the asset layer."],
    [/^在 \((\d+), (\d+)\) 放置宽 (\d+) 像素的 ([^\r\n]{1,80}) 素材。$/u, "Place the $4 asset at ($1, $2) with a width of $3 px."],
    [/^在 \((\d+), (\d+)\) 添加 (\d+)% 血条。$/u, "Add a $3% health bar at ($1, $2)."],

    [/^像素校验通过 · 框外改变 (\d+) 像素$/u, "Pixel verification passed · Pixels changed outside the boxes: $1"],
    [/^(编辑前原图|编辑后成图|上传截图|输入画面) · ([^\r\n]{1,240})$/u, (_, frame, title) => labels[frame] + " · " + title],
    [/^上传截图 · ([\s\S]{0,2000}) · ([0-9a-f]{8})$/u, (_, instruction, id) => labels["上传截图"] + " · " + instruction + " · " + id],
    [/^([0-6]) 个人物$/u, (_, count) => count + (count === "1" ? " person" : " people")],
    [/^人物目标框 · ([0-6]) 人$/u, "Person boxes · $1"],
    [/^([\w-]{1,48}) · 透明 PNG$/u, "$1 · Transparent PNG"],
    [/^移除 ([\w-]{1,48})$/u, "Remove $1"],
    [/^请为 ([\w-]{1,48}) 填写画面范围内的四个整数，左小于右，上小于下。$/u, "Enter four integer coordinates within the image for $1. Left must be less than right, and top less than bottom."],
    [/^([\w-]{1,48}) 与其他人物框重叠，请调整边界。$/u, "$1 overlaps another person box. Adjust its edges."],
    [/^([\w-]{1,48}) 的目标框越界或面积为零。$/u, "The target box for $1 extends beyond the image or has zero area."],
    [/^([\w-]{1,48}) 与 ([\w-]{1,48}) 重叠，请分开人物框。$/u, "$1 overlaps $2. Separate the two boxes."],
    [/^([\w-]{1,48}) 的布局框必须是四个整数像素坐标。$/u, "The layout box for $1 needs four integer pixel coordinates."],
    [/^([\w-]{1,48}) 的布局框超出画布或为空。$/u, "The layout box for $1 is empty or extends beyond the canvas."],
    [/^([\w-]{1,48}) 与其他人物框重叠。$/u, "$1 overlaps another person box."],
    [/^([\w-]{1,48}) 需要包含透明背景和可见前景的 PNG 素材。$/u, "The PNG for $1 needs a transparent background and a visible foreground."],
    [/^([\w-]{1,48}) 的素材前景过小，无法辨认人物轮廓。$/u, "The foreground of $1 is too small to identify a person."],
    [/^([\w-]{1,48}) 合成后没有可见变化。$/u, "Compositing $1 produced no visible change."],
    [/^([\w-]{1,48}) 的成图可见范围与预先确定的布局框不一致。$/u, "The visible extent of $1 differs from its planned box."],
    [/^([\w-]{1,48}) 的透明区域出现了背景变化。$/u, "The background changed in the transparent region of $1."],
    [/^素材图分出了 (\d+) 个前景，冻结布局需要 (\d+) 个分离的人物。$/u, "The asset sheet contains $1 foreground regions. The frozen layout needs $2 separate people."],
    [/^([\w-]{1,48}) 的前景触及素材图边缘，无法确认人物完整。$/u, "$1 touches the edge of the sheet. The full figure could not be verified."],
    [/^([\w-]{1,48}) 的素材中含上下分离的前景。$/u, "The foreground of $1 splits into separate upper and lower parts."],
    [/^([\w-]{1,48}) 的透明轮廓过小、过淡或为整块矩形，无法作为人物素材。$/u, "The outline of $1 is too small, too faint or a solid rectangle. Choose a recognizable person asset."],
    [/^(原图|[\w-]{1,48})缺少图片数据。$/u, (_, id) => (id === "原图" ? "The original image" : id) + " has no image data."],
    [/^(原图|[\w-]{1,48})必须是 1600 万像素以内的单帧图片。$/u, (_, id) => (id === "原图" ? "The original image" : id) + " must be a single frame of up to 16 megapixels."],
    [/^(原图|[\w-]{1,48})图片无法解码。$/u, (_, id) => "Could not decode " + (id === "原图" ? "the original image" : id) + "."],
    [/^([^\r\n]{1,512}) 素材图已保存，可本地重新解析、换用透明 PNG，或显式请求新素材。$/u,
      (_, detail) => FrameI18n.t(detail) + " The asset sheet was saved. Reprocess it locally, choose transparent PNGs or request a new sheet."],
    [/^([^\r\n]{1,512}) 素材图已保存，可调整外观素材后继续使用此布局。$/u,
      (_, detail) => FrameI18n.t(detail) + " The asset sheet was saved. Adjust the assets and render this layout again."],
    [/^API 请求失败（HTTP (\d{3})），请检查地址、密钥和模型权限。$/u,
      (_, code) => "API request failed (HTTP " + code + "). Check the base URL, API key and model access."],
    [/^(OpenAI|Gemini) 请求失败（HTTP (\d{3})(?:，([\w /-]{1,100}))?）。([^\r\n]{1,240})$/u,
      (_, provider, code, flags, hint) => provider + " request failed (HTTP " + code + (flags ? ", " + flags : "") + ")." + (hint ? " " + FrameI18n.t(hint) : "")],
  ];

  FrameI18n.add(labels, patterns);
})();
;
/* Local exports for one saved edited frame. No DOM, network or download side effects.
 * FrameExport.inspect(caseRecord) -> {status, count, reason}
 * FrameExport.classes(packCases) -> category names in stable, zero-based YOLO order
 * await FrameExport.build({format, caseRecord, packCases, packId, image}) -> {blob, filename}
 * image is the Blob from after_url. format is "yolo", "coco" or "framelab".
 */
(() => {
  "use strict";
  const enc = new TextEncoder();
  const candidateSources = new Set(["vlm_estimate", "model_detection"]);
  const legacyHudComponents = new Set(["minimap", "compass", "crosshair", "health_bar", "squad_roster", "heat_indicator", "nitro_gauge"]);
  const portableId = /^[A-Za-z0-9_-]{1,128}$/;
  const textField = value => typeof value === "string" && value.trim() === value &&
    value.length > 0 && !/[\u0000-\u001f\u007f\u0085\u2028\u2029]/u.test(value);
  const invalid = reason => ({status: "invalid", count: 0, reason});
  const unlabeled = reason => ({status: "unlabeled", count: 0, reason});

  function isReferenceBox(c, obj) {
    if (!obj || (c.has_object_reference ?? c.ground_truth) !== true ||
        [c.annotation_source, obj.source, obj.bbox_source].some(source => candidateSources.has(source))) return false;
    return !Array.isArray(c.reference_object_ids) || c.reference_object_ids.includes(obj.id);
  }

  function validBox(box, c) {
    return Array.isArray(box) && box.length === 4 && box.every(Number.isSafeInteger) &&
      box[0] >= 0 && box[0] < box[2] && box[2] <= c.width &&
      box[1] >= 0 && box[1] < box[3] && box[3] <= c.height;
  }

  function inspect(c) {
    if (typeof c?.id !== "string" || !portableId.test(c.id)) return invalid("样本 ID 无效。");
    if (![c.width, c.height].every(n => Number.isSafeInteger(n) && n > 0))
      return invalid("成图尺寸无效。");
    const reference = c.has_object_reference === undefined ? c.ground_truth : c.has_object_reference;
    if (candidateSources.has(c.annotation_source)) return unlabeled("请先复核并保存候选框。");
    if (reference !== true) return unlabeled("请先保存此成图的参考标注。");
    if (!Array.isArray(c.objects)) return invalid("参考对象列表无效。");

    const ids = new Set();
    for (const obj of c.objects) {
      if (!textField(obj?.id) || ids.has(obj.id)) return invalid("对象 ID 缺失或重复。");
      if (!textField(obj.category)) return invalid("对象类别无效。");
      if (!isReferenceBox(c, obj))
        return unlabeled("请先复核并保存候选框。");
      if (!validBox(obj.bbox_xyxy, c))
        return invalid("参考框越界或面积无效。");
      ids.add(obj.id);
    }
    if ((c.target_ids !== undefined && (!Array.isArray(c.target_ids) ||
        new Set(c.target_ids).size !== c.target_ids.length || c.target_ids.some(id => !ids.has(id)))) ||
        c.objects.some(obj => obj.owner_id != null && (obj.id === obj.owner_id || !ids.has(obj.owner_id))))
      return invalid("对象关联或编辑目标 ID 无效。");
    return {status: ids.size ? "labeled" : "empty", count: ids.size, reason: ""};
  }

  function classes(packCases) {
    if (!Array.isArray(packCases)) throw new Error("数据包类别表无效。");
    const names = new Set();
    for (const row of packCases) {
      if (inspect(row).status === "labeled") {
        for (const obj of row.objects) names.add(obj.category);
      }
    }
    // Default string order is independent of the browser locale and the pack's row order.
    return [...names].sort();
  }

  const json = value => JSON.stringify(value, null, 2) + "\n";

  function candidateFile(c) {
    const objects = Array.isArray(c?.objects) ? c.objects.filter(o => !isReferenceBox(c, o)) : [];
    if (!objects.length || typeof c.id !== "string" || !portableId.test(c.id) ||
        !/^[a-f0-9]{64}$/.test(c.after_sha256) || ![c.width, c.height].every(n => Number.isSafeInteger(n) && n > 0) ||
        objects.some(o => !textField(o?.id) || !textField(o.category) || !validBox(o.bbox_xyxy, c)) ||
        new Set(objects.map(o => o.id)).size !== objects.length)
      throw new Error("没有可下载的有效候选框。");
    const report = {schema_version: 1, case_id: c.id, frame: "after", image_sha256: c.after_sha256,
      image_size: [c.width, c.height], coordinate_system: "absolute_pixels_xyxy_half_open",
      status: "unreviewed_candidates", annotation_source: c.annotation_source || null, objects};
    return {blob: new Blob([json(report)], {type: "application/json"}), filename: c.id + "-candidates.json"};
  }

  function hudReport(c) {
    const report = c?.hud_readings;
    if (!report || report.case_id !== c.id || !portableId.test(c.id) ||
        !/^[a-f0-9]{64}$/.test(c.after_sha256) || report.image_sha256 !== c.after_sha256 ||
        report.image_size?.[0] !== c.width || report.image_size?.[1] !== c.height ||
        !Array.isArray(report.fields)) return null;
    if (report.screen_type != null && !textField(report.screen_type)) return null;
    if (report.regions != null && (!Array.isArray(report.regions) || report.regions.some(region =>
      !textField(region?.id) || (region.bbox_xyxy != null && !validBox(region.bbox_xyxy, c))))) return null;
    const valid = report.fields.every(field => {
      if (!textField(field?.key) || [field.bbox_xyxy, field.context_bbox_xyxy, field.bbox_evidence?.caption_bbox_xyxy]
        .some(box => box != null && !validBox(box, c))) return false;
      if (field.status !== "observed")
        return (field.status === "unreadable" || field.status === "not_visible") && field.value === null;
      switch (field.field_type) {
        case "component": return field.value === true;
        case "text": case "native_text": return textField(field.value);
        case "number": case "timer": case "ratio": return Number.isFinite(field.value);
        default: return legacyHudComponents.has(field.key) ? field.value === true :
          Number.isFinite(field.value) || textField(field.value);
      }
    });
    return valid ? report : null;
  }

  function hudFile(c) {
    const report = hudReport(c);
    if (!report) throw new Error("HUD 读数与当前成图不匹配，请重新读取。");
    return {blob: new Blob([json(report)], {type: "application/json"}), filename: c.id + "-hud.json"};
  }

  function yoloLines(c, classIds) {
    return c.objects.map(obj => {
      const [x1, y1, x2, y2] = obj.bbox_xyxy;
      const coords = [
        (x1 + x2) / (2 * c.width), (y1 + y2) / (2 * c.height),
        (x2 - x1) / c.width, (y2 - y1) / c.height,
      ];
      return [classIds.get(obj.category), ...coords.map(n => n.toFixed(10))].join(" ") + "\n";
    }).join("");
  }

  function coco(c, fileName, names, classIds) {
    const img = {id: 1, file_name: fileName, width: c.width, height: c.height};
    const licenses = [];
    if (c.license) {
      licenses.push({id: 1, name: c.license, url: c.license_url || ""});
      img.license = 1;
    }
    return {
      info: {description: "RAZERImageLab saved reference objects"},
      licenses, images: [img],
      categories: names.map((name, i) => ({id: i + 1, name, supercategory: ""})),
      annotations: c.objects.map((obj, i) => {
        const [x, y, right, bottom] = obj.bbox_xyxy;
        const width = right - x, height = bottom - y;
        return {
          id: i + 1, image_id: img.id, category_id: classIds.get(obj.category) + 1,
          bbox: [x, y, width, height], area: width * height, iscrowd: 0, framelab_id: obj.id,
        };
      }),
    };
  }

  function imageType(raw) {
    if (raw[0] === 0xff && raw[1] === 0xd8 && raw[2] === 0xff)
      return {extension: "jpg", mime: "image/jpeg"};
    if ([137, 80, 78, 71, 13, 10, 26, 10].every((b, i) => raw[i] === b))
      return {extension: "png", mime: "image/png"};
    if (String.fromCharCode(...raw.subarray(0, 4)) === "RIFF" &&
        String.fromCharCode(...raw.subarray(8, 12)) === "WEBP")
      return {extension: "webp", mime: "image/webp"};
    throw new Error("成图需要是有效的 PNG、JPEG 或 WebP。");
  }

  async function imageSize(blob) {
    try {
      if (typeof createImageBitmap === "function") {
        const bitmap = await createImageBitmap(blob, {imageOrientation: "from-image"});
        try { return [bitmap.width, bitmap.height]; } finally { bitmap.close(); }
      }
      const url = URL.createObjectURL(blob);
      try {
        const img = new Image();
        img.src = url;
        await img.decode();
        return [img.naturalWidth, img.naturalHeight];
      } finally { URL.revokeObjectURL(url); }
    } catch {
      throw new Error("成图需要是有效的 PNG、JPEG 或 WebP。");
    }
  }

  // A stored ZIP needs no compression dependency. The compressed media bytes stay unchanged.
  const crcTable = Uint32Array.from({length: 256}, (_, n) => {
    for (let bit = 0; bit < 8; bit++) n = (n >>> 1) ^ ((n & 1) ? 0xedb88320 : 0);
    return n >>> 0;
  });

  function zip(files) {
    const parts = [], directory = [];
    let offset = 0, dirSize = 0;
    for (const [path, value] of files) {
      const name = enc.encode(path);
      const bytes = typeof value === "string" ? enc.encode(value) : value;
      let crc = 0xffffffff;
      for (let i = 0; i < bytes.length; i++) crc = crcTable[(crc ^ bytes[i]) & 255] ^ (crc >>> 8);

      const local = new DataView(new ArrayBuffer(30));
      local.setUint32(0, 0x04034b50, true);
      local.setUint16(4, 20, true);      // version needed
      local.setUint16(6, 0x0800, true);  // UTF-8 filenames
      local.setUint16(12, 33, true);     // 1980-01-01 in DOS format
      local.setUint32(14, ~crc, true);
      local.setUint32(18, bytes.length, true);
      local.setUint32(22, bytes.length, true);
      local.setUint16(26, name.length, true);
      parts.push(local.buffer, name, bytes);

      const central = new DataView(new ArrayBuffer(46));
      central.setUint32(0, 0x02014b50, true);
      central.setUint16(4, 20, true);
      // The local and central records share the fields from version needed through name length.
      new Uint8Array(central.buffer).set(new Uint8Array(local.buffer, 4, 24), 6);
      central.setUint32(42, offset, true);
      directory.push(central.buffer, name);
      dirSize += central.byteLength + name.length;
      offset += local.byteLength + name.length + bytes.length;
      if (offset + dirSize + 22 >= 0xffffffff) throw new Error("导出文件过大。");
    }
    const end = new DataView(new ArrayBuffer(22));
    end.setUint32(0, 0x06054b50, true);
    end.setUint16(8, files.length, true);
    end.setUint16(10, files.length, true);
    end.setUint32(12, dirSize, true);
    end.setUint32(16, offset, true);
    return new Blob([...parts, ...directory, end.buffer], {type: "application/zip"});
  }

  // Select catalog provenance explicitly. People-detector reports, preview images and
  // pending proposals have independent review state and do not belong to this export.
  const provenanceFields = [
    "title", "instruction", "group", "split", "scene_group", "task_scope", "operation",
    "source", "source_id", "source_kind", "source_url", "source_sha256", "source_case_ids",
    "license", "license_url", "attribution", "modifications", "before_sha256",
    "annotation_source", "annotation_provenance", "label_revision", "parent_case_id", "parent_frame",
    "parent_image_sha256", "parent_label_revision", "layout_plan_id", "layout_plan_sha256",
    "layout_render_started_at", "layout_render_completed_at", "layout_verification",
    "origin_layout_plan_id", "object_policy", "object_repair_key", "object_repair",
    "semantic_review", "semantic_recheck", "fidelity_report_id",
    "generation", "generation_origin", "removal", "mask_sha256", "selection_sha256", "pixel_checks",
    "run_id", "editor_provider", "dataset_revision", "original_sha256", "coco_id", "retrieved_on",
    "turn_index", "upstream_row", "upstream_split", "upstream_asset_sha256", "upstream_asset_sizes",
  ];

  async function build({format, caseRecord: c, packCases, packId, image}) {
    if (!["yolo", "coco", "framelab"].includes(format)) throw new Error("不支持此导出格式。");
    const checked = inspect(c);
    if (checked.reason) throw new Error(checked.reason);
    const names = classes(packCases);
    const classIds = new Map(names.map((name, i) => [name, i]));
    if (!textField(packId) || c.objects.some(obj => !classIds.has(obj.category)))
      throw new Error("数据包类别表无效。");

    let raw;
    try { raw = new Uint8Array(await image.arrayBuffer()); }
    catch { throw new Error("无法读取成图，请重试。"); }
    const type = imageType(raw);
    const [width, height] = await imageSize(new Blob([raw], {type: type.mime}));
    if (width !== c.width || height !== c.height) throw new Error("成图尺寸与标注不一致，请刷新样本。");
    if (!globalThis.crypto?.subtle) throw new Error("此浏览器无法校验成图摘要。");
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", raw));
    const sha256 = [...digest].map(n => n.toString(16).padStart(2, "0")).join("");
    if (c.after_sha256 != null && String(c.after_sha256).toLowerCase() !== sha256)
      throw new Error("成图摘要与样本记录不一致，请刷新样本。");

    // Catalog IDs are ASCII path components. Prefix Windows device names even with an extension.
    const stem = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/i.test(c.id) ? "frame-" + c.id : c.id;
    const fileName = stem + "." + type.extension;
    const path = "images/" + fileName;
    const manifest = {
      application: "RAZERImageLab", schema: "framelab.frame-annotations", schema_version: 1, export_format: format,
      pack_id: packId, case_id: c.id, frame: "after",
      image: {file_name: path, width, height, sha256},
      image_size: [width, height], image_orientation: "exif_display",
      coordinate_system: "absolute_pixels_xyxy_half_open",
      annotation_scope: c.annotation_scope === "rendered_hud_text" ? c.annotation_scope : "saved_reference_objects",
      has_object_reference: true, reference_status: checked.status,
      target_ids: c.target_ids ?? c.objects.map(obj => obj.id), objects: c.objects,
      categories: names.map((name, i) => ({name, yolo_id: i, coco_id: i + 1})),
      provenance: Object.fromEntries(provenanceFields.filter(k => Object.hasOwn(c, k)).map(k => [k, c[k]])),
    };
    const hud = hudReport(c);
    if (c.hud_readings && !hud) throw new Error("HUD 读数与当前成图不匹配，请重新读取。");
    if (hud) {
      manifest.hud_readings_file = "annotations/hud.json";
      manifest.hud_readings_usage = "source_readings_requiring_review";
    }
    const files = [[path, raw], ["manifest.json", json(manifest)]];
    if (hud) files.push([manifest.hud_readings_file, json(hud)]);
    if (format === "yolo") {
      files.push(["labels/" + stem + ".txt", yoloLines(c, classIds)],
        ["classes.txt", names.map(name => name + "\n").join("")]);
    } else if (format === "coco") {
      files.push(["annotations/instances.json", json(coco(c, fileName, names, classIds))]);
    }
    const fileFormat = format === "framelab" ? "razerimagelab" : format;
    return {blob: zip(files), filename: stem + "-" + fileFormat + ".zip"};
  }

  globalThis.FrameExport = Object.freeze({inspect, classes, build, hudReport, hudFile, isReferenceBox, candidateFile});
})();
;
"use strict";

const trainingPurposes = {
  hud_ocr: ["HUD / UI 读数", "导出通过核对的文字、数值、控件归属和像素坐标。"],
  detection: ["目标检测", "导出已核对的对象框或已确认的无目标样本。"],
  segmentation: ["分割", "检查分割图与成图是否对应，以及可用的分割复核证据。"],
  depth: ["相对深度", "检查页面是否适合估计深度，以及深度图与成图是否对应。"],
  edit_pairs: ["图像编辑对", "导出编辑前后图、编辑指令及各自的标注状态。"],
};

function trainingFieldList(fields, record) {
  if (!fields.length || !record) return "";
  const marks = fields.map((f, i) => {
    const box = f.bbox_xyxy;
    if (!Array.isArray(box) || box.length !== 4 || !box.every(Number.isFinite)) return "";
    const [x, y, r, b] = box;
    return `<rect data-field-box="${i}" x="${x}" y="${y}" width="${Math.max(0, r-x)}" height="${Math.max(0, b-y)}"><title>${h(f.control || f.owner || f.key)} · ${h(f.raw_text)}</title></rect>`;
  }).join("");
  return `<div class="training-frame"><img loading="lazy" src="${h(mediaUrl(record.after_url))}" alt="对应成图上的字段位置">
    <svg viewBox="0 0 ${h(record.width)} ${h(record.height)}" preserveAspectRatio="none" aria-hidden="true">${marks}</svg></div>
    <dl class="training-fields">${fields.map((f, i) => `<div><dt><button type="button" class="text-btn" data-pick-field="${i}" aria-pressed="false" data-i18n-skip>${h(f.control || f.owner || f.key)}</button>${(f.control || f.owner) && f.key ? `<small data-i18n-skip>${h(f.key)}</small>` : ""}</dt>
      <dd data-i18n-skip><b>${h(f.raw_text ?? f.value)}</b> <code>${h((f.bbox_xyxy || []).join(", "))}</code></dd></div>`).join("")}</dl>`;
}

function trainingRow(row, record, key) {
  const url = packUrl("/?case=" + encodeURIComponent(row.case_id) + "#workspace", key);
  const labelState = {labeled: "已核对目标框", confirmed_empty: "已核对为空", unlabeled: "未标注"};
  const visual = {pass: "通过", needs_review: "需复核", unreviewed: "尚未复核", fail: "未通过", error: "复核未完成"};
  const pairPreview = row.instruction && record ? `<div class="training-pair">${[
    [record.before_url, "编辑前", row.before_object_state], [record.after_url, "编辑后", row.after_object_state]
  ].map(([src, label, state]) => `<figure><img src="${h(mediaUrl(src))}" alt="" loading="lazy">
      <figcaption><b>${label}</b><span>${h(labelState[state] || state)}</span></figcaption></figure>`).join("")}</div>
      <p class="fine" data-i18n-skip>${h(row.instruction)}</p>
      ${row.visual_status ? `<p class="training-quality"><b>画面复核</b> · <span>${h(visual[row.visual_status] || row.visual_status)}</span></p>` : ""}` : "";
  const dense = row.dense_review;
  const legend = (dense?.legend || []).filter(item => item.name && Array.isArray(item.color_rgb) &&
    item.color_rgb.length === 3 && item.color_rgb.every(v => Number.isInteger(v) && v >= 0 && v <= 255));
  const densePreview = dense && record && dense.image_sha256 === record.after_sha256 ? `
    <div class="training-dense" data-review-case="${h(row.case_id)}">
    <div class="training-pair">${[[mediaUrl(record.after_url), "成图"], [packUrl(dense.preview_url, key), "待核对感知图"]]
      .map(([src, title]) => `<figure><a href="${h(src)}" target="_blank" rel="noopener"><img src="${h(src)}" alt="${title}" loading="lazy"></a><figcaption>${title}</figcaption></figure>`).join("")}</div>
    <p class="fine">${dense.purpose === "depth" ? "对照成图，检查远近顺序和有效区域。" : "对照成图，检查类别、边界及遮挡区域。"}</p>
    ${legend.length ? `<ul class="training-legend" aria-label="分割类别">${legend.map(item => `<li><i style="background:rgb(${item.color_rgb.join(",")})" aria-hidden="true"></i><span data-i18n-skip>${h(item.name)}</span></li>`).join("")}</ul>` : ""}
    ${typeof dense.approved === "boolean" ? `<p class="fine">${dense.approved ? "此感知图已人工核对通过。" : "此感知图已标记为不通过。"}</p>` : ""}
    <div class="dense-decisions"><button type="button" class="btn secondary" data-dense-vote="yes" disabled>核对通过</button>
    <button type="button" class="btn secondary" data-dense-vote="no" disabled>记录不通过</button></div></div>` : "";
  return `<details class="training-row"><summary><span data-i18n-skip>${h(record?.title || row.case_id)}</span>
    <span class="${row.eligible ? "training-pass" : "training-skip"}">${row.eligible ? "可收录" : "未收录"}</span></summary>
    ${(row.reasons || []).map(reason => `<p class="fine">${h(reason)}</p>`).join("")}
    ${row.split ? `<p class="fine"><span>数据划分</span> <code>${h(row.split)}</code></p>` : ""}
    ${row.object_state ? `<p class="fine"><span>${h(labelState[row.object_state])}</span> · ${h(row.object_count)}</p>` : ""}
    ${pairPreview}
    ${densePreview}
    ${trainingFieldList(row.fields || [], record)}
    <a class="text-btn" href="${h(url)}" target="_blank" rel="noopener">打开对应成图 ↗</a></details>`;
}

const trainingText = (zh,en) => FrameI18n.locale === "en" ? en : zh;
function trainingSize(bytes) {
  const n = Number(bytes);
  if (!Number.isFinite(n) || n < 0) return "—";
  if (n < 1024) return n + " B";
  const unit = Math.min(3, Math.floor(Math.log(n) / Math.log(1024)));
  return (n / 1024 ** unit).toFixed(1) + " " + ["B","KiB","MiB","GiB"][unit];
}

function trainingPurposeName(id) {
  const names = {hud_ocr:"HUD / UI", detection:"Detection", segmentation:"Segmentation", depth:"Relative depth", edit_pairs:"Edit pairs"};
  return Object.hasOwn(names, id) ? trainingText(trainingPurposes[id][0],names[id]) : "—";
}

function trainingCapacity(data) {
  if (!data.registry || !data.accepted) return "";
  const t = trainingText, {counts, frozen} = data.registry;
  return `<div class="tr-plan" data-i18n-skip><div><b>${trainingSize(data.asset_bytes)}</b>
    <span>${t("分卷","Volumes")} ${data.volumes.length} · ${t("每卷素材上限","Asset limit per volume")} ${trainingSize(data.volume_limit)}</span></div>
    <div><span>${t("训练","Train")} <b>${h(counts.train)}</b>　${t("验证","Validation")} <b>${h(counts.val)}</b>　${t("测试","Test")} <b>${h(counts.test)}</b></span>
    <span>${t("沿用原分区","Previously assigned")} ${h(frozen)}</span></div></div>`;
}

function trainingDownloads(id,parts,key) {
  if (!parts?.length) return "";
  return `<div class="tr-links">${parts.map(p=>`<a download class="text-btn" title="SHA-256 · ${h(p.sha256)}"
    href="${h(packUrl("/api/training/jobs/"+id+"/"+p.number+".zip",key))}">${icon("download")}${trainingText("分卷","Part")} ${h(p.number)} · ${trainingSize(p.size)}</a>`).join("")}</div>`;
}

function trainingJobCard(job,key) {
  const t = trainingText;
  const messages = {pending:["排队中","Queued"], checking:["复查样本","Checking samples"], packing:["打包中","Packing"],
    verifying:["核验分卷","Verifying"], ready:["已校验","Verified"], stale:["请重新预检","Run preflight again"],
    failed:["导出失败","Export failed"], cancelled:["已取消","Cancelled"], cancelling:["正在取消","Cancelling"]};
  const progress = ["queued","running"].includes(job.state);
  const code = progress ? job.stage : job.state;
  const msg = messages[code] ? t(...messages[code]) : jobName(code) || t("等待资源","Waiting for resources");
  const action = progress ? "cancel" : ["failed","cancelled"].includes(job.state) ? "retry" : "";
  const version = job.state==="ready" && job.release ? " · v"+h(job.release.revision) : "";
  return `<article class="tr-job" data-i18n-skip data-state="${h(job.state)}">
    <div class="tr-top"><strong>${trainingPurposeName(job.purpose)}${version}</strong>
      <code>${h(job.id.slice(0,8))}</code><span>${msg}${job.total ? ` · ${h(job.done)}/${h(job.total)}` : ""}</span>
      ${action ? `<button class="text-btn" type="button" data-export-id="${h(job.id)}" data-export-action="${action}">${action==="cancel" ? t("取消","Cancel") : t("重试","Retry")}</button>` : ""}</div>
    ${progress && job.total ? `<progress max="${h(job.total)}" value="${h(job.done)}" aria-label="${msg}"></progress>` : ""}
    ${job.error ? `<p>${h(t(job.error,job.state==="stale" ? "Samples or splits changed. Run preflight again." : "Check disk space and source files, then retry."))}</p>` : ""}
    ${job.state==="ready" ? trainingDownloads(job.id,job.parts,key) : ""}</article>`;
}

function trainingHistory(rows,key) {
  const t = trainingText;
  return rows.map(row=>`<article class="tr-job" data-i18n-skip><div class="tr-top">
    <strong>v${h(row.revision)} · ${trainingPurposeName(row.purpose)}</strong>
    <span>${h(row.accepted)} ${t("份样本","samples")}</span>
    <a class="text-btn" download href="${h(packUrl("/api/training/releases/"+row.revision+".json",key))}">${t("清单","Manifest")} JSON</a>
    </div>${trainingDownloads(row.preflight_id,row.parts,key)}</article>`).join("");
}

function trainingExportModal(initialScope, selection = null) {
  const key = packId, active = getCase(), task = getTask();
  const records = new Map((selection?.records || state.cases).map(c => [c.id, c]));
  const scopes = selection ? {batch: selection.approved ? "本批已审核通过" : "本批全部成图"} :
    {case: "当前成图", task: "当前任务的全部版本", pack: "当前数据包"};
  const sources = selection ? {batch: [...selection.ids]} :
    {case: active ? [active.id] : [], task: task?.case_ids || [], pack: [...records.keys()]};
  const options = Object.entries(scopes).filter(([id]) => sources[id].length)
    .map(([id, name]) => `<option value="${id}" ${id === initialScope ? "selected" : ""}>${name}</option>`).join("");
  modal("训练集导出", `<section class="training-export"><div class="training-pickers">
    <label>训练用途<select id="training-purpose">${Object.entries(trainingPurposes).map(([id,[name]]) => `<option value="${id}">${name}</option>`).join("")}</select></label>
    <label>样本范围<select id="training-scope" ${selection ? "disabled" : ""}>${options}</select></label></div>
    <p class="form-help" id="training-help"></p><div id="training-results"></div>
    <p id="training-status" role="status" aria-live="polite"></p>
    <div id="training-current" aria-live="polite"></div>
    <div class="dialog-foot"><button type="button" id="training-check" class="btn secondary">运行预检</button>
    <button type="button" id="training-download" class="btn lime" disabled data-i18n-skip>${icon("download")}${trainingText("后台导出","Start export")}</button></div>
    <details class="tr-history" hidden data-i18n-skip><summary>${trainingText("最近发布","Recent releases")}</summary><div></div></details></section>`);
  const panel = $(".training-export", dialog);
  const purpose = $("#training-purpose", panel), scope = $("#training-scope", panel);
  const check = $("#training-check", panel), save = $("#training-download", panel);
  const help = $("#training-help", panel), status = $("#training-status", panel), result = $("#training-results", panel);
  result.addEventListener("load", event => {
    const area = event.target.closest(".training-dense");
    if (area && [...area.querySelectorAll("img")].every(img => img.complete && img.naturalWidth))
      area.querySelectorAll("button").forEach(button => { button.disabled = false; });
  }, true);
  result.addEventListener("click", async event => {
    const vote = event.target.closest("[data-dense-vote]");
    if (vote && !vote.disabled && receipt) {
      const token = serial;
      const cid = vote.closest("[data-review-case]").dataset.reviewCase;
      const data = reviews.get(cid);
      if (!data) return;
      vote.closest(".dense-decisions").querySelectorAll("button").forEach(b => { b.disabled = true; });
      try {
        await post("/api/training/dense-review", {case_id: cid, purpose: data.purpose, token: data.token, approved: vote.dataset.denseVote === "yes"});
        if (current(token)) await check.onclick();
      } catch (error) {
        if (current(token)) {
          result.replaceChildren(); receipt = null; save.disabled = true;
          status.className = "form-error"; status.textContent = error.message;
        }
      }
      return;
    }
    const choice = event.target.closest("[data-pick-field]");
    if (!choice) return;
    const row = choice.closest(".training-row");
    const active = choice.getAttribute("aria-pressed") !== "true";
    row.querySelectorAll("[data-field-box]").forEach(box => {
      box.style.display = active && box.dataset.fieldBox !== choice.dataset.pickField ? "none" : "";
    });
    row.querySelectorAll("[data-pick-field]").forEach(button =>
      button.setAttribute("aria-pressed", String(active && button === choice)));
  });
  let receipt = null, serial = 0;
  const reviews = new Map();
  const jobView = $("#training-current",panel), history = $(".tr-history",panel);
  let historySeq = 0;
  async function loadHistory() {
    const seq = ++historySeq;
    try {
      const data = await api("/api/training/releases", {cache:"no-store"});
      if (seq!==historySeq || !panel.isConnected || key!==packId) return;
      history.hidden = !data.history?.length;
      $("div",history).innerHTML = trainingHistory(data.history||[],key);
    } catch { /* A history lookup must not prevent a new preflight. */ }
  }
  loadHistory();
  const current = token => serial === token && packId === key && dialog.open && panel.isConnected;
  const request = () => !selection && scope.value === "pack" ? {purpose: purpose.value, scope: "pack"} :
    {purpose: purpose.value, case_ids: selection ? sources.batch : sources[scope.value] || [],
      ...(selection?.approved ? {require_approved:true} : {})};
  function reset() {
    serial++;
    receipt = null;
    reviews.clear();
    save.disabled = true;
    help.textContent = trainingPurposes[purpose.value][1];
    if (selection?.approved && purpose.value==="edit_pairs") {
      const notice=document.createElement("strong");
      notice.textContent="仅限人工审核时，编辑前后的两张图均须通过审核。";
      help.append(" ",notice);
    }
    status.className = "";
    status.textContent = options ? "" : "此范围内没有样本。";
    result.replaceChildren();
    jobView.replaceChildren();
    check.disabled = !options;
  }
  function renderRows(data) {
    for (const row of data.rows) if (row.dense_review) reviews.set(row.case_id, row.dense_review);
    result.innerHTML = `<div class="training-counts"><span>可收录</span><strong>${h(data.accepted)}</strong><span>未收录</span><strong>${h(data.excluded)}</strong></div>
      ${trainingCapacity(data)}<div class="training-rows"></div><button type="button" class="text-btn training-more" hidden>显示更多样本</button>`;
    const rows = $(".training-rows", result), more = $(".training-more", result);
    let shown = 0;
    function next() {
      const chunk = data.rows.slice(shown, shown + 16);
      rows.insertAdjacentHTML("beforeend", chunk.map(r => trainingRow(r, records.get(r.case_id), key)).join(""));
      shown += chunk.length;
      more.hidden = shown >= data.rows.length;
    }
    more.onclick = next;
    next();
  }
  scope.onchange = purpose.onchange = reset;
  reset();
  check.onclick = async () => {
    reset();
    const token = serial, selection = request();
    check.disabled = true;
    status.textContent = "正在核对样本与标注…";
    try {
      const data = await post("/api/training/preflight", selection);
      if (!current(token)) return;
      if (!Array.isArray(data.rows) || !data.preflight_id || data.purpose !== selection.purpose) throw new Error("预检结果无效，请重试。");
      receipt = {...selection, preflight_id: data.preflight_id};
      renderRows(data);
      save.disabled = !data.accepted;
      status.textContent = data.accepted ? "" : "没有符合此用途的样本，展开样本可查看原因。";
    } catch (error) {
      if (current(token)) { status.className = "form-error"; status.textContent = error.message; }
    } finally {
      if (current(token)) check.disabled = false;
    }
  };
  async function track(start) {
    const token = ++serial;
    save.disabled = true;
    status.className = "";
    status.textContent = trainingText("关闭窗口后，可在任务中心查看导出进度。","You can close this window and follow the export in Task center.");
    jobView.replaceChildren();
    try {
      let job = await start();
      while (current(token)) {
        jobView.innerHTML = trainingJobCard(job,key);
        if (!["queued","running","cancelling"].includes(job.state)) {
          status.textContent = "";
          if (job.state==="ready") loadHistory();
          return;
        }
        await new Promise(resolve=>setTimeout(resolve,1000));
        if (!current(token)) return;
        job = await api("/api/training/jobs/"+job.id,{cache:"no-store"});
      }
    } catch (error) {
      if (current(token)) {
        status.className = "form-error";
        status.textContent = error.message + " " + trainingText("请到任务中心查看最新状态。","Check the latest status in Task center.");
      }
    }
  }
  save.onclick = () => {
    if (receipt && !save.disabled) return track(()=>post("/api/training/jobs",receipt));
  };
  jobView.onclick = event => {
    const item = event.target.closest("[data-export-action]");
    if (item) return track(()=>post("/api/training/jobs/control",{id:item.dataset.exportId,action:item.dataset.exportAction}));
  };
}
;
"use strict";

const hudRequests = new Map();
// Names from earlier reports, which contain only a key. Discovered fields carry their own labels.
const hudLabels = new Map(Object.entries({
  round_timer: "回合倒计时", score_left: "左侧比分", score_right: "右侧比分",
  active_weapon: "当前武器", money: "剩余金钱", health: "生命值", armor: "护甲",
  ammo_clip: "弹匣弹药", ammo_reserve: "备用弹药",
  player_score: "玩家得分", player_kills: "击杀数", player_deaths: "死亡数", player_assists: "助攻数",
  map_location: "地图位置", round_number: "回合数", alive_left: "左侧存活人数", alive_right: "右侧存活人数",
  team_name_left: "左侧队名", team_name_right: "右侧队名", lap: "圈数", race_position: "比赛排名",
  race_timer: "比赛计时", race_speed: "车速", speed_unit: "车速单位", drift_bonus: "漂移奖励",
  rival_distance: "对手距离", pursuit_status: "追逐状态", pursuit_objective: "追逐目标",
  heat_indicator: "通缉热度指示", nitro_gauge: "氮气表",
  alive_total: "存活总人数", local_kills: "本地玩家击杀数", minimap: "小地图", compass: "罗盘",
  crosshair: "准星", health_bar: "生命条", squad_member: "小队成员", squad_roster: "队伍列表",
}));

const hudRegions = {"":"选择区域", top_left:"左上", top_center:"上方中央", top_right:"右上", middle_left:"左侧中央",
  middle_center:"画面中央", middle_right:"右侧中央", bottom_left:"左下", bottom_center:"下方中央", bottom_right:"右下"};

function hudReadableName(name) {
  return typeof name === "string" && /^[A-Za-z0-9]+(?:_[A-Za-z0-9]+)+$/.test(name)
    ? name[0].toUpperCase() + name.slice(1).replaceAll("_", " ") : name;
}

function hudName(item, fallback) {
  return hudReadableName(item.label_zh && globalThis.FrameI18n?.locale !== "en" ? item.label_zh : item.label || fallback);
}

function hudNameMarkup(item, fallback) {
  if (!item.label && !item.label_zh) return h(hudReadableName(fallback));
  const primary = h(hudReadableName(item.label || fallback || item.label_zh));
  return item.label_zh
    ? `<span data-hud-lang="zh" data-i18n-skip>${h(hudReadableName(item.label_zh))}</span><span data-hud-lang="en" data-i18n-skip>${primary}</span>`
    : `<span data-i18n-skip>${primary}</span>`;
}

function hudKeyLabel(key) {
  return hudLabels.get(key) || hudReadableName(key);
}

function hudBoxEvidence(c, box, cue) {
  if (!box) return "";
  const [left, top, right, bottom] = box;
  const coords = `<code>[${box.join(", ")}) px</code>`;
  const url = c.after_url && mediaUrl(c.after_url);
  if (!url) return coords;
  const pad = 6;
  const [cueLeft, cueTop, cueRight, cueBottom] = cue || box;
  const x = Math.max(0, Math.min(left, cueLeft) - pad), y = Math.max(0, Math.min(top, cueTop) - pad);
  const width = Math.min(c.width, Math.max(right, cueRight) + pad) - x;
  const height = Math.min(c.height, Math.max(bottom, cueBottom) + pad) - y;
  return `<details class="hud-evidence"><summary><span>查看像素</span> ${coords}</summary>
    <svg viewBox="${x} ${y} ${width} ${height}" role="img" aria-label="成图局部">
      <image href="${h(url)}" width="${c.width}" height="${c.height}"></image>
      <rect x="${left}" y="${top}" width="${right-left}" height="${bottom-top}" fill="none"
        stroke="var(--green-soft)" stroke-width="1" vector-effect="non-scaling-stroke"></rect>
      ${cue ? `<rect x="${cueLeft}" y="${cueTop}" width="${cueRight-cueLeft}" height="${cueBottom-cueTop}"
        fill="none" stroke="#ffbd72" stroke-dasharray="3 2" vector-effect="non-scaling-stroke"></rect>` : ""}</svg>
    ${cue ? `<span>相邻标识</span> <code>[${cue.join(", ")}) px</code>` : ""}</details>`;
}

function hudReadingRow(field, c) {
  const name = hudNameMarkup(field, hudKeyLabel(field.key));
  const observed = field.status === "observed";
  const component = observed && field.value === true;
  const shown = field.binding_status === "needs_review" ? "归属待核" : component ? "可见" : observed ? field.raw_text || field.value :
    field.status === "unreadable" ? "无法辨认" : "未显示";
  const rosterRow = /^roster_row_([1-9]\d*)$/.exec(field.owner || "");
  const owner = rosterRow ? `<small>队列第 ${rosterRow[1]} 行</small>` :
    field.owner ? `<small data-i18n-skip>${h(field.owner)}</small>` : "";
  const audit=c.cs2_page_audit?.numeric_checks?.find(row=>row.status!=="supported" &&
    row.claim[0]===field.key && row.claim[1]===(field.owner??null) && row.claim[2]===field.raw_text &&
    JSON.stringify(row.claim[3])===JSON.stringify(field.bbox_xyxy));
  const warning=audit ? `<small title="${h(audit.evidence)}">${h(audit.status==="wrong_owner"?"归属错误":audit.status==="unconfirmed_reading"?"字形未确认":"归属待核对")}</small>` : "";
  let evidence = "";
  if (field.status !== "not_visible") {
    const position = hudRegions[field.region];
    const fragment = !observed && field.raw_text ? `<span>可辨片段</span> <span data-i18n-skip>${h(field.raw_text)}</span>` : "";
    const caption = field.context_text || field.bbox_evidence?.caption || field.binding_cue;
    const context = caption ? `<span>相邻标识</span> <span data-i18n-skip>${h(caption)}</span>` : "";
    evidence = [fragment, context, position ? h(position) : "", hudBoxEvidence(c, field.bbox_xyxy, field.context_bbox_xyxy || field.bbox_evidence?.caption_bbox_xyxy)]
      .filter(Boolean).map(part => `<div>${part}</div>`).join("");
  }
  return `<div class="hud-reading" data-hud-field="${h(field.key)}" data-status="${h(field.status)}">
    <dt>${name} ${owner}${warning}</dt><dd${observed && !component ? " data-i18n-skip" : ""}>${h(shown)}</dd>
    ${evidence ? `<dd class="hud-field-evidence">${evidence}</dd>` : ""}</div>`;
}

function groupedHudReadings(report, fields, c) {
  const rows = list => `<dl class="hud-values">${list.map(field => hudReadingRow(field, c)).join("")}</dl>`;
  if (!report.regions?.length) return rows(fields);
  const grouped = new Map(report.regions.map(region => [region.id, []]));
  const others = [];
  for (const field of fields) (grouped.get(field.region_id) || others).push(field);
  const sections = report.regions.flatMap((region, index) => {
    const items = grouped.get(region.id);
    if (!items.length) return [];
    const expanded = fields.length <= 16 || (index === 0 && items.length <= 8);
    return `<details class="hud-region"${expanded ? " open" : ""}><summary>${hudNameMarkup(region, region.id)}
      <span class="count">${items.length}</span></summary>${rows(items)}</details>`;
  });
  if (others.length) sections.push(rows(others));
  return sections.join("");
}

function hudExportButton(c) {
  return `<button type="button" class="text-btn" data-act="export-hud" data-export-hud="${h(c.id)}">${icon("download")}导出 HUD 读数记录</button>`;
}

function hudPlanPanel(c) {
  const plan = c.generation?.hud_plan || c.hud_plan;
  if (!plan?.fields.length) return "";
  return `<details class="inspector-fold hud-readings" open data-plan-panel>
    <summary><span>生成时规划的 HUD <span class="count">${plan.fields.length}</span></span>${icon("chevron")}</summary>
    <dl class="hud-values">${plan.fields.map(f => `<div class="hud-reading"><dt data-i18n-skip>${h(f.caption || f.key)}</dt>
      <dd><span data-i18n-skip>${h(f.text)}</span> <small data-plan-check="${h(f.key)}">待复核</small></dd></div>`).join("")}</dl></details>`;
}

async function bindHudPlan(c) {
  const root = document.querySelector("[data-plan-panel]");
  if (!root || !(c?.generation?.hud_plan || c?.hud_plan)) return;
  try {
    const result = await api("/api/hud-plan/" + encodeURIComponent(c.id));
    if (!root.isConnected || result.case_id !== c.id || result.image_sha256 !== c.after_sha256) return;
    const rows = new Map(result.plan.fields.map(f => [f.key, f]));
    for (const el of root.querySelectorAll("[data-plan-check]")) {
      const row = rows.get(el.dataset.planCheck);
      el.textContent = FrameI18n.t(row?.status === "matched" ? "像素已核对" : "待复核");
      if (row?.bbox_xyxy) el.title = "xyxy [" + row.bbox_xyxy.join(", ") + "]";
    }
  } catch { /* The frozen plan remains visible if its evidence is unavailable. */ }
}

function hudPanel(c) {
  const report = FrameExport.hudReport(c);
  if (!report && state.config.hud_readings_available === undefined) return "";
  const request = hudRequests.get(JSON.stringify([packId, c.id, c.after_sha256]));
  const error = request?.error || (!request?.pending && c.hud_readings_error);
  const available = state.config.hud_readings_available;
  const useCurrent = report && available && state.config.hud_readings_model !== report.model;
  const oldReader = report && available && (report.reader_revision ?? 1) < state.config.hud_reader_revision;
  const oldLocalizer = report?.provider === "gemini" && report.reader_revision === state.config.hud_reader_revision
    && report.model === state.config.hud_readings_model && (report.localization_revision || 0) < state.config.hud_localization_revision;
  const bindButton = available && !useCurrent && ["pending","unavailable"].includes(report?.binding_review?.status)
    ? `<button type="button" class="text-btn" data-act="bind-hud" ${request?.pending ? "disabled" : ""}>复核标签归属</button>` : "";
  const partial = report?.detail_status === "partial";
  const readButton = !report || useCurrent || oldReader || oldLocalizer || error || partial ? `<button type="button" class="text-btn" data-act="read-hud" ${(!available && !oldLocalizer) || request?.pending ? "disabled" : ""}>${icon("frame")}${
    request?.pending ? "正在读取 HUD…" : oldLocalizer ? "更新标签定位" : error || partial ? "重试读取" : oldReader ? "更新 HUD 标注" : useCurrent ? "使用当前模型读取" : "读取 HUD 数值"}</button>` : "";
  const fields = report?.fields || [];
  const visible = fields.filter(field => field.status !== "not_visible");
  const absent = fields.filter(field => field.status === "not_visible");
  const generated = c.source_kind === "generated_scene";
  const status = partial ? "部分区域尚未读完，可以重试。" : report && !visible.length ? "未发现可标注的 HUD 字段。" :
    generated && !report && !request?.pending && !error ? "这张成图尚未读取 HUD。" : "";
  return `<details class="inspector-fold hud-readings" data-hud-panel${generated || report || request || error ? " open" : ""}>
    <summary><span>HUD 标注${report ? ` <span class="count" data-hud-visible-count title="可见字段数">${visible.length}</span>` : ""}</span>${icon("chevron")}</summary>
    ${status ? `<p class="form-help" data-hud-status>${status}</p>` : ""}
    ${report?.screen_type ? `<p class="hud-screen"><span>界面类型</span> · ${hudNameMarkup({label: report.screen_label, label_zh: report.screen_label_zh}, report.screen_type)}</p>` : ""}
    ${visible.length ? groupedHudReadings(report, visible, c) : ""}
    ${absent.length ? `<details class="hud-absent"><summary><span>未显示</span> · ${absent.length}</summary><dl class="hud-values">${absent.map(field => hudReadingRow(field, c)).join("")}</dl></details>` : ""}
    ${report ? `<p class="hud-provenance"><span>模型读数</span> · <code data-i18n-skip>${h(report.model)}</code></p>` : ""}
    ${error ? `<p class="people-error" role="alert">${h(error)}</p>` : ""}
    <div class="people-actions">${readButton}${bindButton}${report ? hudExportButton(c) : ""}
    ${!available && !report ? '<button type="button" class="text-btn" data-act="api-settings">打开 API 与模型设置</button>' : ""}</div></details>`;
}

async function readHud(bindingOnly = false) {
  const c = getCase();
  if (!c || (!state.config.hud_readings_available && !c.hud_readings)) return;
  const pack = packId;
  const key = JSON.stringify([pack, c.id, c.after_sha256]);
  if (hudRequests.get(key)?.pending) return;
  hudRequests.set(key, {pending: true});
  render();
  try {
    const result = await post("/api/annotations/hud", {case_id: c.id, after_sha256: c.after_sha256,
      ...(bindingOnly ? {binding_only:true} : {})});
    const report = FrameExport.hudReport(result.case);
    if (!report || report.case_id !== c.id || report.image_sha256 !== c.after_sha256)
      throw new Error("HUD 读数与当前成图不匹配，请重新读取。");
    const current = pack === packId && state.cases.find(item => item.id === c.id && item.after_sha256 === c.after_sha256);
    if (current) {
      current.hud_readings = report;
      delete current.hud_readings_error;
    }
    hudRequests.delete(key);
  } catch (err) {
    hudRequests.set(key, {error: err.message});
  } finally {
    if (pack === packId && getCase()?.id === c.id && state.route === "workspace") render();
  }
}
;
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
;
"use strict";

FrameI18n.add({
  "人工审核": "Human review", "待人工审核": "Pending review", "已批准收录": "Approved for inclusion", "需重新审核": "Review out of date",
  "不收录": "Excluded", "收录决定": "Dataset decision", "逐条审核标签": "Review labels",
  "屏幕内容": "On-screen reading", "屏幕区域": "Screen region", "保存审核": "Save review",
  "审核已保存。": "Review saved.", "原始标注": "Original annotation", "保留原标注": "Keep original",
  "修改标签": "Edit label", "删除标签": "Remove label", "审核备注": "Review note", "当前无标签。": "No labels on this frame.",
  "在新标签页查看原图": "Open full-resolution image", "选择收录状态，核对成图标签": "Choose inclusion and review image labels",
  "实际成图": "Final image", "选中行对应区域": "Region for selected label", "正在读取审核记录…": "Loading review…",
  "读取最新记录": "Load latest review", "读取失败，重试": "Retry loading", "标签处理方式": "Label action",
  "可见性": "Visibility", "可读": "Observed", "无法辨认": "Unreadable", "未显示": "Not visible",
  "左上": "Top left", "上方中央": "Top center", "右上": "Top right", "左侧中央": "Middle left",
  "画面中央": "Center", "右侧中央": "Middle right", "左下": "Bottom left", "下方中央": "Bottom center", "右下": "Bottom right",
  "选择区域": "Select region", "证据类型": "Evidence", "文字": "Text", "图标": "Icon", "无证据": "No evidence",
  "所属对象": "Parent object", "无关联": "None", "关联玩家": "Player", "标签属性（JSON）": "Attributes (JSON)",
  "边界框坐标必须是成图范围内的整数，并包含有效面积。": "Enter integer coordinates within the frame and a box of positive area.",
  "请输入有效的对象类别。": "Enter a valid object class.", "属性必须是 JSON 对象。": "Attributes must be a JSON object.",
  "请选择此标签的屏幕区域。": "Select the screen region for this label.",
  "请输入清晰可读的内容，或将可见性设为无法辨认。": "Enter a legible reading, or mark this label unreadable.",
  "已选标签": "Selected label", "这些原始标注已发生变更，请根据当前成图重新审核。": "The source annotations have changed. Review the current frame again.",
  "成图、源标签或审核版本已更新，请重新加载后保存。": "The image, source labels or review have changed. Load the latest review before saving.",
  "正在保存审核…": "Saving review…", "只在审核中移除": "Removed from this review",
  "图标名称": "Icon name", "有未保存的审核修改。": "There are unsaved review changes.",
  "HUD 类别": "HUD field",
  "请等待成图加载完成。": "Wait for the final image to finish loading.",
  "无法载入这张成图。": "Could not load the final image.", "操作": "Action", "可见": "Visible",
});

const humanReviewStatuses = {pending:"待人工审核", approved:"已批准收录", rejected:"不收录"};
const humanReviewActions = {keep:"保留原标注", edit:"修改标签", delete:"删除标签"};
const humanReviewVisibility = {observed:"可读", unreadable:"无法辨认", not_visible:"未显示"};
const humanReviewText = new Set(["active_weapon", "map_location", "team_name_left", "team_name_right", "squad_member",
  "speed_unit", "rival_distance", "pursuit_status", "pursuit_objective"]);
const humanReviewIcons = new Set(["minimap", "compass", "crosshair", "health_bar", "squad_roster", "heat_indicator", "nitro_gauge"]);

function humanReviewOptions(items, selected) {
  return Object.entries(items).map(([val, name]) => `<option value="${h(val)}"${val === selected ? " selected" : ""}>${h(name)}</option>`).join("");
}

function humanReviewButton(c) {
  const status = c.human_review?.status;
  const summary = c.human_review?.stale ? "需重新审核" : humanReviewStatuses[status] || "选择收录状态，核对成图标签";
  return `<button type="button" class="studio-action review-entry" data-act="human-review"><span class="tool-icon">${icon("check")}</span>
    <span class="tool-copy"><strong>人工审核</strong><small>${h(summary)}</small></span>${icon("right")}</button>`;
}

function humanReviewCardStatus(c) {
  const record = c.human_review;
  if (!record || !humanReviewStatuses[record.status]) return "";
  const status = record.stale ? "stale" : record.status;
  const label = record.stale ? "需重新审核" : humanReviewStatuses[status];
  return `<small class="review-card-status" data-review-state="${h(status)}">${h(label)}</small>`;
}

function reviewReadingNumber(key, raw, type, unit) {
  let value = raw.normalize("NFKC").trim().replaceAll("−", "-");
  if (type === "timer" || (!type && (key === "round_timer" || key === "race_timer"))) {
    const match = /^(\d{1,3}):([0-5]\d)(?::([0-5]\d))?(?:\.(\d{1,3}))?$/.exec(value);
    if (match) {
      const seconds = match.slice(1, 4).filter(v => v !== undefined).reduce((s, part) => s * 60 + Number(part), 0);
      return match[4] ? Number(seconds + "." + match[4]) : seconds;
    }
    value = value.replace(/\s*(sec|s|秒)$/i, "");
    if (type === "timer") return /^\d+(?:\.\d+)?$/.test(value) ? Number(value) : null;
    if (!/^\d{1,3}$/.test(value)) return null;
  }
  if (type === "ratio") {
    const pair = /^(\d+)\s*\/\s*(\d+)$/.exec(value);
    if (!pair || +pair[2] === 0 || (["lap", "race_position"].includes(key) && +pair[1] > +pair[2])) return null;
    return Number(pair[1]);
  }
  if (type === "number") {
    const suffix = unit?.normalize("NFKC").trim();
    if (suffix && /\D/.test(suffix) && value.toLowerCase().endsWith(suffix.toLowerCase()))
      value = value.slice(0, -suffix.length).trim();
    value = value.replace(/^\p{Sc}\s*|\s*[\p{Sc}%]$/gu, "");
    return /^[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$/.test(value) ? Number(value.replaceAll(",", "")) : null;
  }
  if (["lap", "race_position"].includes(key) && value.includes("/")) {
    const pair = /^(\d{1,3})\s*\/\s*(\d{1,3})$/.exec(value);
    return pair && +pair[1] > 0 && +pair[1] <= +pair[2] ? +pair[1] : null;
  }
  if (key === "drift_bonus") value = value.replace(/^\+/, "");
  if (key === "money") value = value.replace(/^[$€£¥₽]\s*|\s*[$€£¥₽]$/g, "");
  if (key === "round_number") value = value.replace(/^(?:round\s*|第\s*)(\d+)(?:\s*回合)?$/i, "$1");
  if (key === "alive_total" || key === "local_kills") {
    const words = key === "alive_total" ? "alive|存活|剩余人数" : "kills?|击杀";
    value = value.replace(new RegExp(`^(?:${words})\\s*[:：]?\\s*|\\s*(?:${words})$`, "ig"), "");
  }
  return /^(?:\d{1,9}|\d{1,3}(?:,\d{3}){1,2})$/.test(value) ? Number(value.replaceAll(",", "")) : null;
}

function humanReviewHudValue(source, status, region, evidence, reading) {
  const value = {...source, status, raw_text:"", value:null, region:null, evidence_type:null};
  if (status === "not_visible") return value;
  const text = reading.trim();
  value.region = region || null;
  value.evidence_type = evidence || null;
  value.raw_text = evidence === "text" ? text : "";
  if (status === "unreadable") return value;
  if (!region) throw new Error("请选择此标签的屏幕区域。");
  const type = source.field_type;
  if (type === "component" || (!type && humanReviewIcons.has(source.key))) {
    value.evidence_type = "icon";
    value.raw_text = "";
    value.value = true;
  } else if (!type && evidence === "icon" && source.key === "active_weapon") {
    value.value = text || null;
  } else if (evidence === "text") {
    const isText = type === "text" || type === "native_text" || (!type && humanReviewText.has(source.key));
    value.value = isText ? text || null : reviewReadingNumber(source.key, text, type, source.unit);
  }
  if (value.value === null) throw new Error("请输入清晰可读的内容，或将可见性设为无法辨认。");
  return value;
}

function humanReviewLabelName(row, value = row.source) {
  return row.kind === "object" ? value.category : hudName(value, hudKeyLabel(value.key));
}

function humanReviewLabelSummary(row, value) {
  if (row.kind === "object") return `${value.category}   [${value.bbox_xyxy?.join(", ") || "—"}]`;
  if (value.status !== "observed") return FrameI18n.t(humanReviewVisibility[value.status] || "无法辨认");
  if (value.value === true) return FrameI18n.t("可见");
  return String(value.raw_text || (value.value ?? "—"));
}

function humanReviewRow(row, index) {
  const name = humanReviewLabelName(row);
  const key = row.kind === "hud" ? row.source.key : row.source.id;
  return `<div class="review-row" data-review-row="${index}" data-review-key="${h(key)}" data-action="${h(row.action)}">
    <div class="review-row-head"><button type="button" class="review-locate" data-locate aria-label="${h(name)}">
      <strong${row.kind === "object" ? " data-i18n-skip" : ""}>${row.kind === "hud" ? hudNameMarkup(row.source, hudKeyLabel(key)) : h(name)}</strong>
      ${row.kind === "hud" && row.value.owner ? `<small data-i18n-skip>${h(row.value.owner)}</small>` : ""}
      <small data-reading-summary${row.kind === "hud" && row.value.status !== "observed" ? "" : " data-i18n-skip"}>${h(humanReviewLabelSummary(row, row.value))}</small></button>
      <select class="input" data-role="action" aria-label="标签处理方式">${humanReviewOptions(humanReviewActions, row.action)}</select></div>
    <div data-row-edit></div></div>`;
}

function humanReviewFields(row, objects) {
  const v = row.value;
  const label = (text, el) => `<label><span>${text}</span>${el}</label>`;
  const input = (field, value, opts = "") => `<input class="input" data-field="${field}" value="${h(value)}" ${opts}>`;
  const select = (field, values, selected) => `<select class="input" data-field="${field}">${humanReviewOptions(values, selected)}</select>`;
  let fields;
  if (row.kind === "object") {
    const owners = objects.filter(obj => obj.source.id !== row.source.id);
    fields = label("对象类别", input("category", v.category, 'maxlength="160"')) +
      `<div class="review-coords">${["左 X", "上 Y", "右 X", "下 Y"].map((title, i) =>
        label(title, input("box" + i, v.bbox_xyxy?.[i] ?? "", 'type="number" step="1"'))).join("")}</div>` +
      (owners.length || v.owner_id ? label("所属对象", `<select class="input" data-field="owner"><option value="">无关联</option>${owners.map(obj =>
        `<option value="${h(obj.source.id)}"${obj.source.id === v.owner_id ? " selected" : ""} data-i18n-skip>${h(obj.source.id)}</option>`).join("")}</select>`) : "") +
      (v.attributes !== undefined ? label("标签属性（JSON）", `<textarea class="input" data-field="attributes" rows="2" data-i18n-skip>${h(JSON.stringify(v.attributes))}</textarea>`) : "");
  } else {
    const reading = v.raw_text || (typeof v.value === "boolean" ? "" : v.value ?? "");
    const ownerFields = ["player_score", "player_kills", "player_deaths", "player_assists"];
    const marker = ["rival_distance", "drift_bonus"].includes(v.key);
    const choices = Object.fromEntries([...hudLabels].filter(([key]) =>
      v.owner ? (v.key === "squad_member" || marker ? key === v.key : ownerFields.includes(key)) : (!ownerFields.includes(key) && key !== "squad_member")));
    const keyEditor = v.field_type || !Object.hasOwn(choices, v.key)
      ? input("key", v.key, 'maxlength="48" spellcheck="false" required') : select("key", choices, v.key);
    fields = label("HUD 类别", keyEditor) +
      `<div class="review-grid">${label("可见性", select("visibility", humanReviewVisibility, v.status))}${label("屏幕区域", select("region", hudRegions, v.region || row.source.region || ""))}</div>` +
      label("证据类型", select("evidence", {"":"无证据", text:"文字", icon:"图标"}, v.evidence_type || "")) +
      label(!v.field_type && v.evidence_type === "icon" && v.key === "active_weapon" ? "图标名称" : "屏幕内容", input("reading", reading, 'maxlength="160"')) +
      (v.field_type && v.field_type !== "native_text" ? label("所属实例", input("owner", v.owner || "", 'maxlength="160"')) :
        v.owner ? `<small><span>${marker ? "标记实例" : "关联玩家"}</span> · <span data-i18n-skip>${h(v.owner)}</span></small>` : "");
  }
  return `<div class="review-fields">${fields}<details><summary>原始标注</summary><pre data-i18n-skip>${h(JSON.stringify(row.source, null, 2))}</pre></details></div>`;
}

function synchronizeHudControls(el, row) {
  if (row.kind !== "hud") return;
  const field = key => el.querySelector(`[data-field="${key}"]`);
  const status = field("visibility").value, hidden = status === "not_visible";
  const key = field("key").value, type = row.source.field_type;
  const icon = type === "component" || (!type && humanReviewIcons.has(key)), weapon = !type && key === "active_weapon";
  const evidence = field("evidence");
  if (status === "observed" && icon) evidence.value = "icon";
  else if (status === "observed" && (!weapon || !evidence.value)) evidence.value = "text";
  for (const option of evidence.options) {
    option.disabled = status === "observed" && (!option.value || (option.value === "text" && icon) || (option.value === "icon" && !icon && !weapon));
  }
  field("region").disabled = hidden || Boolean(type && row.source.region_id && row.source.region);
  evidence.disabled = hidden || (status === "observed" && !weapon);
  const reading = field("reading");
  reading.disabled = hidden || (status === "observed" && icon) || (status === "unreadable" && evidence.value !== "text");
  reading.closest("label").querySelector("span").textContent = weapon && evidence.value === "icon" ? "图标名称" : "屏幕内容";
}

function humanReviewEditedValue(el, row, review) {
  const field = key => el.querySelector(`[data-field="${key}"]`);
  if (row.kind === "hud") {
    const source = {...row.source, key:field("key").value.trim()};
    if (field("owner")) {
      const owner = field("owner").value.trim();
      if (owner) source.owner = owner;
      else delete source.owner;
    }
    return humanReviewHudValue(source, field("visibility").value, field("region").value, field("evidence").value, field("reading").value);
  }
  const category = field("category").value.trim();
  if (!category) throw new Error("请输入有效的对象类别。");
  const box = [0,1,2,3].map(i => field("box" + i).valueAsNumber);
  if (!box.every(Number.isSafeInteger) || box[0] < 0 || box[1] < 0 || box[2] > review.width || box[3] > review.height ||
      box[0] >= box[2] || box[1] >= box[3]) throw new Error("边界框坐标必须是成图范围内的整数，并包含有效面积。");
  const v = {...row.source, category, bbox_xyxy:box};
  if (field("owner")) {
    if (field("owner").value) v.owner_id = field("owner").value;
    else if ("owner_id" in v) v.owner_id = null;
  }
  if (field("attributes")) {
    let attrs;
    try { attrs = JSON.parse(field("attributes").value); } catch { attrs = null; }
    if (!attrs || typeof attrs !== "object" || Array.isArray(attrs)) throw new Error("属性必须是 JSON 对象。");
    v.attributes = attrs;
  }
  return v;
}

function markHumanReviewRegion(root, el, row, review) {
  const action = el.querySelector("[data-role=action]").value;
  const overlay = root.querySelector(".review-overlay rect");
  const locationText = root.querySelector("[data-highlighted-label]");
  if (action === "delete") {
    if (el.classList.contains("selected")) {
      el.classList.remove("selected");
      overlay.setAttribute("visibility", "hidden");
      locationText.textContent = "";
    }
    return;
  }
  root.querySelector("[data-review-row].selected")?.classList.remove("selected");
  el.classList.add("selected");
  let box = row.source.bbox_xyxy;
  const editing = action === "edit";
  let label = row.kind === "hud" ? hudName(row.source, hudKeyLabel(editing ? el.querySelector("[data-field=key]").value : row.source.key)) :
    editing ? el.querySelector("[data-field=category]").value : row.source.category;
  if (row.kind === "object" && editing) box = [0,1,2,3].map(i => el.querySelector(`[data-field=box${i}]`).valueAsNumber);
  if (row.kind === "hud") {
    const v = editing ? row.value : row.source;
    const status = editing ? el.querySelector("[data-field=visibility]").value : v.status;
    const region = editing ? el.querySelector("[data-field=region]").value : v.region;
    const i = Object.keys(hudRegions).indexOf(region) - 1;
    if (i >= 0 && status !== "not_visible") {
      label = FrameI18n.t(label) + " · " + FrameI18n.t(hudRegions[region]);
      const left = (i % 3) * review.width / 3;
      const top = Math.floor(i / 3) * review.height / 3;
      if (!box || region !== row.source.region) box = [left, top, left + review.width / 3, top + review.height / 3];
    } else box = null;
  }
  if (!Array.isArray(box) || !box.every(Number.isFinite) || box[0] >= box[2] || box[1] >= box[3]) {
    overlay.setAttribute("visibility", "hidden");
    locationText.textContent = "";
    return;
  }
  locationText.textContent = label;
  for (const [key, value] of Object.entries({x:box[0], y:box[1], width:box[2]-box[0], height:box[3]-box[1]})) overlay.setAttribute(key, value);
  overlay.setAttribute("visibility", "visible");
}

async function humanReviewModal(c) {
  if (!c) return;
  const pack = packId;
  modal("人工审核", '<div id="human-review"><p data-loading role="status">正在读取审核记录…</p></div>');
  const root = $("#human-review", dialog);
  const current = () => dialog.open && root.isConnected && pack === packId && getCase()?.id === c.id;
  let review;
  try {
    ({review} = await api("/api/human-review/" + encodeURIComponent(c.id)));
    if (!current()) return;
    if (review.case_id !== c.id || review.after_sha256 !== c.after_sha256 || review.width !== c.width || review.height !== c.height) {
      throw new Error("成图、源标签或审核版本已更新，请重新加载后保存。");
    }
  } catch (err) {
    if (!current()) return;
    root.innerHTML = `<p class="form-error" role="alert">${h(err.message)}</p><button type="button" class="btn secondary" data-retry>读取失败，重试</button>`;
    root.querySelector("[data-retry]").onclick = () => humanReviewModal(getCase());
    return;
  }
  const imageUrl = h(mediaUrl(c.after_url));
  const objects = review.labels.filter(r => r.kind === "object");
  root.innerHTML = `<div class="review-workspace">
    <section class="review-preview"><div class="review-caption"><h3>实际成图</h3><span class="mono">${review.width} × ${review.height}</span></div>
      <div class="review-studio"><div class="review-image"><img src="${imageUrl}" alt="实际成图" width="${review.width}" height="${review.height}">
        <svg class="review-overlay" viewBox="0 0 ${review.width} ${review.height}" aria-label="选中行对应区域"><rect visibility="hidden"/></svg>
      </div></div><div class="review-caption"><strong data-i18n-skip>${h(c.title || c.id)}</strong><a href="${imageUrl}" target="_blank" rel="noopener">在新标签页查看原图</a></div>
      <p class="review-highlighted" data-highlighted-label></p>
    </section>
    <section class="review-controls"><div class="review-decision"><label><span>收录决定</span><select class="input" name="review-status">${humanReviewOptions(humanReviewStatuses, review.status)}</select></label>
      <label><span>审核备注</span><input class="input" name="review-note" maxlength="500" value="${h(review.note)}"></label></div>
      ${review.stale ? '<p class="form-help" role="status">这些原始标注已发生变更，请根据当前成图重新审核。</p>' : ""}
      <h3 class="review-list-title"><span>逐条审核标签</span><span class="count">${review.labels.length}</span></h3>
      <div class="review-list">${review.labels.map(humanReviewRow).join("") || '<p class="form-help">当前无标签。</p>'}</div>
    </section></div><div class="review-toolbar"><span data-review-feedback role="status"></span>
      <button type="button" class="btn secondary" data-review-reload hidden>读取最新记录</button>
      <button type="button" class="btn lime" data-review-save disabled>${icon("check")}保存审核</button></div>`;
  const save = root.querySelector("[data-review-save]"), reload = root.querySelector("[data-review-reload]");
  const feedback = root.querySelector("[data-review-feedback]"), img = root.querySelector(".review-image img");
  const statusSelect = root.querySelector("[name=review-status]");
  const rows = [...root.querySelectorAll("[data-review-row]")];
  let conflict = false, brokenImage = false;
  function enableSave() {
    save.disabled = busy || conflict || brokenImage || !img.complete || !img.naturalWidth;
  }
  function imageReady() {
    brokenImage = img.naturalWidth !== review.width || img.naturalHeight !== review.height;
    if (brokenImage) feedback.textContent = "无法载入这张成图。";
    enableSave();
  }
  img.addEventListener("load", imageReady);
  img.addEventListener("error", imageReady);
  if (img.complete) imageReady();
  const renderEditor = (el, row) => {
    const action = el.querySelector("[data-role=action]").value;
    el.dataset.action = action;
    const edit = el.querySelector("[data-row-edit]");
    edit.innerHTML = action === "edit" ? humanReviewFields(row, objects) : "";
    if (action === "edit") synchronizeHudControls(el, row);
    const value = action === "edit" ? row.value : row.source;
    el.querySelector(".review-locate strong").innerHTML = row.kind === "hud" ? hudNameMarkup(value, hudKeyLabel(value.key)) : h(value.category);
    el.querySelector("[data-reading-summary]").textContent = action === "delete" ? "只在审核中移除" :
      humanReviewLabelSummary(row, action === "keep" ? row.source : row.value);
    if (action === "delete") el.querySelector("[data-reading-summary]").removeAttribute("data-i18n-skip");
  };
  rows.forEach((el, i) => renderEditor(el, review.labels[i]));
  function dirty() {
    draftChanged = true;
    if (!brokenImage && !conflict) feedback.textContent = "有未保存的审核修改。";
  }
  function previewEditedRow(el, row) {
    try {
      const edited = humanReviewEditedValue(el, row, review);
      el.querySelector(".review-locate strong").innerHTML = row.kind === "hud" ? hudNameMarkup(edited, hudKeyLabel(edited.key)) : h(edited.category);
      el.querySelector("[data-reading-summary]").textContent = humanReviewLabelSummary(row, edited);
    } catch { /* Keep the previous preview while a number or box is incomplete. */ }
  }
  root.addEventListener("input", event => {
    dirty();
    const el = event.target.closest("[data-review-row]");
    if (!el || !event.target.matches("input[data-field],textarea[data-field]")) return;
    const row = review.labels[Number(el.dataset.reviewRow)];
    previewEditedRow(el, row);
    markHumanReviewRegion(root, el, row, review);
  });
  root.addEventListener("change", event => {
    const el = event.target.closest("[data-review-row]");
    dirty();
    if (!el) return;
    const row = review.labels[Number(el.dataset.reviewRow)];
    if (event.target.matches("[data-role=action]")) renderEditor(el, row);
    if (row.kind === "hud" && event.target.matches("[data-field=visibility],[data-field=evidence],[data-field=key]")) synchronizeHudControls(el, row);
    if (event.target.matches("[data-field]")) previewEditedRow(el, row);
    markHumanReviewRegion(root, el, row, review);
  });
  root.addEventListener("click", event => {
    const el = event.target.closest("[data-review-row]");
    if (el) markHumanReviewRegion(root, el, review.labels[Number(el.dataset.reviewRow)], review);
  });
  root.addEventListener("focusin", event => {
    const el = event.target.closest("[data-review-row]");
    if (el) markHumanReviewRegion(root, el, review.labels[Number(el.dataset.reviewRow)], review);
  });
  reload.onclick = async () => {
    if (!mayDiscardDraft()) return;
    reload.disabled = true;
    try {
      const catalog = await api("/api/cases", {cache:"no-store"});
      if (!current()) return;
      const latest = catalog.cases.find(item => item.id === c.id);
      if (!latest) throw new Error("成图、源标签或审核版本已更新，请重新加载后保存。");
      state.cases = catalog.cases;
      await humanReviewModal(latest);
    } catch (err) {
      if (current()) feedback.textContent = err.message;
    } finally {
      reload.disabled = false;
    }
  };
  save.onclick = async () => {
    if (busy || conflict || save.disabled) return;
    let payload;
    try {
      const labels = rows.map((el, i) => {
        const row = review.labels[i], action = el.querySelector("[data-role=action]").value;
        if (action !== "edit") return {id:row.id, action};
        try { return {id:row.id, action, value:humanReviewEditedValue(el, row, review)}; }
        catch (err) {
          el.querySelector("[data-field]")?.focus();
          throw new Error(`${FrameI18n.t(humanReviewLabelName(row))} · ${FrameI18n.t(err.message)}`);
        }
      });
      payload = {case_id:c.id, after_sha256:review.after_sha256, source_digest:review.source_digest, base_revision:review.revision,
        status:statusSelect.value, note:root.querySelector("[name=review-note]").value.trim(), labels};
    } catch (err) {
      feedback.textContent = err.message;
      return;
    }
    busy = true;
    enableSave();
    const controls = root.querySelector(".review-controls");
    controls.inert = true;
    feedback.textContent = "正在保存审核…";
    try {
      const result = await post("/api/human-review", payload);
      if (!current()) return;
      const saved = result.review;
      if (saved.case_id !== c.id || saved.after_sha256 !== review.after_sha256 || saved.revision <= review.revision) {
        throw new Error("成图、源标签或审核版本已更新，请重新加载后保存。");
      }
      const active = getCase();
      active.human_review = {status:saved.status, stale:saved.stale, revision:saved.revision, updated_at:saved.updated_at};
      if (typeof BatchStudio !== "undefined") BatchStudio.reviewChanged(c.id);
      draftChanged = false;
      dialog.close();
      render();
      toast("审核已保存。");
    } catch (err) {
      if (!current()) return;
      feedback.textContent = err.message;
      if (err.status === 409) {
        conflict = true;
        reload.hidden = false;
      }
    } finally {
      controls.inert = false;
      busy = false;
      enableSave();
    }
  };
}
;
"use strict";

// Clicks select a pixel. Rectangle edges separately use half-open coordinates.
function removalPixelAt(event, bounds, width, height) {
  const rect = bounds.getBoundingClientRect();
  const pixel = (position, origin, span, count) =>
    Math.max(0, Math.min(count - 1, Math.floor((position - origin) * count / span)));
  return [pixel(event.clientX, rect.left, rect.width, width), pixel(event.clientY, rect.top, rect.height, height)];
}

async function readRemovalPixels(url, width, height) {
  const image = new Image();
  image.src = url;
  await image.decode();
  if (image.naturalWidth !== width || image.naturalHeight !== height)
    throw new Error("蒙版尺寸与输入图像不一致。");
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d", {willReadFrequently: true});
  ctx.drawImage(image, 0, 0);
  const {data} = ctx.getImageData(0, 0, width, height);
  const pixels = new Uint8Array(width * height);
  for (let i = 0; i < pixels.length; i++) {
    const j = 4 * i;
    const luma = (19595 * data[j] + 38470 * data[j+1] + 7471 * data[j+2] + 32768) >> 16;
    pixels[i] = luma * data[j+3] >= 128 * 255;
  }
  return pixels;
}

// The model mask stays immutable. Replaying source-space strokes restores it on undo
// and applies the user's adjustments to either the person or the person plus shadow.
class PointRemovalMask {
  constructor(width, height, subject, shadow) {
    this.width = width;
    this.height = height;
    this.base = subject.map((on, i) => on ? 1 : (shadow?.[i] ? 2 : 0));
    this.hasShadow = this.base.includes(2);
    this.includeShadow = this.hasShadow;
    this.strokes = [];
    this.rebuild();
  }

  rebuild() {
    this.pixels = this.base.map(value => value === 2 && !this.includeShadow ? 0 : value);
    this.count = this.pixels.reduce((n, value) => n + Number(value !== 0), 0);
    for (const stroke of this.strokes) {
      stroke.points.forEach((point, i) => this.segment(stroke, stroke.points[Math.max(0, i-1)], point));
    }
  }

  segment(stroke, from, to) {
    const [a, b] = from, [x, y] = to, radius = stroke.diameter / 2;
    const left = Math.max(0, Math.ceil(Math.min(a, x) - radius));
    const top = Math.max(0, Math.ceil(Math.min(b, y) - radius));
    const right = Math.min(this.width - 1, Math.floor(Math.max(a, x) + radius));
    const bottom = Math.min(this.height - 1, Math.floor(Math.max(b, y) + radius));
    const dx = x - a, dy = y - b, lengthSquared = dx * dx + dy * dy;
    for (let iy = top; iy <= bottom; iy++) {
      for (let ix = left; ix <= right; ix++) {
        const t = lengthSquared ? Math.max(0, Math.min(1, ((ix-a)*dx + (iy-b)*dy) / lengthSquared)) : 0;
        if ((ix - a - t*dx)**2 + (iy - b - t*dy)**2 > radius**2) continue;
        const i = iy * this.width + ix;
        const value = stroke.tool === "erase" ? 0 : (this.base[i] === 2 && this.includeShadow ? 2 : 1);
        this.count += Number(value !== 0) - Number(this.pixels[i] !== 0);
        this.pixels[i] = value;
      }
    }
    return [left, top, right + 1, bottom + 1];
  }

  startStroke(tool, diameter, point) {
    const stroke = {tool, diameter, points: [point]};
    this.strokes.push(stroke);
    return this.segment(stroke, point, point);
  }

  extendStroke(point) {
    const stroke = this.strokes.at(-1), last = stroke.points.at(-1);
    if (last[0] === point[0] && last[1] === point[1]) return null;
    stroke.points.push(point);
    return this.segment(stroke, last, point);
  }

  png() {
    const canvas = document.createElement("canvas");
    canvas.width = this.width;
    canvas.height = this.height;
    const ctx = canvas.getContext("2d");
    const image = ctx.createImageData(this.width, this.height);
    for (let i = 0; i < this.pixels.length; i++) {
      const j = 4 * i, value = this.pixels[i] ? 255 : 0;
      image.data[j] = image.data[j+1] = image.data[j+2] = value;
      image.data[j+3] = 255;
    }
    ctx.putImageData(image, 0, 0);
    return canvas.toDataURL("image/png");
  }
}

function pointRemovalControls() {
  return `<div id="removal-point" hidden>
    <p class="form-help" id="removal-point-status" role="status"></p>
    <div id="removal-adjust" hidden>
      <label class="check-option"><input type="checkbox" name="include_shadow" checked>包含投影</label>
      <div class="segmented removal-tools" role="group" aria-label="蒙版工具">
        <button type="button" class="mode active" data-mask-tool="pick" aria-pressed="true">点选人物</button>
        <button type="button" class="mode" data-mask-tool="add" aria-pressed="false">画笔添加</button>
        <button type="button" class="mode" data-mask-tool="erase" aria-pressed="false">画笔擦除</button>
      </div>
      <label class="removal-brush" hidden>画笔直径（原图 px）<input type="range" name="brush_size" min="1" max="100" value="9"><output>9</output></label>
      <div class="removal-history"><button type="button" class="text-btn" id="removal-undo">撤销一笔</button><button type="button" class="text-btn" id="removal-reset">重置画笔</button></div>
    </div>
  </div>`;
}

class PointRemovalEditor {
  constructor(form, overlay, canvas, getPicture, paint) {
    this.form = form;
    this.overlay = overlay;
    this.canvas = canvas;
    this.getPicture = getPicture;
    this.paint = paint;
    this.version = 0;
    this.reset();
    for (const button of $$("[data-mask-tool]", form))
      button.onclick = () => { this.tool = button.dataset.maskTool; paint(); };
    form.elements.include_shadow.onchange = () => {
      this.mask.includeShadow = form.elements.include_shadow.checked;
      this.mask.rebuild();
      paint();
    };
    form.elements.brush_size.oninput = () => {
      $(".removal-brush output", form).textContent = form.elements.brush_size.value;
    };
    $("#removal-undo", form).onclick = () => {
      this.mask.strokes.pop();
      this.mask.rebuild();
      paint();
    };
    $("#removal-reset", form).onclick = () => {
      this.mask.strokes.length = 0;
      this.mask.rebuild();
      paint();
    };
  }

  reset() {
    ++this.version;
    this.proposal = this.mask = this.pointerId = this.point = null;
    this.coarse = this.uncertainShadow = false;
    this.loading = false;
    this.tool = "pick";
  }

  async propose(point) {
    this.reset();
    const version = this.version, form = this.form, image = this.getPicture();
    const current = () => this.version === version && form.isConnected && dialog.open;
    this.loading = true;
    this.point = point;
    formError("");
    this.paint();
    try {
      const source = removalSourcePayload(form);
      const instruction = form.elements.instruction?.value.trim();
      if (instruction) source.instruction = instruction;
      const {proposal} = await post("/api/edits/remove/propose", {...source, point_xy: point});
      if (!current()) return;
      const sha = source[source.frame + "_sha256"];
      if (!proposal?.proposal_id || !proposal.source_sha256 || (sha && sha !== proposal.source_sha256) ||
          point.some((value, i) => value !== proposal.point_xy?.[i]) ||
          !["none", "proposed"].includes(proposal.shadow_status) ||
          !proposal.subject_mask?.startsWith("data:image/png;base64,") ||
          (proposal.shadow_status !== "none" && !proposal.shadow_mask?.startsWith("data:image/png;base64,")))
        throw new Error("点选蒙版与当前输入不匹配，请重新点选。");
      const {naturalWidth: w, naturalHeight: h} = image;
      const [subject, shadow] = await Promise.all([readRemovalPixels(proposal.subject_mask, w, h),
        proposal.shadow_status === "none" ? null : readRemovalPixels(proposal.shadow_mask, w, h)]);
      if (!current()) return;
      if (!subject[point[1] * w + point[0]] || !subject.includes(0))
        throw new Error("未选中人物，请在人物内部重新点选。");
      this.mask = new PointRemovalMask(w, h, subject, shadow);
      this.proposal = {point_xy: point, source_sha256: proposal.source_sha256, proposal_id: proposal.proposal_id};
      this.coarse = proposal.needs_manual_refinement === true;
      this.uncertainShadow = proposal.shadow_details?.decision && !["none", "clear"].includes(proposal.shadow_details.decision);
      if (this.coarse) this.tool = "erase";
      $("#reload-removal", form).hidden = true;
      const margin = proposal.recommended_padding_px;
      if (this.userPadding === undefined && Number.isInteger(margin) && margin >= 0 && margin <= 32)
        form.elements.padding_px.value = margin;
    } catch (error) {
      if (current()) {
        this.point = null;
        this.tool = "add";
        if (error.status === 409) $("#reload-removal", form).hidden = false;
        formError(error instanceof TypeError ? "无法连接本地工作台，请检查服务后重试。" :
          error.name === "EncodingError" ? "点选蒙版无法读取，请重新点选。" : error.message);
      }
    } finally {
      if (current()) { this.loading = false; this.paint(); }
    }
  }

  render(padding) {
    const {form, mask} = this, reusing = form.dataset?.reuseDraw === "true";
    const available = !reusing && state.config.point_removal_available;
    if (!available && this.tool === "pick") this.tool = "add";
    const status = this.loading ? "Gemini 正在分割点选人物和投影…" :
      reusing ? "画笔调整上次的最终蒙版。保存时复用原始生成图，无需再次调用模型。" :
      !available ? "配置 Gemini 密钥即可点选人物。也可用画笔绘制选区。" :
      !this.proposal ? "点选人物以请求 Gemini 预览，或直接用画笔绘制选区。" :
      this.coarse ? "仅有人物粗框。请用画笔校正边缘并核对投影后再移除。" :
      this.uncertainShadow ? "人物已选中。投影待人工核对，可用画笔补选。" :
      mask.hasShadow ? "检查人物与投影。可用画笔调整，或再次点选人物。" : "未找到明确投影。可用画笔补充选区，或再次点选人物。";
    const statusEl = $("#removal-point-status", form);
    if (statusEl.dataset.message !== status) { statusEl.dataset.message = status; statusEl.textContent = status; }
    $("#removal-adjust", form).hidden = !this.getPicture();
    form.elements.include_shadow.checked = Boolean(mask?.includeShadow);
    form.elements.include_shadow.disabled = !mask?.hasShadow;
    for (const button of $$("[data-mask-tool]", form)) {
      const active = button.dataset.maskTool === this.tool;
      button.disabled = button.dataset.maskTool === "pick" ? !available : this.loading;
      button.setAttribute("aria-pressed", String(active));
      button.classList.toggle("active", active);
    }
    $(".removal-brush", form).hidden = this.tool === "pick";
    $("#removal-undo", form).disabled = $("#removal-reset", form).disabled = !mask?.strokes.length;
    this.canvas.hidden = !mask || padding === null;
    if (!this.canvas.hidden) paintRemovalMask(this.canvas, mask.pixels, padding, true);
    this.overlay.innerHTML = (this.point
      ? `<circle class="removal-picked" cx="${this.point[0]+0.5}" cy="${this.point[1]+0.5}" r="2"/>` : "")
      + '<circle class="removal-tip" visibility="hidden"/>';
    return Boolean(mask && mask.count > 0 && mask.count < mask.pixels.length && !this.loading);
  }

  location(event) {
    const image = this.getPicture();
    return removalPixelAt(event, image, image.naturalWidth, image.naturalHeight);
  }

  pointerDown(event) {
    if (this.pointerId !== null) return;
    const point = this.location(event);
    if (this.tool === "pick") {
      if (state.config.point_removal_available) this.propose(point);
      return;
    }
    if (this.loading) return;
    if (!this.mask) {
      if (this.tool !== "add") return;
      const {naturalWidth: w, naturalHeight: h} = this.getPicture();
      this.mask = new PointRemovalMask(w, h, new Uint8Array(w * h));
      formError("");
      this.paint();
    }
    this.pointerId = event.pointerId;
    this.overlay.setPointerCapture(event.pointerId);
    const dirty = this.mask.startStroke(this.tool, Number(this.form.elements.brush_size.value), point);
    this.updateStroke(dirty);
  }

  updateStroke(dirty) {
    if (!dirty) return;
    const padding = this.form.elements.padding_px.valueAsNumber;
    if (!Number.isInteger(padding) || padding < 0 || padding > 32) return;
    paintRemovalMask(this.canvas, this.mask.pixels, padding, true, dirty);
    const inpaintReady = this.form.dataset?.reuseDraw === "true" || state.config.gemini_removal_available === true;
    this.form.querySelector("[type=submit]").disabled = !inpaintReady || !this.mask.count || this.mask.count === this.mask.pixels.length;
    $("#removal-undo", this.form).disabled = $("#removal-reset", this.form).disabled = false;
  }

  pointerMove(event) {
    if (!this.mask || this.tool === "pick") return;
    const point = this.location(event), tip = $(".removal-tip", this.overlay);
    if (tip) {
      tip.setAttribute("cx", point[0] + 0.5);
      tip.setAttribute("cy", point[1] + 0.5);
      tip.setAttribute("r", Number(this.form.elements.brush_size.value) / 2);
      tip.setAttribute("visibility", "visible");
    }
    if (event.pointerId === this.pointerId) this.updateStroke(this.mask.extendStroke(point));
  }

  payload() {
    if (!this.mask || !this.mask.count || this.mask.count === this.mask.pixels.length)
      throw new Error("请先确认有效的人物选区。");
    if (!this.proposal) return {mask_image: this.mask.png()};
    return {mask_image: this.mask.png(), point_selection: {...this.proposal,
      include_shadow: this.mask.includeShadow, adjusted: this.mask.strokes.length > 0}};
  }
}
;
"use strict";

// The mask uses source-image pixels and half-open boxes, including at the right and bottom edges.
function removalBoxValid(box, width, height) {
  return Array.isArray(box) && box.length === 4 && box.every(Number.isInteger) &&
    box[0] >= 0 && box[1] >= 0 && box[0] < box[2] && box[1] < box[3] &&
    box[2] <= width && box[3] <= height;
}

function removalOwnedBoxes(objects, id) {
  const selected = new Set([id]);
  for (let previous = 0; previous !== selected.size;) {
    previous = selected.size;
    for (const object of objects) {
      if (selected.has(object.owner_id)) selected.add(object.id);
    }
  }
  return objects.filter(object => selected.has(object.id)).map(object => object.bbox_xyxy);
}

// Square dilation in two sliding-window passes. A PNG mask can have disconnected islands.
function paintRemovalMask(canvas, mask, padding, pointMode = false, dirty) {
  const {width, height} = canvas;
  const [x0, y0, x1, y1] = dirty || [0, 0, width, height];
  const left = Math.max(0, x0-padding), right = Math.min(width, x1+padding);
  const top = Math.max(0, y0-padding), bottom = Math.min(height, y1+padding);
  const w = right-left, h = bottom-top;
  const firstRow = Math.max(0, top-padding), lastRow = Math.min(height, bottom+padding);
  const ctx = canvas.getContext("2d");
  const overlay = ctx.createImageData(w, h);
  const person = [118,219,239,155], shadow = [255,168,68,160], border = [224,229,228,140];
  let rows;
  if (padding) {
    rows = new Uint8Array((lastRow-firstRow) * w);
    for (let y = firstRow; y < lastRow; y++) {
      const offset = y * width;
      let count = 0;
      for (let x = Math.max(0, left-padding); x < Math.min(left+padding, width); x++) count += mask[offset+x];
      for (let x = left; x < right; x++) {
        if (x + padding < width) count += mask[offset+x+padding];
        rows[(y-firstRow)*w+x-left] = count > 0;
        if (x >= padding) count -= mask[offset+x-padding];
      }
    }
  }
  const columns = new Uint16Array(w);
  for (let y = firstRow; y < bottom + padding; y++) {
    const outY = y-padding;
    for (let x = left; x < right; x++) {
      const column = x-left;
      if (padding && y < lastRow) columns[column] += rows[(y-firstRow)*w+column];
      if (outY >= top) {
        const value = mask[outY*width+x];
        if (value || columns[column]) {
          const colour = !pointMode || value === 1 ? person : value === 2 ? shadow : border;
          overlay.data.set(colour, ((outY-top)*w+column)*4);
        }
      }
      if (padding && outY-padding >= firstRow) columns[column] -= rows[(outY-padding-firstRow)*w+column];
    }
  }
  ctx.putImageData(overlay, left, top);
}

function hasRemovalEditor(config) {
  return Object.hasOwn(config, "gemini_removal_available");
}

function canRefineRemoval(c) {
  return Boolean(c?.removal?.draw_reusable && c.removal.input_annotations_sha256 && c.mask_url);
}

function removalSourceLinks(c) {
  if (!c.removal) return "";
  const available = (id) => id && id !== c.id && state.cases.some(item => item.id === id);
  const links = [];
  if (available(c.parent_case_id)) {
    links.push(`<button type="button" class="text-btn" data-case="${h(c.parent_case_id)}">${icon("left")}打开移除前的案例</button>`);
  }
  const root = c.generation_origin?.case_id;
  if (root !== c.parent_case_id && available(root)) {
    links.push(`<button type="button" class="text-btn" data-case="${h(root)}">${icon("scene")}打开生成底图</button>`);
  }
  return links.length ? `<div class="removal-sources">${links.join("")}</div>` : "";
}

const pendingRestores = new Set();
async function restoreInsertion(c, button) {
  if (!c?.restore_target_id || pendingRestores.has(c.id)) return;
  pendingRestores.add(c.id);
  button.disabled = true;
  try {
    const {case: saved} = await post("/api/edits/remove", {
      provider: "restore_source", frame: "after", case_id: c.id, target_id: c.restore_target_id,
      after_sha256: c.after_sha256, annotation_revision: c.label_revision || null,
    });
    if (!saved?.id) throw new Error("服务返回了无效的数据，请刷新后重试。");
    state.cases = [saved, ...state.cases.filter(item => item.id !== saved.id)];
    if (state.activeId === c.id && state.route === "workspace") selectCase(saved.id);
    else render();
    toast("移除结果已保存，可点击「滑动对比」查看变化。");
  } catch (error) {
    toast(error.message);
  } finally {
    pendingRestores.delete(c.id);
    button.disabled = false;
    if (state.activeId === c.id && state.route === "workspace") render();
  }
}

function openRemovalEditor(c, tabs, sources, syncUploadField, reuseDraw = false) {
  reuseDraw = reuseDraw && canRefineRemoval(c);
  const coordinates = ["左 X", "上 Y", "右 X", "下 Y"].map((label, i) =>
    `<label>${label}<input class="input" type="number" name="edge${i}" min="0" step="1" required></label>`).join("");
  modal(reuseDraw ? "调整上次选区" : "移除对象", `${tabs}<form id="removal-editor">
    <div class="removal-grid">
      <figure class="removal-preview">
        <div class="removal-stage">
          <p class="fine" id="removal-load" role="status">正在读取截图…</p>
          <div class="removal-bounds" hidden>
            <img alt="用于移除对象的输入画面" draggable="false">
            <canvas hidden aria-hidden="true"></canvas>
            <svg preserveAspectRatio="none" aria-label="拖动绘制移除区域"></svg>
          </div>
        </div>
        <figcaption><span class="removal-key" id="removal-area-key"><i></i>修复区域</span>
          <span id="removal-point-key" hidden><span class="removal-key"><i></i>人物</span><span class="removal-key shadow"><i></i>投影</span><span class="removal-key padding" hidden><i></i>扩展区域</span></span>
          <code id="removal-size"></code></figcaption>
      </figure>
      <div class="removal-controls">
        ${sources}
        <p class="form-help"><span>云端修复模型</span> · <code data-i18n-skip>${h((reuseDraw && c.removal.model) || state.config.agents?.removal || state.config.gemini_image_model || "Gemini")}</code></p>
        ${state.config.gemini_removal_available || reuseDraw ? "" : '<p class="form-help removal-setup"><button type="button" class="text-btn" data-act="api-settings">打开 API 与模型设置</button></p>'}
        <label>删除指令（可选）<textarea class="input" name="instruction" rows="2" maxlength="2000" placeholder="描述要删除的对象和需要保留的细节"></textarea></label>
        <label>模型参考范围<select name="context_mode">
          <option value="auto">自动（有指令时参考整图）</option>
          <option value="local">局部放大与蒙版</option>
          <option value="full">整幅截图</option>
        </select></label>
        <label>移除区域<select name="region"></select></label>
        ${pointRemovalControls()}
        <div id="removal-manual"><p class="fine">在画面上拖出矩形，或输入原图像素坐标。</p><div class="box-inputs">${coordinates}</div></div>
        <p class="form-help" id="removal-owned" hidden>蒙版包含此对象及其关联对象。</p>
        <div id="removal-file" hidden><label>蒙版 PNG<input class="input" type="file" name="mask_image" accept="image/png"></label>
          <p class="fine">蒙版须与输入图像同尺寸。白色标出要移除的像素，黑色或透明区域保留。</p></div>
        <label>蒙版向外扩展（px）<input class="input" type="number" name="padding_px" min="0" max="32" step="1" value="0" required></label>
        ${reuseDraw ? '<label class="check-option"><input name="match_boundary" type="checkbox">匹配选区边缘色调</label>' : ""}
      </div>
    </div>
    ${modelProgress(reuseDraw ? "正在合成调整后的选区…" : "正在修复所选区域…")}${formEnd(reuseDraw ? "保存调整结果" : "移除并保存")}
    <button type="button" class="text-btn" id="reload-removal" hidden>重新载入输入图像与标注</button>
  </form>`);
  const form = $("#removal-editor");
  if (c) {
    form.dataset.caseId = c.id;
    form.dataset.beforeSha256 = c.before_sha256 || "";
    form.dataset.afterSha256 = c.after_sha256 || "";
    form.dataset.annotationRevision = c.label_revision || "";
  }
  const fields = form.elements;
  fields.context_mode.onchange = () => { fields.instruction.required = fields.context_mode.value === "full"; };
  const submit = $('[type=submit]', form);
  const bounds = $(".removal-bounds", form);
  const overlay = $("svg", bounds);
  const canvas = $("canvas", bounds);
  const loader = $("#removal-load", form);
  const inputs = $$("#removal-manual input", form);
  let picture = null, maskPixels = null, savedObjects = [], sourceVersion = 0, maskVersion = 0;
  let drag = null, manualPadding = "0";
  fields.frame.value = reuseDraw ? "before" : c ? "after" : "upload";
  if (reuseDraw) {
    form.dataset.reuseDraw = "true";
    form.dataset.featherPx = String(c.removal.feather_px ?? 0);
    fields.frame.disabled = true;
    fields.instruction.value = c.instruction;
    fields.instruction.readOnly = true;
    fields.context_mode.value = "full";
    fields.context_mode.disabled = true;
    fields.match_boundary.checked = c.removal.boundary_color_mode !== "model";
  }
  const pointEditor = new PointRemovalEditor(form, overlay, canvas, () => picture, paint);
  form.pointRemoval = pointEditor;
  form.addEventListener("keydown", event => {
    if (fields.region.value === "point" && event.target.tagName === "INPUT" && event.key === "Enter")
      event.preventDefault();
  });

  function selectedBoxes() {
    if (fields.region.value.startsWith("id:")) return removalOwnedBoxes(savedObjects, fields.region.value.slice(3));
    return fields.region.value === "box" ? [inputs.map(input => input.valueAsNumber)] : [];
  }

  function paint() {
    const inpaintReady = reuseDraw || state.config.gemini_removal_available === true;
    const boxMode = fields.region.value === "box", maskMode = fields.region.value === "mask";
    const pointMode = fields.region.value === "point";
    const boxes = selectedBoxes();
    const padding = fields.padding_px.valueAsNumber;
    const validPadding = Number.isInteger(padding) && padding >= 0 && padding <= 32;
    const width = picture?.naturalWidth, height = picture?.naturalHeight;
    const validBoxes = boxes.length > 0 && boxes.every(box => removalBoxValid(box, width, height));
    $("#removal-manual", form).hidden = !boxMode;
    inputs.forEach(input => { input.disabled = !boxMode; });
    $("#removal-file", form).hidden = !maskMode;
    $("#removal-point", form).hidden = !pointMode;
    $("#removal-area-key", form).hidden = pointMode;
    $("#removal-point-key", form).hidden = !pointMode;
    $("#removal-point-key .padding", form).hidden = !validPadding || !padding;
    $("#removal-owned", form).hidden = boxes.length < 2;
    fields.mask_image.disabled = !maskMode;
    fields.mask_image.required = maskMode;
    overlay.style.cursor = maskMode ? "default" : "crosshair";
    overlay.setAttribute("aria-label", pointMode ? "点选人物或调整蒙版" : "拖动绘制移除区域");
    if (pointMode) {
      const valid = pointEditor.render(validPadding ? padding : null);
      submit.disabled = !inpaintReady || !picture || !valid || !validPadding || busy;
      return;
    }
    submit.disabled = !inpaintReady || busy || !picture || !validPadding || (maskMode ? !maskPixels : !validBoxes);
    canvas.hidden = !maskMode || !maskPixels || !validPadding;
    if (!canvas.hidden) paintRemovalMask(canvas, maskPixels, padding);
    const rect = ([x, y, right, bottom]) => `<rect x="${x}" y="${y}" width="${right - x}" height="${bottom - y}"/>`;
    const padded = validBoxes && validPadding ? boxes.map(([x, y, r, b]) =>
      [Math.max(0, x-padding), Math.max(0, y-padding), Math.min(width, r+padding), Math.min(height, b+padding)]) : [];
    overlay.innerHTML = validBoxes
      ? `<g class="removal-mask">${padded.map(rect).join("")}</g><g class="removal-edges">${boxes.map(rect).join("")}</g>` : "";
  }

  async function loadMask() {
    const version = ++maskVersion;
    maskPixels = null;
    formError("");
    paint();
    const file = fields.mask_image.files[0];
    if (!picture || !file || fields.region.value !== "mask") return;
    try {
      if (file.type !== "image/png") throw new Error("请选择 PNG 蒙版。");
      const binary = await readRemovalPixels(await asDataURL(validateUpload(file)), picture.naturalWidth, picture.naturalHeight);
      if (version !== maskVersion || !form.isConnected) return;
      if (!binary.includes(0) || !binary.includes(1)) throw new Error("蒙版须包含要移除和要保留的像素。");
      maskPixels = binary;
      paint();
    } catch (error) {
      if (version === maskVersion && form.isConnected) formError(error.name === "EncodingError" ? "图片无法读取。" : error.message);
    }
  }

  async function loadSource() {
    const version = ++sourceVersion;
    ++maskVersion;
    pointEditor.reset();
    picture = maskPixels = drag = null;
    savedObjects = [];
    fields.mask_image.value = "";
    $("#reload-removal", form).hidden = true;
    inputs.forEach(input => { input.value = ""; });
    syncUploadField(form);
    formError("");
    bounds.hidden = true;
    loader.hidden = false;
    $("#removal-size", form).textContent = "";
    const frame = fields.frame.value;
    fields.region.replaceChildren(new Option("绘制矩形", "box"), new Option("上传蒙版 PNG", "mask"));
    if (state.config.point_removal_model || reuseDraw) {
      fields.region.prepend(new Option(reuseDraw ? "调整上次选区" : "点选人物与投影", "point"));
      fields.region.value = reuseDraw || state.config.point_removal_available ? "point" : "box";
    }
    if (reuseDraw) fields.region.disabled = true;
    syncPadding();
    paint();
    if (frame === "upload" && !fields.source_image.files.length) {
      loader.textContent = "选择一张截图以框定移除区域。";
      return;
    }
    loader.textContent = "正在读取截图…";
    try {
      const image = new Image();
      image.src = frame === "upload" ? await asDataURL(validateUpload(fields.source_image.files[0]))
        : mediaUrl(frame === "after" ? c.after_url : c.before_url);
      await image.decode();
      if (version !== sourceVersion || !form.isConnected) return;
      const w = image.naturalWidth, ht = image.naturalHeight;
      if (w * ht > 16_000_000) throw new Error("图片最多 1600 万像素。");
      picture = image;
      if (reuseDraw) {
        const saved = await readRemovalPixels(mediaUrl(c.mask_url), w, ht);
        if (version !== sourceVersion || !form.isConnected) return;
        if (!saved.includes(1) || !saved.includes(0)) throw new Error("无法读取已保存的选区。");
        pointEditor.mask = new PointRemovalMask(w, ht, saved);
        pointEditor.tool = "add";
      }
      const candidate = value => ["vlm_estimate", "model_detection"].includes(value);
      if (frame === "after" && (c.has_object_reference ?? c.ground_truth) === true && !candidate(c.annotation_source)) {
        savedObjects = objectList(c).filter(object => object.id && !candidate(object.source) &&
          !candidate(object.bbox_source) && removalBoxValid(object.bbox_xyxy, w, ht));
        for (const object of savedObjects) {
          const option = new Option(`${object.category} · ${object.id}`, "id:" + object.id);
          option.dataset.i18nSkip = "";
          fields.region.add(option);
        }
        if (savedObjects.length && fields.region.value !== "point") fields.region.value = "id:" + savedObjects[0].id;
      }
      const previousImage = $("img", bounds);
      image.alt = "用于移除对象的输入画面";
      image.draggable = false;
      previousImage.replaceWith(image);
      overlay.setAttribute("viewBox", `0 0 ${w} ${ht}`);
      canvas.width = w;
      canvas.height = ht;
      inputs.forEach((input, i) => { input.max = i % 2 ? ht : w; });
      $("#removal-size", form).textContent = `${w} × ${ht} px`;
      loader.hidden = true;
      bounds.hidden = false;
      paint();
    } catch (error) {
      if (version === sourceVersion && form.isConnected) {
        formError(error.name === "EncodingError" ? "无法读取图片。" : error.message);
        loader.textContent = "请选择可解码的单帧截图。";
      }
    }
  }

  function point(event) {
    const b = overlay.getBoundingClientRect();
    const clamp = (n, max) => Math.max(0, Math.min(max, Math.round(n)));
    return [clamp((event.clientX - b.left) * picture.naturalWidth / b.width, picture.naturalWidth),
      clamp((event.clientY - b.top) * picture.naturalHeight / b.height, picture.naturalHeight)];
  }
  function dragTo(event) {
    draftChanged = true;
    const [x, y] = point(event), [a, b] = drag.start;
    fields.region.value = "box";
    [Math.min(a, x), Math.min(b, y), Math.max(a, x), Math.max(b, y)]
      .forEach((value, i) => { inputs[i].value = value; });
    paint();
  }
  overlay.onpointerdown = event => {
    if (busy || !picture || fields.region.value === "mask" || drag || event.button !== 0) return;
    if (fields.region.value === "point") { pointEditor.pointerDown(event); return; }
    drag = {id: event.pointerId, start: point(event)};
    overlay.setPointerCapture(event.pointerId);
    formError("");
  };
  overlay.onpointermove = event => {
    if (!busy && picture && fields.region.value === "point") pointEditor.pointerMove(event);
    if (drag?.id === event.pointerId) dragTo(event);
  };
  overlay.onpointerup = event => {
    if (pointEditor.pointerId === event.pointerId) {
      pointEditor.pointerMove(event);
      pointEditor.pointerId = null;
      return;
    }
    if (drag?.id !== event.pointerId) return;
    dragTo(event);
    drag = null;
  };
  overlay.onlostpointercapture = () => { drag = null; pointEditor.pointerId = null; };
  overlay.onpointerleave = () => { $(".removal-tip", overlay)?.setAttribute("visibility", "hidden"); };
  fields.frame.onchange = fields.source_image.onchange = loadSource;
  function syncPadding() {
    fields.padding_px.value = fields.region.value === "point" ? (pointEditor.userPadding ?? "0") : manualPadding;
  }
  fields.region.onchange = () => { pointEditor.reset(); drag = null; syncPadding(); loadMask(); };
  fields.mask_image.onchange = loadMask;
  fields.padding_px.oninput = () => {
    if (fields.region.value === "point") pointEditor.userPadding = fields.padding_px.value;
    else manualPadding = fields.padding_px.value;
    paint();
  };
  for (const input of inputs) input.oninput = paint;
  $("#reload-removal", form).onclick = async () => {
    try {
      await refresh();
      if (form.isConnected && dialog.open) editModal("remove", reuseDraw);
    } catch (error) { formError(error.message); }
  };
  loadSource();
}

function removalSourcePayload(form) {
  const fields = form.elements, frame = fields.frame.value;
  const payload = {frame};
  if (frame === "upload") payload.source_image = $("img", form).src;
  else {
    payload.case_id = form.dataset.caseId;
    payload[frame + "_sha256"] = form.dataset[frame + "Sha256"] || undefined;
    if (frame === "after") payload.annotation_revision = form.dataset.annotationRevision || null;
  }
  return payload;
}

async function submitRemovalEditor(form) {
  const fields = form.elements;
  const payload = {...removalSourcePayload(form), provider: "gemini", padding_px: fields.padding_px.valueAsNumber};
  const instruction = fields.instruction?.value.trim();
  if (instruction) payload.instruction = instruction;
  if (form.dataset.reuseDraw === "true") {
    payload.reuse_draw = true;
    payload.feather_px = Number(form.dataset.featherPx || 0);
    if (fields.match_boundary) payload.boundary_color_mode = fields.match_boundary.checked ? "source_match" : "model";
  }
  if (fields.context_mode && fields.context_mode.value !== "auto") payload.context_mode = fields.context_mode.value;
  if (fields.region.value.startsWith("id:")) payload.target_id = fields.region.value.slice(3);
  else if (fields.region.value === "point") Object.assign(payload, form.pointRemoval.payload());
  else if (fields.region.value === "mask") payload.mask_image = await asDataURL(validateUpload(fields.mask_image.files[0]));
  else payload.bbox_xyxy = [0, 1, 2, 3].map(i => fields["edge" + i].valueAsNumber);
  try {
    return await postModelEdit(form, "/api/edits/remove", payload);
  } catch (error) {
    if (error.status === 409) {
      $("#reload-removal", form).hidden = false;
      if (fields.region.value === "point") form.pointRemoval.reset();
    }
    if (error instanceof TypeError) throw new Error("无法连接本地工作台，请检查服务后重试。");
    throw error;
  }
}

function removalReport(c) {
  if (!c.removal || !c.pixel_checks) return "";
  const mask = mediaUrl(c.mask_url);
  const selection = mediaUrl(c.selection_url);
  const checks = c.pixel_checks;
  const rows = [c.removal.method === "restore_source" ? ["移除方式", "还原添加前的画面"] : ["修复模型", c.removal.model],
    ["蒙版像素", checks.allowed_pixels],
    ["已改变像素", checks.changed_pixels], ["蒙版外改变像素", checks.outside_changed_pixels]];
  if (Number.isInteger(c.removal.inference_calls)) rows.push(["本次修复出图次数", c.removal.inference_calls]);
  if (c.removal.context_mode) rows.push(["模型参考范围", c.removal.context_mode === "full" ? "整幅截图" : "局部放大与蒙版"]);
  return `<section class="intent-report"><div class="minor-title">移除校验</div>
    <dl class="meta-list">${rows.map(([label, value]) => `<dt>${label}</dt><dd>${h(value ?? "—")}</dd>`).join("")}</dl>
    ${mask ? `<a class="text-btn" href="${h(mask)}" download="removal-mask.png">${icon("download")}下载移除蒙版</a>` : ""}
    ${selection ? `<a class="text-btn" href="${h(selection)}" download="removal-selection.png">${icon("download")}下载扩展前的选区</a>` : ""}</section>`;
}
;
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
;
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
;
"use strict";

FrameI18n.add({
  "PUBG 专项验证": "PUBG validation", "生成后验证 PUBG 指令与实机画面": "Validate the PUBG brief and gameplay after generation",
  "使用一次视觉复查，无需重绘。": "Uses one visual review, with no extra draw.",
  "用户指令完成度": "User brief", "真实游玩画面": "Gameplay fidelity", "HUD 重复": "Duplicate HUD",
  "HUD 位置": "HUD placement", "镜头尺度": "Camera scale", "符合": "Pass", "发现问题": "Fail",
  "证据不足": "Inconclusive", "可见证据": "Visual evidence", "实机对照图": "Gameplay reference",
  "执行专项验证": "Run validation", "正在对照指令和实机画面…": "Checking the brief and gameplay…",
  "正在读取专项验证记录…": "Loading the saved validation…", "暂无专项验证记录。": "This frame has no validation yet.",
  "重新读取记录": "Reload saved validation", "原始指令": "Original brief", "验证模型": "Verifier",
  "报告与当前成图不匹配，请重新打开。": "The report belongs to another frame. Reopen this check.",
  "验证未完成": "Validation unavailable", "打开证据原图": "Open full-resolution frame", "放大定位证据": "Inspect evidence on the frame",
});

const pubgValidations = new Map();
const pubgVerdicts = {pass: "符合", fail: "发现问题", uncertain: "证据不足"};
const pubgDimensions = {hud_duplicate: "HUD 重复", hud_position: "HUD 位置", camera_scale: "镜头尺度"};

function mentionsPubg(text) {
  if (typeof text !== "string") return false;
  const normalized = text.normalize("NFKC").toLowerCase();
  for (const match of normalized.matchAll(/(?<![a-z0-9])(?:pubg|playerunknown['’]?s\s+battlegrounds)(?![a-z0-9])|绝地求生|絕地求生|绝地大逃杀|吃鸡/g)) {
    if (!/(?:不(?:是|要|用)|排除|避免|\b(?:not|no|avoid|without)\s+(?:a\s+)?)\s*$/.test(normalized.slice(0,match.index))) return true;
  }
  return false;
}

function isPubgCase(c) {
  const origin = c.generation || c.generation_origin;
  if (origin?.page_plan_override?.game) return origin.page_plan?.game === "pubg";
  return [c.generation?.prompt, c.generation_origin?.prompt, c.instruction, c.title].some(mentionsPubg);
}

function pubgState(c) {
  const key = JSON.stringify([packId, c.id, c.after_sha256, state.config.agents?.recheck]);
  if (!pubgValidations.has(key)) pubgValidations.set(key, {open:false, busy:false, report:null, error:""});
  return pubgValidations.get(key);
}

function bindPubgReport(c, report) {
  if (report.case_id !== c.id || report.after_sha256 !== c.after_sha256 ||
      !Object.hasOwn(pubgVerdicts, report.intent?.status) || !Object.hasOwn(pubgVerdicts, report.fidelity?.status))
    throw new Error("报告与当前成图不匹配，请重新打开。");
  return report;
}

function validPubgBox(value) {
  return Array.isArray(value) && value.length === 4 && value.every(x => Number.isInteger(x) && x >= 0 && x <= 1000)
    && value[0] < value[2] && value[1] < value[3];
}

function pubgEvidence(c, evidence, check, expanded = false) {
  const items = Array.isArray(evidence) ? evidence : [];
  if (!items.length) return "";
  const url = mediaUrl(c.after_url);
  const boxes = items.map((e, index) => {
    if (!validPubgBox(e?.box_1000)) return "";
    const [x,y,r,b] = e.box_1000;
    return `<span class="pubg-box" style="left:${x/10}%;top:${y/10}%;width:${(r-x)/10}%;height:${(b-y)/10}%"><b>${index+1}</b></span>`;
  }).join("");
  const list = items.map(e => `<li><strong data-i18n-skip>${h(e.component || "")}</strong>
    <small data-i18n-skip>${h(e.region || "")}</small><p data-i18n-skip>${h(e.observation || "")}</p></li>`).join("");
  const image = `<img src="${h(url)}" loading="lazy" alt="">${boxes}`;
  const preview = expanded ? `<div class="pubg-evidence-image">${image}</div>`
    : `<button type="button" class="pubg-evidence-image" data-expand-pubg="${h(check)}" aria-label="放大定位证据">${image}</button>`;
  return `${boxes && url ? preview : ""}
    <ol class="pubg-evidence">${list}</ol>`;
}

function pubgBadge(status) {
  const verdict = Object.hasOwn(pubgVerdicts, status) ? status : "uncertain";
  return `<small class="pubg-verdict ${verdict}" data-verdict="${verdict}">${h(pubgVerdicts[verdict])}</small>`;
}

function pubgReportView(c, report) {
  const primary = [["intent","用户指令完成度"],["fidelity","真实游玩画面"]].map(([key,title]) => {
    const result = report[key];
    return `<section class="pubg-axis" data-pubg-axis="${key}"><h4><span>${title}</span>${pubgBadge(result.status)}</h4>
      <p data-i18n-skip>${h(result.reason)}</p></section>`;
  }).join("");
  const checks = Object.entries(pubgDimensions).map(([key,title]) => {
    const result = report.checks?.[key];
    if (!result) return "";
    return `<details class="pubg-check" data-pubg-check="${key}" ${result.status === "fail" ? "open" : ""}>
      <summary><span>${title}</span>${pubgBadge(result.status)}</summary><p data-i18n-skip>${h(result.reason)}</p>
      ${pubgEvidence(c, result.evidence, key)}</details>`;
  }).join("");
  const ref = report.reference;
  const source = typeof ref?.source_url === "string" && /^https?:\/\//i.test(ref.source_url) && safeUrl(ref.source_url);
  return `<div class="pubg-report">${report.status === "unavailable" ? '<p class="fine">验证未完成</p>' : ""}${primary}${checks}
    <dl class="meta-list"><dt>验证模型</dt><dd data-i18n-skip>${h(report.model || "—")}</dd>
    ${ref ? `<dt>实机对照图</dt><dd>${source ? `<a data-i18n-skip href="${h(source)}" target="_blank" rel="noopener noreferrer">${h(ref.title || ref.id)}</a>` : `<span data-i18n-skip>${h(ref.title || ref.id)}</span>`}</dd>` : ""}</dl>
    ${report.brief ? `<details><summary>原始指令</summary><p data-i18n-skip>${h(report.brief)}</p></details>` : ""}</div>`;
}

function pubgPanel(c) {
  if (!c.after_sha256 || !isPubgCase(c)) return "";
  return `<details class="inspector-fold" data-pubg-validation ${pubgState(c).open ? "open" : ""}>
    <summary>PUBG 专项验证${icon("chevron")}</summary><div data-pubg-body></div></details>`;
}

function rememberPubgResult(c, result) {
  const view = pubgState(c);
  view.open = true;
  view.report = result.pubg_validation_report ? bindPubgReport(c, result.pubg_validation_report) : null;
  view.error = String(result.pubg_validation_error || "");
}

function bindPubgPanel() {
  const c = getCase(), panel = $("[data-pubg-validation]");
  if (!c || !panel) return;
  const view = pubgState(c), pack = packId;
  const body = $("[data-pubg-body]", panel);
  const visible = () => panel.isConnected && panel.open && pack === packId && getCase()?.id === c.id && getCase().after_sha256 === c.after_sha256;
  const paint = () => {
    if (!visible()) return;
    body.innerHTML = `${view.report ? pubgReportView(c, view.report) : ""}
      ${view.error ? `<p class="form-error" role="alert">${h(view.error)}</p>` : ""}
      ${view.busy ? `<p class="fine" role="status">${view.busy === "post" ? "正在对照指令和实机画面…" : "正在读取专项验证记录…"}</p>` : ""}
      ${!view.busy && !view.report && !view.error ? '<p class="fine">暂无专项验证记录。</p>' : ""}
      ${!view.busy && (!view.report || view.report.status === "unavailable") && state.config.pubg_validation_available ? '<button class="btn secondary" type="button" data-run-pubg-validation>执行专项验证</button>' : ""}
      ${!view.busy && view.error ? '<button class="text-btn" type="button" data-read-pubg-validation>重新读取记录</button>' : ""}
      ${!state.config.pubg_validation_available && !view.report ? '<button class="text-btn" type="button" data-act="api-settings">打开 API 与模型设置</button>' : ""}`;
    const run = $("[data-run-pubg-validation]", body), reread = $("[data-read-pubg-validation]", body);
    if (run) run.onclick = () => request("post");
    if (reread) reread.onclick = () => request("get");
    for (const button of body.querySelectorAll("[data-expand-pubg]")) button.onclick = () => {
      const key = button.dataset.expandPubg, check = view.report?.checks[key];
      if (!check || !visible()) return;
      const url = mediaUrl(c.after_url);
      modal(pubgDimensions[key], `<section data-pubg-evidence-dialog><p data-i18n-skip>${h(check.reason)}</p>
        ${pubgEvidence(c, check.evidence, key, true)}<a href="${h(url)}" target="_blank" rel="noopener">打开证据原图</a></section>`);
    };
  };
  const request = async method => {
    if (view.busy || !visible()) return;
    view.busy = method;
    if (method === "post") view.error = "";
    paint();
    try {
      const response = method === "get" ? await api("/api/pubg-validation/" + encodeURIComponent(c.id), {cache:"no-store"})
        : await post("/api/pubg-validation", {case_id:c.id, after_sha256:c.after_sha256,
          ...(view.report?.status === "unavailable" ? {retry:true} : {})});
      view.report = response.report ? bindPubgReport(c, response.report) : null;
      if (view.report) view.error = "";
    } catch (err) { view.error = err.message; }
    finally { view.busy = false; }
    if (visible()) paint();
    else if (pack === packId && getCase()?.id === c.id) $("[data-pubg-validation]")?.dispatchEvent(new Event("pubg-update"));
  };
  panel.addEventListener("pubg-update", paint);
  panel.ontoggle = () => {
    if (!panel.isConnected) return;
    view.open = panel.open;
    if (view.open) { paint(); request("get"); }
  };
  if (panel.open) { paint(); request("get"); }
}
;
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
;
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
;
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
;
"use strict";

FrameI18n.add({
  "标注方式": "Annotation mode",
  "自动发现": "Auto-discover",
  "自定义标注": "Custom prompt",
  "沿用预设": "Use preset",
  "标注提示词": "Annotation Prompt",
  "例如，标注行人、车辆、自动售货机，并读取招牌文字。": "For example, mark pedestrians, vehicles and vending machines, and read shop signs.",
  "请填写 1–2000 个字符的标注提示词。": "Enter an annotation prompt of 1–2000 characters.",
  "用视觉模型发现目标和场景文字，可能产生 API 费用。普通 OCR 设置保持不变。":
    "A vision model finds objects and scene text. API charges may apply. Regular OCR settings stay unchanged.",
  "后续编辑沿用此规则。": "Edits inherit these rules.",
  "使用设置中的目标类别和 OCR 引擎。": "Use the target classes and OCR engine from Settings.",
  "新任务的默认标注": "Defaults for new tasks",
  "自动发现和自定义标注单独确定目标类别。普通 OCR 使用下方引擎，现有任务保留原设置。":
    "Auto-discovery and custom prompts choose their own target classes. Regular OCR uses the engine below. Existing tasks keep their settings.",
  "目标类别": "Target classes",
  "所有人物（含 NPC）": "All people, including NPCs",
  "仅行人": "Pedestrians only",
  "仅车辆": "Vehicles only",
  "人物和车辆": "People and vehicles",
  "不检测目标": "No object detection",
  "文字与文字框": "Text and text boxes",
  "HUD 数字复核": "HUD number checks",
  "自适应": "Adaptive",
  "限制复查": "Limited",
  "完整复查": "Full",
  "当前复核方式不可用": "Current review mode unavailable",
  "按证据强弱选择审查模型，优先复用已核验结果。":
    "Reuse verified results when possible and choose the review model based on the evidence.",
  "每张图的 HUD 数字归属最多独立复查 2 批，每批最多 8 项。其他模型调用不受此限制。":
    "Limit independent checks of HUD number ownership to two batches of up to eight fields per image. This limit applies only to those checks.",
  "所有待核验数字都交给独立复查模型，可能增加 API 费用。":
    "Send all outstanding numbers to the independent recheck model. This may increase API charges.",
  "本地 PP-OCR（英文）": "Local PP-OCR (English)",
  "本地 Windows OCR": "Local Windows OCR",
  "云端视觉模型（VLM）": "Cloud vision model (VLM)",
  "当前类别不可用": "Current class unavailable",
  "PP-OCR 不可用": "PP-OCR unavailable",
  "Windows OCR 不可用": "Windows OCR unavailable",
  "VLM 不可用": "VLM unavailable",
  "当前引擎不可用": "Current engine unavailable",
  "请改选可用的 OCR 引擎。": "Choose an available OCR engine.",
  "本地 OCR 仅负责读取文字和定位文字框。HUD 字段归属与目标复核仍可能调用云端模型。":
    "Local OCR reads and locates text. HUD field assignment and object checks may still use cloud models.",
  "检测车辆会额外调用模型，可能产生费用。": "Vehicle detection makes additional model calls that may incur charges.",
  "正在读取标注设置…": "Loading annotation settings…",
  "正在保存标注设置…": "Saving annotation settings…",
  "保存标注设置": "Save annotation settings",
  "已保存，新建任务时生效。": "Saved for new tasks.",
  "标注设置损坏，请检查本机配置。": "Could not read the local annotation settings. Check the configuration file.",
  "请选择可用的目标类别和 OCR 引擎。": "Choose a supported target class and OCR engine.",
  "标注设置正在更新，请稍后重试。": "Annotation settings are being updated. Try again shortly.",
  "当前系统不支持 Windows OCR。": "Windows OCR is unavailable on this system.",
  "未配置本地 PP-OCR 模型。": "Local PP-OCR models are not configured.",
  "任务的标注规则已变化，请刷新。": "Task annotation settings changed. Refresh to continue.",
  "标注设置已在其他窗口更改，请重新读取。": "Annotation settings changed in another window. Reload to continue.",
});

const annotationTargets = {
  people:"所有人物（含 NPC）", players:"仅玩家", pedestrians:"仅行人",
  vehicles:"仅车辆", people_vehicles:"人物和车辆", none:"不检测目标",
};
const annotationEngines = {
  ppocr:"本地 PP-OCR（英文）", windows:"本地 Windows OCR", vlm:"云端视觉模型（VLM）",
};

const annotationModes = {auto:"自动发现", custom:"自定义标注", preset:"沿用预设"};
const hudReviewModes = {adaptive:"自适应", limited:"限制复查", full:"完整复查"};
const hudReviewNotes = {
  adaptive:"按证据强弱选择审查模型，优先复用已核验结果。",
  limited:"每张图的 HUD 数字归属最多独立复查 2 批，每批最多 8 项。其他模型调用不受此限制。",
  full:"所有待核验数字都交给独立复查模型，可能增加 API 费用。",
};

// Older task policies omitted this field and always used the recheck model.
function hudReviewUpdate(area, config) {
  const mode = $("[data-hud-review]", area).value || config.hud_review || "full";
  return config.hud_review || mode !== "full" ? {hud_review:mode} : {};
}

function showHudReviewNote(area, mode) {
  $("[data-hud-review-help]", area).textContent = hudReviewNotes[mode] || "";
}

function annotationRequestFields(request = {mode:"auto"}) {
  const custom = request.mode === "custom";
  return `<div class="annotation-request">
    <label><span>标注方式</span><select name="annotation_mode">
      ${Object.entries(annotationModes).map(([key,name]) =>
        `<option value="${key}"${request.mode === key ? " selected" : ""}>${name}</option>`).join("")}
    </select></label>
    <label data-prompt-field${custom ? "" : " hidden"}><span>标注提示词</span>
      <textarea name="annotation_prompt" class="input" rows="3" maxlength="2000" required${custom ? "" : " disabled"}
        placeholder="例如，标注行人、车辆、自动售货机，并读取招牌文字。">${h(request.prompt || "")}</textarea></label>
    <p class="fine"><span data-discovery-note${request.mode === "preset" ? " hidden" : ""}>用视觉模型发现目标和场景文字，可能产生 API 费用。普通 OCR 设置保持不变。</span>
      <span data-preset-note${request.mode === "preset" ? "" : " hidden"}>使用设置中的目标类别和 OCR 引擎。</span>
      <span>后续编辑沿用此规则。</span></p>
  </div>`;
}

function bindAnnotationRequest(area) {
  const mode = $("[name=annotation_mode]", area);
  if (!mode) return;
  const prompt = $("[name=annotation_prompt]", area);
  const targets = $("[data-targets]", area);
  mode.onchange = () => {
    const preset = mode.value === "preset";
    $("[data-prompt-field]", area).hidden = prompt.disabled = mode.value !== "custom";
    $("[data-discovery-note]", area).hidden = preset;
    $("[data-preset-note]", area).hidden = !preset || !!targets;
    if (targets) targets.closest("label").hidden = !preset;
  };
  mode.onchange();
}

function readAnnotationRequest(area) {
  const mode = $("[name=annotation_mode]", area)?.value;
  if (!mode) return undefined;
  const prompt = mode === "custom" ? $("[name=annotation_prompt]", area).value.trim() : "";
  if (mode === "custom" && (!prompt || [...prompt].length > 2000)) {
    throw new Error(FrameI18n.t("请填写 1–2000 个字符的标注提示词。"));
  }
  return {mode, prompt};
}

function annotationOptions(config) {
  const available = config.available_ocr || [];
  function choices(names, current, unavailable, enabled = Object.keys(names)) {
    const active = Object.keys(names).filter(key => enabled.includes(key));
    const missing = active.includes(current) ? "" :
      `<option value="${h(current || "")}" selected disabled>${unavailable}</option>`;
    return missing + active.map(key =>
      `<option value="${key}"${key === current ? " selected" : ""}>${names[key]}</option>`).join("");
  }
  const missing = new Map([["ppocr","PP-OCR 不可用"],["windows","Windows OCR 不可用"],["vlm","VLM 不可用"]]);
  return `<div class="annotation-options">
    <label><span>目标类别</span><select data-targets>${choices(annotationTargets, config.targets, "当前类别不可用")}</select></label>
    <label><span>文字与文字框</span><select data-ocr-engine>${choices(annotationEngines, config.ocr_engine,
      missing.get(config.ocr_engine) || "当前引擎不可用", available)}</select></label>
    <label><span>HUD 数字复核</span><select data-hud-review>${choices(hudReviewModes,
      config.hud_review || "full", "当前复核方式不可用")}</select></label>
  </div>
  <p class="api-help" data-hud-review-help aria-live="polite"></p>`;
}

function bindAnnotationSettings(panel, setDirty) {
  let snapshot, pending = false, stale = false, dirty = false, refreshQueued = false;
  const find = selector => $(selector, panel);
  function feedback(message, type = "") {
    const node = find("#api-annotations-feedback");
    node.textContent = message;
    node.hidden = !message;
    node.dataset.type = type;
    node.setAttribute("role", type === "error" ? "alert" : "status");
  }
  function sync() {
    const targets = find("[data-targets]"), engine = find("[data-ocr-engine]");
    const review = find("[data-hud-review]");
    dirty = targets.value !== snapshot.targets || engine.value !== snapshot.ocr_engine ||
      hudReviewUpdate(panel, snapshot).hud_review !== snapshot.hud_review;
    const unavailable = !snapshot.available_ocr.includes(engine.value);
    showHudReviewNote(panel, review.value || snapshot.hud_review || "full");
    setDirty(dirty);
    targets.disabled = engine.disabled = review.disabled = pending || stale;
    find("#api-annotations-save").disabled = pending || stale || !dirty || unavailable ||
      !Object.hasOwn(annotationTargets,targets.value);
    find("[data-vehicle-cost]").hidden = !["vehicles","people_vehicles"].includes(targets.value);
    find("[data-engine-missing]").hidden = !unavailable;
    find("#api-annotations-reload").hidden = !stale;
  }
  function renderOptions(next, draft = next) {
    snapshot = next;
    stale = false;
    panel.innerHTML = `<h3>新任务的默认标注</h3><p class="api-help">自动发现和自定义标注单独确定目标类别。普通 OCR 使用下方引擎，现有任务保留原设置。</p>
      ${annotationOptions(draft)}
      <p class="api-role-note" data-engine-missing hidden>请改选可用的 OCR 引擎。</p>
      <p class="api-help">本地 OCR 仅负责读取文字和定位文字框。HUD 字段归属与目标复核仍可能调用云端模型。</p>
      <p class="api-role-note" data-vehicle-cost hidden>检测车辆会额外调用模型，可能产生费用。</p>
      <p class="api-feedback" role="status" id="api-annotations-feedback" aria-live="polite" hidden></p>
      <div class="api-footer"><button class="btn secondary" id="api-annotations-reload" type="button" hidden>重新读取设置</button>
        <button type="button" class="btn lime" id="api-annotations-save" disabled>保存标注设置</button></div>`;
  }
  async function request(save = false, refresh = false) {
    if (pending || !panel.isConnected) return;
    let body;
    if (save) {
      if (!snapshot || find("#api-annotations-save").disabled) return;
      body = {targets:find("[data-targets]").value, ocr_engine:find("[data-ocr-engine]").value,
              ...hudReviewUpdate(panel, snapshot), revision:snapshot.revision};
      feedback("正在保存标注设置…");
    } else if (!refresh) {
      panel.innerHTML = '<p class="api-loading" role="status">正在读取标注设置…</p>';
      snapshot = null;
      setDirty(false);
    }
    pending = true;
    panel.setAttribute("aria-busy", "true");
    if (save || refresh) sync();
    try {
      const next = await requestApiSettings("/annotations", body);
      if (!panel.isConnected) return;
      if (refresh && dirty) {
        // A model install changes availability, not the user's draft or its revision.
        snapshot.available_ocr = next.available_ocr;
        renderOptions(snapshot, {...snapshot, targets:find("[data-targets]").value,
          ocr_engine:find("[data-ocr-engine]").value, ...hudReviewUpdate(panel, snapshot)});
      } else renderOptions(next);
      if (save) feedback("已保存，新建任务时生效。", "success");
    } catch (error) {
      if (!panel.isConnected) return;
      if (refresh) feedback(error.message, "error");
      else if (save) {
        stale = error.status === 409 && error.message !== "标注设置正在更新，请稍后重试。";
        feedback(stale ? "标注设置已在其他窗口更改，请重新读取。" : error.message, "error");
      } else {
        panel.innerHTML = `<p class="form-error" role="alert">${h(error.message)}</p>
          <button type="button" class="btn secondary" id="api-annotations-reload">重新读取设置</button>`;
      }
    } finally {
      pending = false;
      if (panel.isConnected) {
        panel.setAttribute("aria-busy", "false");
        if (snapshot) sync();
        if (refreshQueued && snapshot && !stale) {
          refreshQueued = false;
          return request(false, true);
        }
      }
    }
  }
  panel.onchange = () => {
    if (!snapshot || pending || stale) return;
    sync();
    feedback("");
  };
  panel.onclick = event => {
    const id = event.target.closest("button")?.id;
    if (id === "api-annotations-save") return request(true);
    if (id === "api-annotations-reload") return request();
  };
  return (refresh = false) => {
    if (!refresh) return snapshot ? undefined : request();
    if (pending) refreshQueued = true;
    else if (snapshot && !stale) return request(false, true);
  };
}
;
"use strict";

FrameI18n.add({
  "目标类别与场景文字":"Objects and scene text",
  "场景文字框":"Scene text boxes", "场景文字":"Scene text",
  "未能读取":"Unreadable",
  "目标覆盖待核对":"Check object coverage", "发现结果待复核":"Check discovery results",
  "未发现匹配项":"No matches found", "自动发现未完成":"Discovery failed",
  "目标识别未完成":"Object detection incomplete", "查看重试选项":"View retry options",
  "文字复核未完成":"Text review incomplete",
  "待审":"Unverified", "橙色虚线为本版候选框，未经复核。":"Orange dashes mark unverified boxes for this version.",
  "目标识别未完成，可在数据标注中重试。":"Object detection incomplete. Retry under Data labels.",
  "当前只有候选框，可在数据标注中查看。":"Only proposals are available. View them under Data labels.",
  "重试可能产生 API 费用。":"Retrying may incur API charges.",
  "自动发现未完成，请重试标注。":"Discovery failed. Retry annotations.",
  "目标复核未完成，未确认的候选仅供核对，请重试标注。":"Object review is incomplete. The proposals are unverified. Retry annotations.",
  "识别范围与复核记录":"Scope and review notes",
  "文字范围":"Text scope", "复核记录":"Review notes",
  "应用后会重标全部版本，可能产生 API 费用。":"Applying these rules relabels all versions and may incur API charges.",
  "验收清单":"Acceptance checklist","逐项通过":"Checks passed","画面需修复":"Image needs repair",
  "标签需复核":"Check annotations","证据不足":"Review needed","多视图支持":"Confirmed across views",
  "文字冲突":"Text conflicts","目标未确认":"Unconfirmed targets","标签框已收紧":"Boxes refined",
  "数字归属或位置未确认":"Value, field or position unconfirmed","同一控件有多个读数":"Conflicting widget values",
  "目标数量未核实":"Count unconfirmed","缺少同位置的文字证据":"No matching OCR at this location",
  "清单仅覆盖部分指令，请核对原文。":"The checklist covers part of this prompt. Check the full brief.",
  "本地未确认":"Not confirmed locally","多视图冲突":"Conflicting views",

  "可能漏标人物":"People may be missing", "可能漏标车辆":"Vehicles may be missing", "预设人物未确认":"Unconfirmed planned body",
  "人物候选待核对":"Check person proposals", "车辆候选待核对":"Check vehicle proposals", "角色归属不明":"Unknown role",
  "同一位置角色变化":"Role changed at the same location", "重复目标框":"Duplicate target box",
  "任务标注规则":"Task labels", "重标本任务全部版本":"Relabel all versions",
  "已关联":"Linked", "身份待确认":"Uncertain links", "上版未匹配":"Previous only",
  "本版目标":"Targets", "旧版标注，尚未应用任务规则。":"Legacy labels. Task rules have not been applied.",
  "仅文字识别和文字框在本机运行。HUD 语义和目标复核仍可能调用云端。":"Text and box extraction run locally. HUD semantics and object review can still use cloud models.",
  "本地 OCR 未完成，未转用云端。请检查本地模型或切换引擎。":"Local OCR failed. No cloud fallback was used. Check the local model or change engines.",
  "处理任务标注中…":"Applying task labels…", "目标待复核，暂缓导出目标 YOLO。":"Target coverage needs review. Target YOLO export is on hold.",
  "当前任务未启用目标检测":"Object detection is off for this task",
  "位置冲突":"Uncertain match","新目标":"New","未启用":"Off", "车辆":"Vehicle",
  "显示编辑候选框":"Show edit proposals", "标注规则已变更，请重新标注。":"Annotation rules have changed. Relabel this task.",
  "此版本尚无自动标注":"This version has no automatic annotations yet",
  "标注此版本":"Annotate this version",
  "用 Gemini 重读文字":"Read text again with Gemini",
  "复核文字框位置":"Verify text box positions", "旧文字框尚未经过局部像素复读。":"These older boxes have not been checked against pixel crops.",
  "局部复读待确认":"Unconfirmed in crops",
  "OCR 框":"OCR boxes", "此图暂无文字框":"No text boxes for this frame yet",
  "待复核的候选框":"Candidate boxes for review",
  "自动标注":"Automatic annotations", "正在自动标注…":"Annotating automatically…", "标注已完成":"Annotations ready",
  "部分标注待复核":"Annotations need review", "OCR 词框":"OCR word boxes", "HUD 数字":"HUD numbers",
  "自动标注未完成":"Automatic annotation failed",
  "复核记录与疑难项":"Review log and flagged fields",
  "复用结果":"Reused checks", "审查字段":"Reviewed fields", "独立复查字段":"Rechecked fields",
  "批次":"Batches", "其中升级复查":"Escalated from review",
  "复用同图或上版的核验记录。升级复查的字段同时计入审查与独立复查。":
    "Checks may be reused from this image or its parent. Escalated fields count in both review and recheck.",
  "因上限暂缓":"Deferred by limit",
  "如需继续，请在任务标注规则中选择完整复查并重标。":
    "To continue, choose Full under Task labels and relabel the task.",
  "归属不符":"Wrong field or owner", "读数未确认":"Reading unconfirmed", "归属不确定":"Owner uncertain",
  "尚未核验":"Not yet verified", "证据冲突":"Conflicting evidence", "复查不可用":"Recheck unavailable",
  "点击字段可在成图中定位。":"Select a field to find it on the result image.",
  "更新人物框":"Update player boxes",
  "Player 框":"Player boxes", "下载图片和标注":"Download image and annotations", "重试自动标注":"Retry annotations",
  "框已核对":"Box verified", "人物覆盖待复核，暂缓 YOLO 导出。":"Review player coverage before using a YOLO export.",
  "预设框匹配":"Planned box matches", "对比预设与成图":"Compare planned and actual", "关闭框对比":"Hide box comparison",
  "青色虚线为预设，橙色实线为已核对的人物。":"Cyan dashes show targets. Orange outlines show verified people.",
  "位置匹配":"Matched", "位置偏移":"Offset", "类别不符":"Wrong class", "未确认人物":"Unconfirmed",
  "未匹配到预设框的人物":"People outside the plan", "全部人物":"All people", "仅玩家":"Players only",
  "人物标注待复核，暂停导出人物 YOLO。":"People labels need review before YOLO export.",
});

let frameLabelFocus = null;

function frameLayoutPanel(players, supported) {
  const layout = players.layout_check;
  if (!layout?.checks?.length) return "";
  const names = {matched:"位置匹配",offset:"位置偏移",wrong_category:"类别不符",unconfirmed:"未确认人物"};
  const counts = supported.filter(row=>row.category === "player").length;
  const complete = players.coverage === "supported" && !players.recovery?.error &&
    !layout.checks.some(row=>row.status === "unconfirmed") &&
    players.objects.every(row=>row.status === "supported" || row.category === "non_player");
  const playerExport = complete && counts && !supported.some(row=>row.category === "person");
  return `<details data-layout-check class="hud-evidence" open>
    <summary><span>预设框匹配</span> ${layout.matched}/${layout.checks.length}</summary>
    <button type="button" class="btn secondary" data-layout-toggle aria-pressed="false">对比预设与成图</button>
    <p class="fine">青色虚线为预设，橙色实线为已核对的人物。</p>
    <ol class="pubg-evidence">${layout.checks.map((row,index)=>`<li data-layout-row class="fine">
      <b>#${index+1}</b> · <span>${h(names[row.status] || names.unconfirmed)}</span> · IoU ${Number.isFinite(row.iou) ? h(row.iou) : "—"}
      <small data-i18n-skip>${h(row.expected_category)}${row.category ? " → "+h(row.category) : ""}</small></li>`).join("")}</ol>
    ${layout.unmatched_ids?.length ? `<p class="fine"><span>未匹配到预设框的人物</span> ${layout.unmatched_ids.length}</p>` : ""}
    <p class="fine">YOLO · <span>全部人物</span> ${complete ? supported.length : "—"} · <span>仅玩家</span> ${playerExport ? counts : "—"}</p>
    ${complete ? "" : '<p class="fine">人物标注待复核，暂停导出人物 YOLO。</p>'}
  </details>`;
}

function inFrame(box, width, height) {
  if (!Array.isArray(box) || box.length !== 4 || !box.every(Number.isInteger)) return false;
  const [x,y,r,b] = box;
  return x >= 0 && y >= 0 && r <= width && b <= height && x < r && y < b;
}

function visibleTextBoxes(words, width, height) {
  const result = [];
  const seen = new Set();
  for (const row of words) {
    const box = row.bbox_xyxy;
    if (!inFrame(box, width, height)) continue;
    const text = row.text;
    if (!text || seen.has(box.join(","))) continue;
    seen.add(box.join(","));
    result.push({text, bbox_xyxy:box});
  }
  return result;
}

function targetSummary(targets) {
  if (!targets) return "";
  if (!targets.classes?.length && targets.scope !== "discovery") return '<p class="fine">当前任务未启用目标检测</p>';
  const reasons = {people_coverage:"可能漏标人物", vehicle_coverage:"可能漏标车辆", unconfirmed_layout:"预设人物未确认",
    person_review:"人物候选待核对", vehicle_review:"车辆候选待核对", role_unknown:"角色归属不明",
    track_uncertain:"身份待确认", role_conflict:"同一位置角色变化", duplicate_box:"重复目标框",
    discovery_coverage:"目标覆盖待核对", discovery_review:"发现结果待复核", discovery_empty:"未发现匹配项", discovery_failed:"自动发现未完成"};
  const count = status => targets.objects.filter(row=>row.track_status===status).length;
  return `<div class="target-stats"><span><span>本版目标</span> <b>${targets.objects.length}</b></span>
    <span><span>已关联</span> ${count("matched")}</span><span><span>新目标</span> ${count("new")}</span>
    ${count("uncertain") ? `<span><span>身份待确认</span> ${count("uncertain")}</span>` : ""}
    ${targets.not_seen?.length ? `<span><span>上版未匹配</span> ${targets.not_seen.length}</span>` : ""}</div>
    ${(targets.review_reasons || []).map(reason=>`<span class="target-warning">${h(reasons[reason] || reason)}</span>`).join(" ")}
    ${!targets.yolo_available ? '<p class="fine">目标待复核，暂缓导出目标 YOLO。</p>' : ""}`;
}

function discoveryColour(category) {
  if (["person","pedestrian","player"].includes(category)) return "#94fe80";
  if (category === "vehicle") return "#6aeaff";
  const palette = ["#72b8ff","#ffb0d9","#ffb761","#bba1ff","#8af0c0","#e1e69e","#fca989"];
  let hash = 0;
  for (const char of category || "") hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  return palette[hash % palette.length];
}

function discoveryPanel(discovery, targets, texts, visible) {
  if (!discovery) return "";
  const classes = discovery.classes || [];
  const objects = targets?.objects || [];
  const count = texts.filter(row => row.status === "supported").length;
  return `<section class="discovery-panel">
    <strong>目标类别与场景文字</strong>
    ${discovery.error ? `<p class="target-warning" role="status">${h(discovery.error)}</p>` : ""}
    ${discovery.summary || discovery.text_scope || discovery.coverage_note ? `<details class="fine"><summary>识别范围与复核记录</summary>
      ${discovery.summary ? `<p data-i18n-skip>${h(discovery.summary)}</p>` : ""}
      ${discovery.text_scope ? `<p><b>文字范围</b> · <span data-i18n-skip>${h(discovery.text_scope)}</span></p>` : ""}
      ${discovery.coverage_note ? `<p><b>复核记录</b> · <span data-i18n-skip>${h(discovery.coverage_note)}</span></p>` : ""}
    </details>` : ""}
    <div class="discovery-classes">${classes.map(row => `<span data-i18n-skip style="--class-color:${discoveryColour(row.id)}" title="${h(row.id)}">${h((row.label || row.id).replaceAll("_"," "))}
      <b>${objects.filter(o => o.category === row.id).length}</b></span>`).join("")}</div>
    <div class="discovery-text-head"><span><span>场景文字</span> ${count}/${texts.length}</span>
      ${texts.length ? `<button type="button" class="chip-control" data-scene-text aria-pressed="${visible}">${icon("box")}场景文字框</button>` : ""}</div>
    ${texts.length ? `<ul class="discovery-text-list">${texts.map((row,i) => `<li>
      <button type="button" class="text-btn" data-scene-row="${i}">${row.text ?
        `<span data-i18n-skip>${h(row.text)}</span>` : "<span>未能读取</span>"}</button>
      ${row.status === "supported" ? "" : '<span class="target-warning">待复核</span>'}
      <code>${h(row.bbox_xyxy.join(", "))}</code></li>`).join("")}</ul>` : ""}
  </section>`;
}

function acceptancePanel(a) {
  if (!a?.checks?.length) return "";
  const route = {pass:"逐项通过", labels:"标签需复核", image:"画面需修复", review:"证据不足"};
  const reasons = {missing_owner_or_value:"数字归属或位置未确认", multiple_matches:"同一控件有多个读数",
    duplicate_owner:"同一控件有多个读数", count_unconfirmed:"目标数量未核实",no_text_confirmation:"缺少同位置的文字证据"};
  const {ocr={},targets={}} = a.signals || {};
  return `<details class="hud-evidence acceptance-summary"><summary><span>验收清单</span> ${Number(a.matched)}/${a.checks.length}
    · <span class="${a.route==="pass"?"is-good":"is-attention"}">${h(route[a.route]||route.review)}</span></summary>
    ${a.truncated ? '<p class="fine">清单仅覆盖部分指令，请核对原文。</p>' : ""}
    <ol class="pubg-evidence">${a.checks.map(row=>`<li><b>${h(route[row.route]||route.review)}</b>
      <span data-i18n-skip>${h(row.text)}</span>
      ${row.evidence?`<small data-i18n-skip>${h(row.evidence)}</small>`:""}
      ${reasons[row.reason]?`<small>${h(reasons[row.reason])}</small>`:""}</li>`).join("")}</ol>
    <p class="fine"><span>多视图支持</span> · OCR ${Number(ocr.supported||0)} · <span>目标</span> ${Number(targets.supported||0)}
      <br><span>文字冲突</span> ${Number(ocr.conflict||0)} · <span>目标未确认</span> ${Number(targets.unconfirmed||0)}
      ${a.geometry_updates?`<br><span>标签框已收紧</span> ${Number(a.geometry_updates)}`:""}</p></details>`;
}

function dataEnginePanel(receipt, c) {
  if (!receipt || !Object.hasOwn(hudReviewModes, receipt.mode)) return "";
  const flagged = Array.isArray(receipt.hard_examples) ? receipt.hard_examples : [];
  const count = key => Number.isSafeInteger(receipt[key]) && receipt[key] >= 0 ? receipt[key] : 0;
  const reasons = {wrong_owner:"归属不符", unconfirmed_reading:"读数未确认", uncertain:"归属不确定",
    budget:"因上限暂缓", unverified:"尚未核验", conflict:"证据冲突", unavailable:"复查不可用"};
  const list = flagged.map((row, i) => {
    const name = [row.key, row.raw_text, row.owner].filter(x => x != null && x !== "").join(" · ");
    const label = `<span data-i18n-skip>${h(name || "—")}</span>`;
    return `<li>${inFrame(row.bbox_xyxy, c.width, c.height)
      ? `<button type="button" class="text-btn" data-engine-row="${i}">${label}</button>` : label}
      <span class="target-warning">${h(Object.hasOwn(reasons,row.reason) ? reasons[row.reason] : reasons.unverified)}</span></li>`;
  }).join("");
  return `<details class="discovery-panel hud-evidence" data-engine-review>
    <summary><span>HUD 数字复核</span> · <span>${h(hudReviewModes[receipt.mode])}</span>
      · <span class="${flagged.length ? "target-warning" : "fine"}"><span>待复核</span> ${flagged.length}/${count("total")}</span></summary>
    <p class="fine">Data Engine · <span>复核记录与疑难项</span></p>
    <div class="target-stats"><span><span>复用结果</span> <b>${count("reused")}</b></span>
      <span><span>审查字段</span> <b>${count("standard")}</b> · <span>批次</span> ${count("standard_batches")}</span>
      <span><span>独立复查字段</span> <b>${count("full")}</b> · <span>批次</span> ${count("full_batches")}</span>
      <span><span>其中升级复查</span> ${count("escalated")}</span></div>
    <p class="fine">复用同图或上版的核验记录。升级复查的字段同时计入审查与独立复查。</p>
    ${count("pending") ? `<p class="target-warning"><span>因上限暂缓</span> ${count("pending")} · <span>如需继续，请在任务标注规则中选择完整复查并重标。</span></p>` : ""}
    ${list ? `<p class="fine">点击字段可在成图中定位。</p><ul class="discovery-text-list">${list}</ul>` : ""}
  </details>`;
}

function frameAnnotationPanel(c) {
  if (!state.config.frame_annotations_available || !c?.after_sha256) return "";
  return `<details class="inspector-fold" data-frame-annotations hidden open>
    <summary>自动标注${icon("chevron")}</summary><div data-frame-annotation-content aria-live="polite"></div>
  </details>`;
}

async function bindFrameAnnotations(c) {
  const panel = $("[data-frame-annotations]");
  if (!c || !panel) return;
  const output = $("[data-frame-annotation-content]", panel);
  const badge = $("[data-frame-annotation-status]");
  const retryLink = $("[data-target-retry-link]");
  const key = packId;
  const query = new URLSearchParams({case_id:c.id, after_sha256:c.after_sha256});
  const route = "/api/frame-annotations";
  function setStatus(text, retry = false) {
    if (badge) badge.textContent = text ? FrameI18n.t(text) : "";
    if (retryLink) {
      retryLink.hidden = !retry;
      retryLink.onclick = retry ? () => {
        $("[data-inspector-tab=labels]")?.click();
        panel.open = true;
        const button = $("[data-frame-retry]", output);
        button?.focus({preventScroll:true});
        button?.scrollIntoView({block:"center"});
      } : null;
    }
  }
  const retryButton = '<button type="button" class="text-btn" data-frame-retry>重试自动标注</button> <span class="fine">重试可能产生 API 费用。</span>';

  function clearBoxes(message) {
    c.reviewedTargets = [];
    c.reviewedPlayers = [];
    c.pendingTargets = [];
    c.showEditProposals = false;
    c.targetNotice = message;
    c.textBoxes = [];
    c.sceneTexts = [];
    c.showSceneText = false;
    frameLabelFocus = null;
  }

  let policy;
  function options(report) {
    if (!policy) return "";
    const request = policy.annotation_request || report.annotation_policy?.annotation_request ||
      report.discovery || {mode:"preset"};
    const label = request.mode === "preset" ? annotationTargets[policy.targets] : annotationModes[request.mode];
    return `<details class="task-label-options">
      <summary><span>任务标注规则</span> · <span>${h(label)}</span></summary>
      ${report.annotation_policy ? "" : '<p class="fine">旧版标注，尚未应用任务规则。</p>'}
      ${annotationRequestFields(request)}
      ${annotationOptions(policy)}
      <p class="fine" data-local-note>仅文字识别和文字框在本机运行。HUD 语义和目标复核仍可能调用云端。</p>
      <p class="fine">应用后会重标全部版本，可能产生 API 费用。</p>
      <button type="button" data-apply-label-policy class="btn secondary">重标本任务全部版本</button>
      <p role="alert" class="fine" hidden></p>
    </details>`;
  }

  function bindOptions() {
    const area = $(".task-label-options", output);
    if (!area) return;
    bindAnnotationRequest(area);
    const mode = $("[name=annotation_mode]",area), prompt = $("[name=annotation_prompt]",area);
    const engine = $("[data-ocr-engine]",area), targets = $("[data-targets]",area);
    const review = $("[data-hud-review]",area);
    const button = $("[data-apply-label-policy]",area), error = $("[role=alert]",area);
    const sync = () => {
      $("[data-local-note]",area).hidden = engine.value === "vlm";
      showHudReviewNote(area, review.value);
      button.disabled = !policy.available_ocr.includes(engine.value);
    };
    engine.onchange = review.onchange = sync;
    sync();
    button.onclick = async () => {
      button.disabled = targets.disabled = engine.disabled = mode.disabled = prompt.disabled = review.disabled = true;
      error.hidden = true;
      try {
        await post(route+"/policy", {case_id:c.id, after_sha256:c.after_sha256, revision:policy.revision,
          targets:targets.value,ocr_engine:engine.value, ...hudReviewUpdate(area,policy), annotation_request:readAnnotationRequest(area)});
        if (!panel.isConnected) return;
        clearBoxes("正在自动标注…");
        renderOverlay();
        await read();
      } catch (err) {
        error.textContent = err.message;
        error.hidden = false;
        targets.disabled = engine.disabled = mode.disabled = review.disabled = false;
        mode.onchange();
        sync();
      }
    };
  }

  function bindRetry() {
    const button = $("[data-frame-retry]", output);
    if (button) button.onclick = async () => {
      button.disabled = true;
      try {
        await post(route+"/retry", {case_id:c.id, after_sha256:c.after_sha256});
        if (panel.isConnected) {
          const dense = $("[data-perception-result]");
          if (dense && dense.dataset.status !== "processing") bindPerception(c);
          await read();
        }
      } catch (error) {
        if (!panel.isConnected) return;
        output.insertAdjacentHTML("beforeend", `<p role="alert">${h(error.message)}</p>`);
        button.disabled = false;
      }
    };
  }

  async function syncHud(report) {
    const reading = report.ocr?.hud;
    if (!reading || (FrameExport.hudReport(c) && c.hud_readings.created_at === reading.created_at)) return;
    try {
      const saved = await api(packUrl("/api/annotations/hud/" + encodeURIComponent(c.id), key), undefined, false);
      if (!panel.isConnected || !FrameExport.hudReport({...c, hud_readings:saved})) return;
      c.hud_readings = saved;
      delete c.hud_readings_error;
      const hud = $("[data-hud-panel]");
      if (hud) hud.outerHTML = hudPanel(c);
    } catch { /* The automatic annotation card still shows the verified fields. */ }
  }

  function show(report) {
    panel.hidden = false;
    const numeric = report.ocr?.numeric_checks || [];
    const players = report.players?.objects || [];
    const words = report.ocr?.words || [];
    const verified = report.ocr?.verified_hud_numbers || [];
    const supported = players.filter(row => row.status === "supported");
    const layout = report.players?.layout_check?.checks?.length ? report.players.layout_check : null;
    const hasGeometry = Boolean(report.ocr?.word_geometry);
    const upgradePlayers = report.player_stability_upgrade_available;
    c.textBoxes = visibleTextBoxes(hasGeometry ? words : [], c.width, c.height);
    const targets = report.targets;
    const discovery = report.discovery;
    c.sceneTexts = (discovery?.texts || []).filter(row => inFrame(row.bbox_xyxy,c.width,c.height));
    c.discovered = targets?.scope === "discovery";
    c.reviewedTargets = targets?.objects;
    const pending = (discovery?.objects || []).filter(row =>
      row.status === "needs_review" && inFrame(row.bbox_xyxy,c.width,c.height));
    const sourceRows = targets ? [...targets.objects, ...pending] : players;
    const targetFailure = !!(discovery?.error || report.errors?.discovery || report.errors?.players || report.errors?.vehicles);
    c.pendingTargets = targetFailure ? pending : [];
    const editCandidates = targets && c.source_kind==="model_edit" &&
      c.objects?.some(o => !FrameExport.isReferenceBox(c,o) && inFrame(o.bbox_xyxy,c.width,c.height));
    // Only fall back to this frame's edit proposals on failure. A successful
    // empty result (e.g. text-only scope) must not acquire unrelated objects.
    c.showEditProposals = !!(targetFailure && editCandidates && !sourceRows.length);
    c.targetNotice = targetFailure ? "目标识别未完成，可在数据标注中重试。"
      : targets?.scope === "none" ? "当前任务未启用目标检测"
      : editCandidates || pending.length ? "当前只有候选框，可在数据标注中查看。" : "";
    const rows = [
      ...numeric.map(row => ({label:row.claim[4] || row.claim[0], value:row.claim[2], owner:row.visible_owner || row.claim[1],
                             box:report.ocr?.geometry_updates?.find(g=>String(g.before)===String(row.claim[3]))?.after || row.claim[3], supported:row.status === "supported", evidence:row.evidence})),
      ...sourceRows.map(row => ({label:row.track_id || row.id, value:row.category || row.label, box:row.bbox_xyxy,
                             track:row.track_status, role:row.observed_role, view:row.cross_view?.status,
                             supported:row.status === "supported", evidence:row.evidence})),
    ];
    const list = supportedOnly => rows.map((row, i) => row.supported === supportedOnly ? `<li>
      <button type="button" class="text-btn" data-frame-box="${i}" data-i18n-skip>${h(row.label)} · ${h(row.value)}${row.owner ? " · "+h(row.owner) : ""}</button>
      ${row.track ? `<small><span>${({new:"新目标",matched:"已关联",uncertain:"身份待确认"})[row.track]}</span>${row.role && row.role!==row.value ? " · "+h(row.role) : ""}</small>` : ""}
      ${row.view==="unconfirmed"?'<small>本地未确认</small>':row.view==="conflict"?'<small>多视图冲突</small>':""}
      <small>${row.supported ? "框已核对" : "待复核"} <code>${h(row.box?.join(", ") || "")}</code></small>
      <p class="fine" data-i18n-skip>${h(row.evidence || "")}</p></li>` : "").join("");
    c.reviewedPlayers = report.players?.error ? [] : supported;
    const receipt = report.ocr?.data_engine;
    const review = discovery?.error || c.sceneTexts.some(row=>row.status!=="supported") ||
      targets?.review_reasons?.length || receipt?.hard_examples?.length;
    const textOnlyFailure = discovery?.unresolved_ids?.length && discovery.unresolved_ids.every(id => /^t\d+$/.test(id));
    setStatus(targetFailure ? (textOnlyFailure ? "文字复核未完成" : "目标识别未完成")
      : report.status === "ready" && !review ? "标注已完成" : "部分标注待复核",
      targetFailure && report.status === "partial");
    const oldOcr = report.ocr?.word_source === "windows_ocr";
    const ocrModel = oldOcr ? "Windows OCR" : report.ocr?.word_model;
    output.innerHTML = `${acceptancePanel(report.acceptance)}${options(report)}
      ${discoveryPanel(discovery, targets, c.sceneTexts, !!c.showSceneText)}${targetSummary(targets)}
      ${editCandidates
         ? '<label class="proposal-toggle"><input type="checkbox" data-show-proposals><span>显示编辑候选框</span></label>' : ""}
      ${editCandidates || c.pendingTargets.length ? '<p class="fine">橙色虚线为本版候选框，未经复核。</p>' : ""}
      <p class="fine"><span>OCR 词框</span> ${c.textBoxes.length}${ocrModel ? ` (<span data-i18n-skip>${h(ocrModel)}</span>)` : ""} · <span>HUD 数字</span> ${verified.length}/${numeric.length}${targets ? "" : ` · <span>${layout ? "人物框" : "Player 框"}</span> ${supported.length}/${players.length}`}</p>
      ${dataEnginePanel(receipt,c)}
      ${hasGeometry ? (report.ocr?.unresolved_words?.length ? `<p class="fine"><span>局部复读待确认</span> · ${report.ocr.unresolved_words.length}</p>` : "") : '<p class="fine">旧文字框尚未经过局部像素复读。</p>'}
      <a class="btn secondary" download href="${h(packUrl(route+"/export.zip?"+query))}">${icon("download")}<span>下载图片和标注</span></a>
      ${layout ? frameLayoutPanel(report.players, supported) : ""}
      ${!targets && !layout && report.players?.coverage && (report.players.coverage !== "supported" ||
        players.some(row => row.status !== "supported" && row.category !== "non_player"))
        ? '<p class="fine">人物覆盖待复核，暂缓 YOLO 导出。</p>' : ""}
      ${Object.values(report.errors || {}).filter(error=>error!==discovery?.error).map(error => `<p role="status" class="fine">${h(error)}</p>`).join("")}
      ${report.status === "partial" ? retryButton : upgradePlayers ? '<button type="button" class="text-btn" data-frame-retry>更新人物框</button>' : !hasGeometry ? '<button type="button" class="text-btn" data-frame-retry>复核文字框位置</button>' : ""}
      <ul class="pubg-evidence">${list(true)}</ul>
      ${rows.some(row => !row.supported) ? `<details><summary>待复核的候选框</summary><ul class="pubg-evidence">${list(false)}</ul></details>` : ""}`;
    bindOptions();
    for (const button of output.querySelectorAll("[data-engine-row]")) {
      button.onclick = () => {
        const row = receipt.hard_examples[Number(button.dataset.engineRow)];
        frameLabelFocus = {id:c.id, sha:c.after_sha256, bbox_xyxy:row.bbox_xyxy, label:row.raw_text || row.key, layer:"ocr"};
        state.mode = "after";
        bindViewer();
      };
    }
    const scene = $("[data-scene-text]",output);
    if (scene) scene.onclick = () => {
      c.showSceneText = !c.showSceneText;
      scene.setAttribute("aria-pressed", String(c.showSceneText));
      if (frameLabelFocus?.layer === "scene") frameLabelFocus = null;
      if (c.showSceneText && state.mode !== "after") {
        state.mode = "after";
        bindViewer();
      } else renderOverlay();
    };
    for (const button of output.querySelectorAll("[data-scene-row]")) {
      button.onclick = () => {
        const row = c.sceneTexts[Number(button.dataset.sceneRow)];
        frameLabelFocus = {id:c.id, sha:c.after_sha256, bbox_xyxy:row.bbox_xyxy,
          label:row.text || FrameI18n.t("未能读取"), layer:"scene"};
        state.mode = "after";
        bindViewer();
      };
    }
    const proposals = $("[data-show-proposals]",output);
    if (proposals) {
      proposals.checked = Boolean(c.showEditProposals);
      proposals.onchange = () => {
        c.showEditProposals = proposals.checked;
        if (proposals.checked && !state.boxes) {
          state.boxes = true;
          rememberViewerChoice();
          $("[data-act=boxes]")?.setAttribute("aria-pressed", "true");
        }
        renderOverlay();
      };
    }
    if (layout) {
      const control = $("[data-layout-toggle]",output);
      // Scope the overlay to this result panel. Replacing a panel also clears its comparison.
      control.plan = {id:c.id, sha:c.after_sha256, checks:layout.checks};
      control.onclick = () => {
        const selected = control.getAttribute("aria-pressed") !== "true";
        control.setAttribute("aria-pressed", String(selected));
        control.textContent = selected ? "关闭框对比" : "对比预设与成图";
        if (selected) frameLabelFocus = null;
        if (selected && state.mode !== "after") {
          state.mode = "after";
          bindViewer();
        } else renderOverlay();
      };
    }
    renderOverlay();
    for (const button of output.querySelectorAll("[data-frame-box]")) {
      button.onclick = () => {
        const row = rows[Number(button.dataset.frameBox)];
        frameLabelFocus = {id:c.id, sha:c.after_sha256, bbox_xyxy:row.box, label:row.value,
                           layer:Number(button.dataset.frameBox) < numeric.length ? "ocr" : "player"};
        state.mode = "after";
        bindViewer();
      };
    }
    if (report.status === "partial" || upgradePlayers || !hasGeometry) bindRetry();
  }

  async function read() {
    try {
      const {report,policy:currentPolicy} = await api(route+"?"+query);
      if (!panel.isConnected || report.case_id !== c.id || report.image_sha256 !== c.after_sha256) return;
      policy = currentPolicy;
      if (report.status === "processing") {
        clearBoxes("正在自动标注…");
        panel.hidden = false;
        output.textContent = FrameI18n.t("正在自动标注…");
        renderOverlay();
        setStatus("正在自动标注…");
        setTimeout(() => { if (panel.isConnected) read(); }, 1600);
      } else if (report.status === "ready" || report.status === "partial") {
        show(report);
        void syncHud(report);
      } else if (report.status === "cancelled" && report.previous_status) {
        show({...report, status:"partial"});
        setStatus("标注已取消");
      } else if (report.status === "failed" || report.status === "cancelled") {
        panel.hidden = false;
        clearBoxes(report.status === "cancelled" ? "标注已取消" : "自动标注未完成");
        c.showEditProposals = report.status === "failed" && c.source_kind === "model_edit";
        renderOverlay();
        setStatus(c.targetNotice, true);
        output.innerHTML = options(report) + Object.values(report.errors || {}).map(error => `<p role="status">${h(error)}</p>`).join("") + retryButton;
        bindOptions();
        bindRetry();
      } else if (report.status === "not_started") {
        panel.hidden=false;
        c.targetNotice = "此版本尚无自动标注";
        setStatus("此版本尚无自动标注");
        output.innerHTML = `${options(report)}<p role="status">${h(c.frame_annotations_error || FrameI18n.t("此版本尚无自动标注"))}</p>
          <button type="button" class="text-btn" data-frame-retry>标注此版本</button>`;
        bindOptions();
        bindRetry();
      }
    } catch (error) {
      if (!panel.isConnected) return;
      panel.hidden = false;
      c.targetNotice = "自动标注未完成";
      setStatus(c.targetNotice);
      output.innerHTML = `<p role="alert">${h(error.message)}</p><button class="text-btn" type="button">重新读取</button>`;
      output.querySelector("button").onclick = read;
    }
  }
  await read();
}
;
"use strict";

const diagnosticWords = {
  visual_error: ["画面错误", "Image error"], annotation_error: ["标注错误", "Annotation error"],
  mixed_error: ["画面与标注均有错误", "Image and annotation errors"], needs_review: ["需要人工核验", "Evidence needs review"],
  pass: ["自动检查通过", "Automated checks passed"], aspect_distortion: ["人物宽高比形变", "Distorted aspect ratio"],
  matte_fringe: ["轮廓有抠像残色", "Chroma-key fringe"], protected_pixels_changed: ["保护区发生变化", "Protected pixels changed"],
  exact_box_missed: ["可见人物与冻结框不符", "Visible extent misses the frozen box"],
  outside_planned_envelope: ["人物超出放置区", "Person exceeds placement area"], bottom_anchor_missed: ["脚底偏离锚点", "Foot anchor missed"],
  missing_label: ["缺少标注", "Missing annotation"], visible_bbox_mismatch: ["标注框偏离可见人物", "Label box differs from visible extent"],
  object_id_mismatch: ["对象 ID 不符", "Object ID mismatch"], category_mismatch: ["类别不符", "Category mismatch"],
  image_binding_mismatch: ["标签与图像版本不匹配", "Annotation bound to a different frame"],
  object_not_visible: ["无法定位可见人物", "No visible person located"], insufficient_support: ["轮廓证据不足", "Insufficient support"],
  layer_provenance_unverified: ["素材与成图无法核对", "Layer provenance unverified"],
  no_change: ["无需修改", "No change needed"], defer: ["转人工复核", "Deferred for review"],
  repair_annotation: ["修正标注", "Corrected annotation"], refit_at_anchor: ["保持脚底位置并恢复人物比例", "Restored proportions at the foot anchor"],
  decontaminate_matte: ["清理轮廓残色", "Cleaned chroma-key fringe"], rejected: ["候选修复未通过", "Candidate repair rejected"],
};
FrameI18n.add(Object.fromEntries([
  ...Object.values(diagnosticWords),
  ["人物诊断", "Inspect person"], ["核对成图、冻结框和标签", "Compare the image, frozen plan and labels"],
  ["布局约束", "Placement constraint"], ["严格匹配冻结框", "Match the frozen box exactly"],
  ["允许在框内等比缩放，脚底居中", "Fit within the box at the bottom centre"],
  ["运行诊断", "Run diagnostics"], ["执行一次局部修复", "Apply one local repair"],
  ["正在核验…", "Inspecting…"], ["画面", "Image"], ["标注", "Annotation"], ["证据", "Evidence"], ["未发现异常", "No issues found"],
  ["冻结框", "Frozen box"], ["可见框", "Visible box"], ["宽高比偏差", "Aspect ratio error"],
  ["轮廓残色像素", "Key-coloured edge pixels"], ["不可测", "Unavailable"],
  ["接地、投影、身份及自然度仍需目视确认。", "Visually check ground contact, cast shadow, identity and naturalness."],
  ["修复动作", "Repair action"], ["实际变化像素", "Changed pixels"], ["对象外变化像素", "Changed pixels outside object"],
  ["修复验收", "Repair checks"], ["人物对象", "Person instance"],
  ["Gemini 复查", "Gemini recheck"], ["重新核验成图", "Inspect the saved result"], ["正在复查成图…", "Rechecking the saved image…"],
  ["复查记录", "Recheck receipt"], ["初审记录", "Review receipt"],
  ["工具栏与状态栏", "Toolbars and status bar"], ["HUD 文字", "HUD text"],
  ["箱底接地", "Crate-to-floor contact"], ["接触阴影", "Contact shadow"],
  ["指定文字", "Requested text"], ["画面读数", "Visible text"], ["未读清", "Unreadable"],
  ["不适用", "Not applicable"],
  ["模型判定", "Model verdict"], ["综合结论", "Overall verdict"],
  ["标签已有更新，此处保留审查时的对象记录。", "The annotations have changed since these object checks."],
  ["这些验收结果对应修复时的标签。当前标签已另行修订。", "These checks apply to the original repair. The annotations have since been revised."],
  ["按脚底区域等比放置","Fit the actor to the ground region"], ["计划放置区","Planned envelope"],
  ["实测脚点","Measured foot point"], ["允许落脚区域","Allowed foot region"], ["身高范围","Height range"],
  ["可见身高","Visible height"], ["最小身高（px）","Minimum height (px)"], ["最大身高（px）","Maximum height (px)"],
  ["请核对落脚区域和身高范围。","Check the foot region and height range."],
  ["请先画出有效的人物放置区。","Draw a valid placement envelope first."],
  ["注册原生血条量测","Register a native health bar"], ["血条内部采样区域","Interior track sample"],
  ["允许修改的范围","Allowed edit region"], ["每个区域需要四个非负整数坐标。","Enter four nonnegative integer coordinates per region."],
  ["请在指令中写明起止血量，例如“将血条从100%改为65%”。下方坐标使用原图像素，依次为左、上、右、下。","State both percentages, for example “Set health from 100% to 65%”. Enter left, top, right and bottom coordinates in source pixels."],
  ["血条像素读数","Health bar pixel readout"], ["预期血量","Requested health"], ["实测血量","Measured health"],
  ["填充列数","Filled columns"], ["血条样式","HUD integrity"], ["场景保真","Scene preservation"],
  ["量测未确认","Measurement unverified"], ["数值来源","Measurement source"], ["原生像素","Native pixels"],
  ["上下沿偏移（px）","Top and bottom edge offset (px)"], ["血条位置校验","Track position check"],
  ["核验并修复品红底色溢出","Check and repair magenta backing spill"],
  ["恢复受底色污染的边缘","Recover edges affected by the backing colour"],
]));
diagnosticWords.recover_reserved_matte = ["恢复受底色污染的边缘", "Recover edges affected by the backing colour"];

function hudTrace(item) {
  const ev = item.focus?.pixel_evidence;
  if (!ev || !["native_bar","registered_bar"].includes(item.focus.kind)) return "";
  const row = (name,value) => `<dt>${h(name)}</dt><dd>${h(String(value))}</dd>`;
  const edges = ev.vertical_registration;
  return `<div><b>血条像素读数</b><dl class="meta-list">
    ${row("预期血量",Number.isFinite(ev.requested_percent) ? ev.requested_percent+"%" : "—")}
    ${row("实测血量",Number.isFinite(ev.observed_percent) ? Number(ev.observed_percent.toFixed(1))+"%" : "—")}
    ${Number.isInteger(ev.filled_pixels) ? row("填充列数",ev.filled_pixels+" / "+ev.capacity_pixels) : ""}
    ${edges?.status ? row("血条位置校验",edges.status) : ""}
    ${Array.isArray(edges?.offset_y_px) ? row("上下沿偏移（px）",edges.offset_y_px.join(", ")) : ""}
    ${item.hud_checks?.hud_integrity ? row("血条样式",item.hud_checks.hud_integrity) : ""}
    ${item.checks?.scene_preserved ? row("场景保真",item.checks.scene_preserved) : ""}
    </dl>${ev.reason ? `<p class="fine">${h(ev.reason)}</p>` : ""}</div>`;
}

function sceneCheckTrace(checks) {
  if (!checks) return "";
  const names = {hud_layout: "工具栏与状态栏", hud_text: "HUD 文字", crate_contact: "箱底接地", crate_shadow: "接触阴影"};
  const states = {pass: "通过", fail: "未通过", needs_review: "待复核", not_applicable: "不适用"};
  return Object.entries(names).flatMap(([key, name]) => {
    const check = checks[key];
    if (!check) return [];
    const readings = (check.readings || []).map(row => {
      const requested = row.requested ? `<span>指定文字</span> <code>${h(row.requested)}</code> · ` : "";
      const observed = row.observed ? `<code>${h(row.observed)}</code>` : "<span>未读清</span>";
      return `<p class="fine">${requested}<span>画面读数</span> ${observed}</p>`;
    }).join("");
    return [`<div class="review-check"><strong>${name}</strong> <span class="pill">${h(states[check.status] || check.status)}</span><p class="fine">${h(check.evidence)}</p>${readings}</div>`];
  }).join("");
}

function semanticTrace(c) {
  return [["semantic_review", "初审记录"], ["semantic_recheck", "复查记录"]].map(([key, title]) => {
    const item = c[key];
    return item ? `<details class="inspector-fold"><summary>${title}</summary>
      <span>综合结论</span> <span class="pill">${h(item.status)}</span> <code>${h(item.model)}</code>
      ${item.model_status && item.model_status !== item.status ? `<p class="fine"><span>模型判定</span> <code>${h(item.model_status)}</code></p>` : ""}
      ${hudTrace(item)}
      ${sceneCheckTrace(item.scene_checks)}
      ${item.geometry_labels_current === false ? '<p class="fine">标签已有更新，此处保留审查时的对象记录。</p>' : ""}
      ${(item.reasons || []).map(reason => `<p class="fine">${h(reason)}</p>`).join("")}</details>` : "";
  }).join("");
}

async function recheckSavedCase(c) {
  modal("Gemini 复查", '<div id="case-recheck-status" role="status">正在复查成图…</div>');
  const status = $("#case-recheck-status");
  busy = true;
  try {
    const result = await post("/api/reviews/recheck", {case_id: c.id, after_sha256: c.after_sha256});
    await refresh();
    if (status.isConnected) status.innerHTML = semanticTrace(result.case);
  } catch (error) {
    if (status.isConnected) status.textContent = error.message;
  } finally {
    busy = false;
  }
}

function diagnosticText(key) {
  return diagnosticWords[key]?.[0] || key;
}

function diagnosticDetails(result, receipt) {
  const row = (name, value) => `<dt>${h(name)}</dt><dd>${h(String(value))}</dd>`;
  const issues = values => values.length ? values.map(key => `<span>${h(diagnosticText(key))}</span>`).join(" · ") : "未发现异常";
  const problem = (name, values) => `<dt>${name}</dt><dd>${issues(values)}</dd>`;
  const ev = result.evidence;
  return `<p><strong>${h(diagnosticText(result.classification))}</strong></p>
    <dl class="meta-list">${problem("画面", result.visual_errors)}${problem("标注", result.annotation_errors)}
    ${result.evidence_issues.length ? problem("证据", result.evidence_issues) : ""}
    ${row("冻结框", ev.planned_bbox_xyxy.join(", "))}${row("可见框", ev.visible_bbox_xyxy?.join(", ") ?? "不可测")}
    ${row("宽高比偏差", ev.aspect_ratio_relative_error == null ? "不可测" : (ev.aspect_ratio_relative_error * 100).toFixed(2) + "%")}
    ${row("轮廓残色像素", ev.magenta_edge_pixels ?? "不可测")}
    ${receipt ? row("修复动作", diagnosticText(receipt.action)) + row("实际变化像素", receipt.changed_pixels) +
      row("对象外变化像素", receipt.outside_object_changed_pixels) : ""}</dl>
    <p class="fine">接地、投影、身份及自然度仍需目视确认。</p>`;
}

function objectRepairSummary(c) {
  if (!c.object_repair) return "";
  const revision = c.label_revision ? '<p class="fine">这些验收结果对应修复时的标签。当前标签已另行修订。</p>' : "";
  return `<details class="inspector-fold" open><summary>修复验收</summary>${revision}${diagnosticDetails(c.object_repair.after, c.object_repair)}</details>`;
}

function openObjectDiagnostics(c) {
  const ids = c.layout_verification.objects.map(o => o.id);
  modal("人物诊断", `<section id="object-diagnostic"><label>人物对象<select class="input" name="target">
    ${ids.map(id => `<option value="${h(id)}">${h(id)}</option>`).join("")}</select></label>
    <label>布局约束<select name="policy" class="input"><option value="exact">严格匹配冻结框</option>
    <option value="envelope">允许在框内等比缩放，脚底居中</option></select></label>
    ${c.editor_provider === "gemini" && c.layout_appearance_sheet?.sha256 ? '<label class="check"><input type="checkbox" name="matte"><span>核验并修复品红底色溢出</span></label>' : ""}
    <div data-result role="status" aria-live="polite"></div><div class="dialog-foot">
    <button type="button" class="btn secondary" data-diagnose>运行诊断</button>
    <button type="button" class="btn lime" data-repair disabled>执行一次局部修复</button></div></section>`);
  const panel = $("#object-diagnostic"), status = panel.querySelector("[data-result]");
  const [target, policy] = panel.querySelectorAll("select");
  const matte = panel.querySelector('[name="matte"]');
  const inspect = panel.querySelector("[data-diagnose]"), repair = panel.querySelector("[data-repair]");
  let actionable = false;
  panel.onchange = () => { actionable = false; repair.disabled = true; status.replaceChildren(); };
  async function run(apply) {
    if (busy || (apply && !actionable)) return;
    busy = true;
    [inspect, repair, target, policy, matte].filter(Boolean).forEach(el => { el.disabled = true; });
    status.textContent = "正在核验…";
    try {
      const result = await post("/api/objects/" + (apply ? "repair" : "diagnose"), {
        case_id: c.id, after_sha256: c.after_sha256, label_revision: c.label_revision ?? null,
        object_id: target.value, policy: policy.value,
        ...(matte?.checked ? {matte_policy:"reserved_spill"} : {}),
      });
      if (!dialog.open || !panel.isConnected) return;
      if (result.case) {
        await refresh();
        selectCase(result.case.id);
        dialog.close();
        return;
      }
      const diagnosis = result.diagnostic || result.receipt.after;
      status.innerHTML = diagnosticDetails(diagnosis, result.receipt);
      actionable = !apply && !["needs_review", "pass"].includes(diagnosis.classification);
    } catch (error) {
      status.textContent = error.message;
      actionable = false;
    } finally {
      busy = false;
      [inspect, target, policy, matte].filter(Boolean).forEach(el => { el.disabled = false; });
      repair.disabled = !actionable;
    }
  }
  inspect.onclick = () => run(false);
  repair.onclick = () => run(true);
}
;
"use strict";

function taskStartView() {
  const sources = [
    {action: "task-upload", glyph: "upload", title: "上传图像", hint: "PNG · JPG · WebP", preview: "upload"},
    {action: "task-generate", glyph: "scene", title: "生成图像", hint: "从文字描述或参考图开始", preview: "generate"},
    {action: "task-video", glyph: "video", title: "生成视频", hint: "输入描述，可添加参考图", preview: "video"},
  ];
  const cards = sources.map(({action, glyph, title, hint, preview}) =>
    `<button class="task-source-card" type="button" data-act="${action}">
      <span aria-hidden="true" class="task-card-art art-${preview}">
        <span class="task-image-frame">
          <img src="/static/task-${preview}.webp" alt="" width="720" height="382" draggable="false">
          <span class="art-overlay"></span>
        </span>
      </span>
      <span class="task-card-body">
        <span class="task-source-glyph">${icon(glyph)}</span>
        <span class="task-card-copy"><strong>${title}</strong><small>${hint}</small></span>
        <span class="task-card-arrow">${icon("arrow")}</span>
      </span>
    </button>`).join("");
  return `<section class="task-welcome" aria-labelledby="task-welcome-title">
    <div class="task-welcome-head">
      <span class="task-welcome-glyph" aria-hidden="true">${icon("layers")}</span>
      <h1 id="task-welcome-title">开始新任务</h1>
      <p>上传或生成图像，也可以从文字或参考图生成短视频。</p>
    </div>
    <div class="task-source-grid" role="group" aria-label="选择开始方式">${cards}</div>
  </section>`;
}

function taskSidebarView(tasks, activeId) {
  if (!tasks.length) return '<p class="sidebar-empty">暂无任务</p>';
  return tasks.map(task => {
    const active = task.id === activeId;
    const draft = task.status === "draft";
    const title = task.title || "未命名任务";
    const updated = fmtDate(task.updated_at);
    const skipTranslation = task.title ? " data-i18n-skip" : "";
    return `<button class="task-link${active ? " is-current" : ""}" type="button"
      data-act="select-task" data-task-id="${h(task.id)}" ${active ? 'aria-current="page"' : ""}>
      <span class="task-link-icon">${icon(task.video ? "video" : draft ? "file" : "layers")}</span>
      <span class="task-link-info">
        <span class="task-link-copy"${skipTranslation} title="${h(title)}">${h(title)}</span>
        ${updated !== "—" ? `<time class="task-link-time" datetime="${h(task.updated_at)}">${h(updated)}</time>` : ""}
      </span>
      ${task.video?.status === "running" ? '<small class="task-draft">生成中</small>' : ""}
      ${["queued","analyzing","exporting","cancelling"].includes(task.video?.annotations?.status) ? '<small class="task-draft">标注中</small>' : ""}
      ${draft ? '<small class="task-draft">草稿</small>' : ""}
    </button>`;
  }).join("");
}

function taskVersionsView(task, cases, activeId) {
  if (!task || !task.case_ids.length) return "";
  const records = new Map(cases.map(record => [record.id, record]));
  const versions = new Map(task.case_ids.map((id, i) => [id, `V${String(i + 1).padStart(2, "0")}`]));
  const cards = task.case_ids.map(id => {
    const record = records.get(id);
    if (!record) return "";
    const active = id === activeId;
    const parent = versions.get(record.parent_case_id);
    return `<button type="button" class="task-version${active ? " is-current" : ""}" data-act="task-version" data-case-id="${h(id)}"
      ${active ? 'aria-current="step"' : ""}>
      <img src="${h(mediaUrl(record.after_url))}" loading="lazy" alt="">
      <span class="task-version-copy">
        <span class="version-label"><b>${versions.get(id)}</b>${parent ? `<span>来自</span><code>${parent}</code>` : '<span>源图</span>'}</span>
        <span class="version-title"${sourceText(record)} title="${h(record.title)}">${h(record.title)}</span>
      </span>
    </button>`;
  }).join("");
  return `<section class="task-revisions" aria-label="版本记录">
    <div class="task-revisions-head">${icon("layers")}<h2>版本记录</h2><span>${task.case_ids.length}</span></div>
    <div class="task-revision-row">${cards}</div></section>`;
}
;
"use strict";

let videoPollTimer;

// Update only the task list when a background clip finishes so an open image
// editor, its unsaved input and an unrelated video player stay untouched.
function videoBusy(task) {
  return task.video?.status === "running" ||
    ["queued","analyzing","exporting","cancelling"].includes(task.video?.annotations?.status);
}

function watchVideoTasks() {
  clearTimeout(videoPollTimer);
  const pending = state.tasks.filter(videoBusy);
  if (!pending.length) return;
  videoPollTimer = setTimeout(async () => {
    let redraw = false, changed = false;
    for (const task of pending) {
      if (!state.tasks.includes(task)) continue;
      const visible = () => state.route === "workspace" && state.taskId === task.id;
      try {
        const {task:next} = await api("/api/tasks/" + task.id);
        if (!state.tasks.includes(task)) continue;
        if (visible() && $("#video-notice") && task.video.status === "running") $("#video-notice").textContent = "";
        if (!next.video || next.video.status === "running") continue;
        if (task.video.status === "ready") {
          const before = task.video.annotations?.status;
          task.video = next.video;
          if (visible()) renderVideoAnnotations(task);
          if (before !== task.video.annotations?.status) changed = true;
          continue;
        }
        rememberTask(next);
        changed = true;
        if (visible()) redraw = true;
      } catch (err) {
        if (visible() && $("#video-notice")) $("#video-notice").textContent = err.message;
      }
    }
    if (redraw) return render();
    if (changed) $("#task-list").innerHTML = taskSidebarView(state.tasks, state.route === "workspace" ? state.taskId : null);
    watchVideoTasks();
  }, 2500);
}

function videoModal(taskId, previous = null) {
  const config = state.config.video_generation;
  if (!config?.selective_analysis) {
    modal("生成视频", '<p class="form-help">请重启本地工作台，启用按需视频分析。</p>');
    return;
  }
  if (!config.available) {
    modal("生成视频", `<p class="form-help">请先在设置中连接 Google Gemini。</p>
      ${btn("打开 API 与模型设置", "api-settings", "lime")}`);
    return;
  }
  const options = config.durations.map(n => `<option value="${n}" ${n === (previous?.seconds || 5) ? "selected" : ""}>${n} s</option>`).join("");
  modal("生成视频", `<form id="video-generator" data-task-id="${h(taskId)}">
    <div class="video-meta">${icon("video")}<strong>Gemini Omni 1.2 Flash</strong><span>16:9　·　720p</span></div>
    <label>视频描述<textarea class="input" required maxlength="2000" rows="4" name="prompt" placeholder="描述场景、人物动作和镜头变化…">${h(previous?.prompt || "")}</textarea></label>
    <label class="video-source">
      <input type="file" name="source_image" accept="image/png,image/jpeg,image/webp" aria-label="选择参考图">
      <span class="video-ref">${icon("upload")}</span>
      <span><strong>添加参考图（可选）</strong><small>PNG、JPEG 或 WebP，最大 8 MiB</small></span>
    </label>
    <button class="text-btn" type="button" id="remove-video-source" hidden>移除参考图</button>
    <div class="video-options">
      <label>项目名称（可选）<input name="title" class="input" maxlength="160" placeholder="留空使用创建时间" value="${h(previous?.title || "")}"></label>
      <label>视频时长<select name="seconds">${options}</select></label>
    </div>
    <p class="form-help">生成将调用 Gemini API，按服务商费率计费。</p>
    <p class="form-help">默认仅生成视频。完成后可选择需要的逐帧分析项目。</p>
    ${formEnd("生成视频")}</form>`);
  const form = $("#video-generator"), file = form.elements.source_image;
  const remove = $("#remove-video-source"), art = $(".video-ref", form);
  const submit = $('button[type=submit]', form);
  const sync = () => {submit.disabled = !form.elements.prompt.value.trim() || busy;};
  form.elements.prompt.oninput = sync;
  let preview;
  const reset = () => {
    if (preview) URL.revokeObjectURL(preview);
    preview = null;
    art.innerHTML = icon("upload");
    remove.hidden = true;
  };
  file.onchange = () => {
    formError("");
    reset();
    if (!file.files.length) return;
    try {
      preview = URL.createObjectURL(validateUpload(file.files[0]));
      const img = new Image();
      img.alt = "";
      img.src = preview;
      art.replaceChildren(img);
      remove.hidden = false;
    } catch (err) { file.value = ""; formError(err.message); }
  };
  remove.onclick = () => {file.value = ""; reset();};
  dialog.addEventListener("close", reset, {once:true});
  sync();
  form.elements.prompt.focus();
}

async function submitVideo(form) {
  const f = form.elements, file = f.source_image.files[0];
  const data = {task_id:form.dataset.taskId, prompt:f.prompt.value.trim(), title:f.title.value.trim(),
    seconds:Number(f.seconds.value)};
  if (file) data.source_image = await asDataURL(validateUpload(file));
  const {task} = await post("/api/videos", data);
  rememberTask(task);
  if (form.isConnected && dialog.open) {
    draftChanged = false;
    dialog.close();
    showWorkspaceSelection(task.id, null);
  }
}

function renderVideoTask(body, task) {
  const v = task.video;
  const ready = v.status === "ready", failed = v.status === "failed";
  const url = packUrl(`/api/videos/${task.id}/clip.mp4`);
  body.innerHTML = `<section class="video-workspace">
    <div class="video-meta">${icon("video")}<strong>Gemini Omni 1.2 Flash</strong>
      <span>720p　·　${v.seconds} s</span>
      ${ready ? `<button type="button" class="btn secondary" id="video-frame" title="提取单帧将新建图片任务并自动标注，可能产生 API 费用。" disabled>${icon("scene")}<span>提取当前帧</span></button>
        <a class="btn lime" download="${h(task.id)}.mp4" href="${h(url)}">${icon("download")}<span>下载 MP4</span></a>` : ""}</div>
    ${ready ? `<video id="generated-clip" src="${h(url)}" controls playsinline preload="auto"></video>`
      : `<div class="video-pending" role="status">${failed ? icon("video") : '<div class="video-spinner"></div>'}
        <h2>${failed ? "视频未生成" : "正在生成视频"}</h2>
        <p>${failed ? h(v.error) : "可以切换任务，生成完成后从左侧任务列表查看。"}</p></div>`}
    ${ready ? '<div id="video-analysis" aria-live="polite"></div>' : ""}
    <p class="form-help" id="video-notice" role="status">${ready ? "提取单帧将新建图片任务并自动标注，可能产生 API 费用。" : ""}</p>
    <div class="video-actions">
      <div><small>视频描述</small><p data-i18n-skip>${h(v.prompt)}</p></div>
      ${failed ? '<button type="button" class="btn secondary" id="video-retry">新建视频任务</button>' : ""}
    </div>
  </section>`;
  const notice = $("#video-notice");
  if (ready) {
    const video = $("#generated-clip"), capture = $("#video-frame");
    video.onloadeddata = () => {capture.disabled = false;};
    if (video.readyState >= 2) capture.disabled = false;
    renderVideoAnnotations(task);
    video.onerror = () => {notice.textContent = "播放失败，请下载视频后查看。";};
    capture.onclick = async () => {
      capture.disabled = true;
      video.pause();
      notice.textContent = "正在保存当前帧并启动自动标注…";
      try {
        const canvas = document.createElement("canvas");
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;
        canvas.getContext("2d").drawImage(video, 0, 0);
        const image = canvas.toDataURL("image/png");
        const name = task.title.slice(0,130) + " · " + video.currentTime.toFixed(2) + "s";
        const draft = await post("/api/tasks", {request_id:crypto.randomUUID(),title:name});
        const result = await post("/api/screenshots", {task_id:draft.task.id,title:name,source_image:image});
        rememberTask(result.task);
        if (!state.cases.some(c=>c.id===result.case.id)) state.cases.push(result.case);
        if (capture.isConnected) showWorkspaceSelection(result.task.id, result.case.id);
      } catch (error) { notice.textContent = error.message; }
      finally {capture.disabled = false;}
    };
  } else if (failed) {
    $("#video-retry").onclick = async () => {
      await beginTask("new-task");
      if (getTask()?.status === "draft") videoModal(state.taskId,v);
    };
  }
}
;
"use strict";

const videoFeatureNames = {
  people:"人物框与轨迹", ocr:"OCR 文字框", depth:"相对深度图", segmentation:"语义与实例分割",
};
const videoFeatureKeys = Object.keys(videoFeatureNames);

function videoFeatures(receipt) {
  // A v1 result had every layer. An idle clip has no implicit selection.
  return Array.isArray(receipt.features)
    ? videoFeatureKeys.filter(key => receipt.features.includes(key))
    : receipt.status === "ready" ? videoFeatureKeys : [];
}

function videoFeatureSummary(features) {
  return features.map(key => `<span>${videoFeatureNames[key]}</span>`).join(" · ");
}

function videoPicker(receipt, current, saved) {
  if (!state.config.video_generation?.selective_analysis)
    return '<small>请重启本地工作台，启用按需视频分析。</small>';
  const choices = videoFeatureKeys.map(key => `<label>
    <input type="checkbox" data-video-feature value="${key}" ${current.includes(key) ? "checked" : ""}>
    <span>${videoFeatureNames[key]}</span></label>`).join("");
  const cached = saved.map((features,i) => `<button type="button" data-saved-analysis="${i}">
    ${videoFeatureSummary(features)}</button>`).join("");
  return `<details data-video-picker ${receipt.status === "ready" && !receipt.ocr_missing ? "" : "open"}>
    <summary>${receipt.status === "ready" ? "调整分析项目" : "逐帧分析（可选）"}</summary>
    <div class="video-feature-list" role="group" aria-label="逐帧分析（可选）">
      ${choices}
      <button type="button" class="text-btn" data-video-all>全选项目</button>
    </div>
    ${cached ? `<div class="video-saved"><span>已保存的组合</span>${cached}</div>` : ""}
    <div class="video-analysis-row">
      <small>本地逐帧计算较耗时，首次使用可能下载模型。仅处理勾选项。</small>
      <button type="button" id="video-annotate" class="btn lime" disabled>开始分析</button>
    </div>
    <small role="alert" hidden></small>
  </details>`;
}

function videoResult(receipt, features, taskId, src) {
  const stat = (name,value) => `<span>${name}</span> <b>${value}</b>`;
  const people = features.includes("people"), ocr = features.includes("ocr");
  const panels = (people || ocr) && features.includes("depth") && features.includes("segmentation");
  return `<div class="video-analysis-row">
    <div class="video-switch" role="group" aria-label="视频预览">
      <button type="button" aria-pressed="true" data-preview="clip.mp4">原视频</button>
      <button type="button" aria-pressed="false" data-preview="preview.mp4">${panels ? "四宫格" : "分析预览"}</button>
    </div>
    <a class="btn secondary" href="${h(src("preview.mp4"))}" download="${h(taskId)}-preview.mp4">${icon("download")}<span>下载预览</span></a>
    <a class="btn lime" href="${h(src("annotations.zip"))}" download="${h(taskId)}-annotations.zip">${icon("download")}<span>导出标注包</span>
      <b>${(receipt.sizes["annotations.zip"]/1048576).toFixed(1)} MiB</b></a>
  </div>
  <div class="video-stats">${stat("总帧数",receipt.frames)}
    ${people ? stat("人物框",receipt.people) + stat("人物轨迹",receipt.tracks) : ""}
    ${ocr ? stat("OCR 文本框",receipt.ocr) + stat("含稳定读数的帧",receipt.ocr_frames+" / "+receipt.frames) : ""}
    ${videoFeatureSummary(features.filter(key => key === "depth" || key === "segmentation"))}
  </div>
  <small>压缩包包含原视频、分析预览、逐帧原图及所选数据。</small>
  ${ocr && receipt.ocr_missing ? '<small role="alert">部分帧的 OCR 不可用。请在本地模型中安装并验证 PP-OCR。Windows 用户也可检查 OCR 语言包。</small>' : ""}`;
}

function bindVideoPreview(panel, src) {
  const video = $("#generated-clip"), capture = $("#video-frame");
  const controls = panel.querySelectorAll("[data-preview]");
  const select = control => {
    if (!control || control.getAttribute("aria-pressed") === "true") return;
    const playing = !video.paused, time = video.currentTime;
    for (const option of controls) option.setAttribute("aria-pressed", String(control === option));
    const preview = control.dataset.preview === "preview.mp4";
    capture.hidden = preview;
    capture.disabled = true;
    $("#video-notice").textContent = preview ? "切回原视频即可提取单帧。" :
      "提取单帧将新建图片任务并自动标注，可能产生 API 费用。";
    video.onloadedmetadata = () => {
      video.currentTime = Math.min(time, video.duration);
      if (playing) video.play().catch(()=>{});
    };
    video.src = src(control.dataset.preview);
  };
  for (const control of controls) control.onclick = () => select(control);
  return () => select(controls[0]);
}

function renderVideoAnnotations(task) {
  const panel = $("#video-analysis");
  if (!panel || getTask()?.id !== task.id) return;
  const v = task.video, a = v.annotations || {status:"idle"};
  const src = file => packUrl("/api/videos/" + task.id + "/" + file);
  const current = videoFeatures(a);
  if (videoBusy(task)) {
    const stages = {cancelling:"正在取消",queued:"等待标注",analyzing:"正在逐帧标注",exporting:"正在合成预览并打包"};
    panel.innerHTML = `<div class="video-analysis-row"><strong>${stages[a.status]}</strong>
      <progress aria-label="标注进度" ${a.total ? `value="${a.done}" max="${a.total}"` : ""}></progress>
      <span>${a.total ? `${a.done} / ${a.total}` : ""}</span></div>
      <small>${videoFeatureSummary(current)}</small>
      <small>正在本地处理，请保持工作台服务开启。</small>`;
    return;
  }
  const saved = (a.cached_features || []).map(features => videoFeatures({features})).filter(list => list.length);
  const ready = a.status === "ready";
  panel.innerHTML = (ready ? videoResult(a, current, task.id, src)
    : a.status === "idle" ? "" : a.status === "cancelled" ? '<small role="status">已取消分析，原视频和已完成的帧已保留。</small>' : '<small role="alert">标注中断或失败，原视频已保留。请检查本地模型和磁盘空间。</small>') +
    videoPicker(a, current, saved);
  const showOriginal = bindVideoPreview(panel, src);
  const picker = panel.querySelector("[data-video-picker]");
  if (!picker) return;
  const boxes = [...picker.querySelectorAll("[data-video-feature]")];
  const start = picker.querySelector("#video-annotate");
  const all = picker.querySelector("[data-video-all]");
  const error = picker.querySelector("[role=alert]");
  const presets = picker.querySelectorAll("[data-saved-analysis]");
  const selected = () => boxes.filter(box=>box.checked).map(box=>box.value);
  function sync() {
    const features = selected();
    const same = features.join() === current.join();
    const cached = saved.some(items => items.join() === features.join());
    const complete = ready && same && !a.ocr_missing;
    all.textContent = features.length === boxes.length ? "清空选择" : "全选项目";
    start.disabled = !features.length || complete;
    start.textContent = complete ? "已是当前结果" : cached ? "打开已保存结果" :
      same && features.length ? "继续分析" : "开始分析";
    error.hidden = true;
  }
  picker.onchange = sync;
  all.onclick = () => {
    const check = selected().length < boxes.length;
    for (const box of boxes) box.checked = check;
    sync();
  };
  for (const preset of presets) preset.onclick = () => {
    for (const box of boxes) box.checked = saved[preset.dataset.savedAnalysis].includes(box.value);
    sync();
  };
  sync();
  start.onclick = async () => {
    const features = selected();
    if (start.disabled || !features.length) return;
    const controls = [start, all, ...presets, ...boxes];
    for (const control of controls) control.disabled = true;
    error.hidden = true;
    showOriginal();
    try {
      const {task:updated} = await post("/api/videos/annotate", {task_id:task.id, sha256:v.sha256, features});
      if (!state.tasks.includes(task)) return;
      task.video = updated.video;
      if (start.isConnected) renderVideoAnnotations(task);
      $("#task-list").innerHTML = taskSidebarView(state.tasks, state.route === "workspace" ? state.taskId : null);
      watchVideoTasks();
    } catch (err) {
      if (!start.isConnected) return;
      for (const control of controls) control.disabled = false;
      error.textContent = err.message;
      error.hidden = false;
    }
  };
}
;
"use strict";

function getTask() {
  return state.tasks.find(task => task.id === state.taskId);
}

// New edit tools return their saved case immediately. Follow its image parent
// until the next catalog refresh supplies the server's complete version list.
function taskForCase(id) {
  const seen = new Set();
  while (id && !seen.has(id)) {
    const task = state.tasks.find(item => item.case_ids.includes(id));
    if (task) return task;
    seen.add(id);
    id = state.cases.find(item => item.id === id)?.parent_case_id;
  }
  return null;
}

function rememberTask(task) {
  state.tasks = [task, ...state.tasks.filter(item => item.id !== task.id)];
}

// A version has its own before/after comparison and overlay preferences.
const viewerChoices = new Map();
function rememberViewerChoice() {
  if (state.activeId && !state.predRun)
    viewerChoices.set(state.activeId, {mode: state.mode, boxes: state.boxes, ocr:state.ocr, cut: state.cut});
}

function selectViewer(c, params = null, fromExperiment = false) {
  state.viewerCaseId = c?.id ?? null;
  const saved = viewerChoices.get(c?.id);
  state.cut = saved?.cut ?? 50;
  const toggle = params?.get("boxes");
  const linked = toggle === "0" || toggle === "1";
  const auto = Boolean(state.taskId && c?.source_kind === "model_edit" && c.objects?.length);
  state.boxes = fromExperiment || (linked ? toggle === "1" : saved?.boxes ?? auto);
  const parentOcr = viewerChoices.get(c?.parent_case_id)?.ocr;
  state.ocr = !fromExperiment && (params?.has("ocr") ? params.get("ocr") === "1" : saved?.ocr ?? parentOcr ?? false);
  const view = params?.get("view");
  const chosen = ["compare", "after", "difference"].includes(view) ? view : !linked && saved?.mode;
  const source = comparisonSource(c);
  state.mode = fromExperiment || !source || (source.reference && chosen === "difference")
    ? "after" : chosen || "after";
  if (c && !fromExperiment && (linked || chosen || params?.has("ocr"))) rememberViewerChoice();
}

function showWorkspaceSelection(taskId, caseId, fromExperiment = false) {
  state.taskId = taskId;
  state.activeId = caseId;
  if (!fromExperiment) state.predRun = null;
  state.route = "workspace";
  selectViewer(getCase(), null, fromExperiment);
  const url = new URL(location.href);
  for (const [key, value] of [["task", taskId], ["case", caseId]]) {
    if (value) url.searchParams.set(key, value);
    else url.searchParams.delete(key);
  }
  url.searchParams.delete("boxes");
  url.searchParams.delete("ocr");
  url.searchParams.delete("view");
  url.searchParams.delete("layout");
  url.hash = "workspace";
  if (url.href !== location.href) history.pushState(null, "", url);
  render();
}

function loadWorkspaceSelection(restoreView = false) {
  const params = new URLSearchParams(location.search);
  const taskId = params.get("task"), requested = params.get("case");
  const task = state.tasks.find(item => item.id === taskId);
  const member = requested && (state.catalogReady === false || state.cases.some(item => item.id === requested));
  if (taskId && !task) {
    state.taskId = state.activeId = null;
    toast("当前工作区找不到此任务。");
    return;
  }
  if (task) {
    state.taskId = task.id;
    const inside = member && (task.case_ids.includes(requested) || taskForCase(requested)?.id === task.id);
    state.activeId = inside ? requested : task.latest_case_id;
    if (requested && requested !== state.activeId) toast("当前任务中找不到此版本。");
  } else {
    state.activeId = member ? requested : null;
    state.taskId = member ? taskForCase(requested)?.id || null : null;
    if (requested && !member) toast("当前数据包中找不到指定样本。");
  }
  const c = getCase();
  if (restoreView || c?.id !== state.viewerCaseId)
    selectViewer(c, !requested || requested === c?.id ? params : null);
}

let taskRequestId = null, creatingTask = null;
async function beginTask(action, referenceCase = null, useCurrentReference = false) {
  const origin = location.href;
  const choice = {action, referenceCase, useCurrentReference};
  if (creatingTask) {
    // The source cards are already clickable while the new draft's POST is in flight.
    // Keep the first choice on that draft, without creating another one.
    if (creatingTask.origin === origin && creatingTask.choice.action === "new-task" &&
        ["task-upload", "task-generate", "task-video"].includes(action)) {
      creatingTask.choice = choice;
    }
    return;
  }
  creatingTask = {origin, choice};
  const existing = getTask();
  const starter = document.querySelector("#new-task");
  if (starter) starter.disabled = true;
  try {
    let task = existing;
    if (action === "new-task" || !task || task.status !== "draft") {
      // A lost response can be retried without leaving a duplicate draft.
      taskRequestId ??= crypto.randomUUID();
      const result = await post("/api/tasks", {request_id: taskRequestId});
      task = result.task;
      if (!task?.id) throw new Error("服务返回了无效的数据，请刷新后重试。");
      rememberTask(task);
      taskRequestId = null;
    }
    if (origin !== location.href) { render(); return; }
    ({action, referenceCase, useCurrentReference} = creatingTask.choice);
    showWorkspaceSelection(task.id, task.latest_case_id);
    if (action === "task-video") videoModal(task.id);
    if (action === "task-upload") screenshotModal(task.id);
    if (action === "task-generate") sceneGenerationModal(referenceCase, task.id, useCurrentReference);
    if (action === "new-task") document.querySelector('[data-act="task-upload"]')?.focus();
  } catch (error) {
    toast(error.message);
  } finally {
    creatingTask = null;
    if (starter) starter.disabled = false;
  }
}

let pendingCatalog = null;
function ensureCatalog() {
  if (state.catalogReady) return Promise.resolve(true);
  if (pendingCatalog) return pendingCatalog;
  const version = state.loadVersion;
  pendingCatalog = api("/api/cases").then(catalog => {
    if (version !== state.loadVersion) return false;
    state.cases = catalog.cases;
    state.catalogReady = true;
    state.catalogError = "";
    loadWorkspaceSelection();
    return true;
  }).catch(error => {
    if (version === state.loadVersion) state.catalogError = error.message;
    return false;
  }).finally(() => {
    pendingCatalog = null;
    render();
  });
  return pendingCatalog;
}

// Session storage belongs to this browser tab. Only unsent text is persisted.
const composerDraftPrefix = "razerimagelab.edit-draft.v1/";
const composerDrafts = new Map();
const unsavedComposerKeys = new Set();
try {
  for (let i = 0; i < sessionStorage.length; i++) {
    const key = sessionStorage.key(i);
    if (!key?.startsWith(composerDraftPrefix)) continue;
    const value = sessionStorage.getItem(key);
    if (value && value.length <= 2000) composerDrafts.set(key, value);
  }
} catch { /* In-memory drafts still work when browser storage is unavailable. */ }

function composerKey(taskId, caseId) {
  const {workspace_id, dataset_id, pack} = state.config;
  const scope = workspace_id && dataset_id ? composerDraftPrefix + workspace_id + "/" + dataset_id : "memory";
  return [scope, pack || "base", taskId, caseId].join("/");
}

function saveComposerDraft(key, value) {
  if (value) composerDrafts.set(key, value);
  else composerDrafts.delete(key);
  if (value) unsavedComposerKeys.add(key);
  else unsavedComposerKeys.delete(key);
  if (!key.startsWith(composerDraftPrefix)) return;
  try {
    if (value) sessionStorage.setItem(key, value);
    else sessionStorage.removeItem(key);
    unsavedComposerKeys.delete(key);
  } catch { /* Storage may be disabled or full; keep the in-memory edit usable. */ }
}

const composerErrors = new Map();
const composerJobs = new Set();
function taskComposerView(task, image) {
  const key = composerKey(task.id, image.id);
  const pending = composerJobs.has(key), draft = composerDrafts.get(key) || "";
  const enabled = (state.config.image_edit_available ?? state.config.gemini_available) && !pending;
  const message = composerErrors.get(key) || (!(state.config.image_edit_available ?? state.config.gemini_available)
    ? "请先在 API 与模型设置中连接图像服务。" : "");
  // HTML consumes one newline at the start of a textarea. Supply it before the exact draft.
  return `<form id="task-composer" class="task-composer" data-task-id="${h(task.id)}" data-case-id="${h(image.id)}" aria-busy="${pending}">
    <label for="task-instruction">编辑指令</label>
    <div class="composer-input"><textarea id="task-instruction" name="instruction" rows="2" maxlength="2000" required
      placeholder="下一步想怎样修改这张图像？" aria-describedby="task-edit-status" ${pending ? "disabled" : ""}>
${h(draft)}</textarea>
    <div class="composer-controls"><span data-i18n-skip>${h(state.config.agents?.edit?.split(":")[0] === "openai" ? "OpenAI" : state.config.agents?.edit?.startsWith("compatible:") ? "OpenAI Compatible" : "Gemini")}</span>
      <button type="submit" class="btn lime" ${enabled && draft.trim() ? "" : "disabled"}>${icon("arrow")}执行编辑</button></div></div>
    <p id="task-edit-status" class="composer-feedback" role="status" ${message ? "" : "hidden"}>${h(message)}</p>
    ${modelProgress("正在编辑并审查画面…", pending)}</form>`;
}

function bindTaskComposer() {
  const form = document.querySelector("#task-composer");
  if (!form) return;
  const {taskId, caseId} = form.dataset;
  const key = composerKey(taskId, caseId);
  const field = form.elements.instruction, send = form.querySelector("[type=submit]");
  field.oninput = () => {
    saveComposerDraft(key, field.value);
    composerErrors.delete(key);
    form.querySelector(".composer-feedback").hidden = true;
    send.disabled = !field.value.trim() || !(state.config.image_edit_available ?? state.config.gemini_available) || composerJobs.has(key);
  };
  field.onkeydown = event => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.isComposing) {
      event.preventDefault();
      if (!event.repeat && !send.disabled) form.requestSubmit();
    }
  };
  form.onsubmit = async event => {
    event.preventDefault();
    const submittedText = field.value;
    const instruction = submittedText.trim();
    if (!instruction || !(state.config.image_edit_available ?? state.config.gemini_available) || composerJobs.has(key)) return;
    composerJobs.add(key);
    saveComposerDraft(key, submittedText);
    composerErrors.delete(key);
    form.setAttribute("aria-busy", "true");
    form.querySelector(".composer-feedback").hidden = true;
    let saved;
    try {
      const result = await postModelEdit(form, "/api/edits/gemini", {case_id: caseId, frame: "after", instruction});
      if (!result.case?.id || result.case.parent_case_id !== caseId) throw new Error("服务返回了无效的数据，请刷新后重试。");
      saved = result.case;
      if (composerDrafts.get(key) === submittedText) saveComposerDraft(key, "");
      state.cases = [saved, ...state.cases.filter(record => record.id !== saved.id)];
      const owner = state.tasks.find(item => item.id === taskId);
      if (owner && !owner.case_ids.includes(saved.id)) {
        rememberTask({...owner, latest_case_id: saved.id, case_ids: [...owner.case_ids, saved.id]});
      }
    } catch (error) {
      if (composerDrafts.get(key) === submittedText) composerErrors.set(key, error.message);
    } finally {
      composerJobs.delete(key);
    }
    const stillHere = activeRoute() === "workspace" && state.taskId === taskId && state.activeId === caseId;
    if (stillHere && saved && !composerDrafts.has(key) && !dialog.open && !creatingTask) {
      selectCase(saved.id);
      toast("编辑已保存为新版本。");
    } else if (stillHere) {
      render();
    } else if (saved) {
      // Completing an earlier edit can update navigation without replacing the
      // current task's textarea, cursor, version selection or modal.
      $("#task-list").innerHTML = taskSidebarView(state.tasks, activeRoute() === "workspace" ? state.taskId : null);
      const versions = $(".task-revisions");
      if (versions && state.taskId === taskId) versions.outerHTML = taskVersionsView(getTask(), state.cases, state.activeId);
    }
  };
}
;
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
;
"use strict";

FrameI18n.add({
  "任务中心":"Task center", "正在取消":"Cancelling", "任务已取消。":"Task cancelled.",
  "转到任务中心":"View in task center", "数据完整性":"Data integrity",
  "任务结果暂时无法确认。请先到任务中心核对，避免重复提交。":"Check the task center before submitting again. The result could not be confirmed.",
  "任务已取消，可在任务中心继续。":"Task cancelled. Resume it from the task center.",
  "未能确认模型调用结果。请先核对服务商记录，避免重复计费。":"The model response is unknown. Check provider records before resubmitting to avoid duplicate charges.",
  "未能完成此步骤，请在任务中心查看。":"Step incomplete. Check the task center.",
  "成图已保存。可在任务中心继续后续步骤，无需重新绘图。":"Image saved. Resume the remaining steps in the task center.",
  "图像处理未完成，请在任务中心查看。":"Image processing incomplete. Check the task center.",
  "此任务正在创建首张图像，请在任务中心查看。":"The first image is already in progress. Check the task center.",
  "此请求编号已用于不同的任务参数。":"These options differ from the original request. Check the task center first.",
  "来源图像已变化，请刷新后重试。":"The source image has changed. Refresh and try again.",
  "标注已取消":"Annotations cancelled", "已取消分析，原视频和已完成的帧已保留。":"Analysis cancelled. The clip and completed frames are saved.",
});

// One group per immutable image version or clip. A failed step is never hidden
// by a sibling that completed successfully.
const jobGroups = (rows, search = "") => {
  const groups = new Map();
  for (const row of rows) {
    // Several edits can run from the same task before their output IDs exist.
    const key = row.case_id || (row.lane.startsWith("video_") && row.task_id) || row.id;
    if (!groups.has(key)) groups.set(key, {key, rows:[], updated:row.updated});
    const group = groups.get(key);
    group.rows.push(row);
    group.updated = Math.max(group.updated, row.updated);
  }
  const ranking = ["running", "cancelling", "queued", "failed", "partial", "needs_review", "superseded", "cancelled", "ready"];
  const order = ["image_import","image_generation","image_edit","annotations","perception","digits","video_generation","video_analysis"];
  const items = [];
  for (const group of groups.values()) {
    const {rows} = group;
    const query = search.trim().toLowerCase();
    if (query && ![group.key, rows[0].title, rows[0].task_id].some(v=>v?.toLowerCase().includes(query))) continue;
    rows.sort((a,b)=>order.indexOf(a.lane)-order.indexOf(b.lane));
    group.integrity = rows.find(row=>row.integrity)?.integrity;
    const dataState = {review:"needs_review",failed:"failed"}[group.integrity] || "ready";
    const rank = Math.min(ranking.indexOf(dataState), ...rows.map(row=>ranking.indexOf(row.state)));
    group.state = ranking[rank];
    group.filter = rank <= 2 ? "active" : rank <= 6 ? "attention" : rank === 7 ? "cancelled" : "done";
    items.push(group);
  }
  return items.sort((a,b)=>Number(b.filter==="active")-Number(a.filter==="active") || b.updated-a.updated);
};

const jobLabels = {
  render:["图像导入、生成与编辑","image import, generation & editing"],
  image_generation:["图像生成","Image generation"], image_edit:["图像编辑","Image edit"], image_import:["图像导入","Image import"],
  preparing:["准备输入","Preparing input"], drawing:["处理画面","Rendering"], checking:["校验成图","Checking image"],
  saving:["保存图像","Saving image"], publishing:["启动标注","Starting annotations"],
  uncertain_result:["结果未知，先核对服务商记录，避免重复计费","Result unknown. Check provider records before resubmitting."],
  checkpoint:["从已保存的结果继续","Resume from saved output"],
  preflight_failed:["输入或配置检查失败","Check input and settings"],
  annotations:["图像标注","Image labels"], perception:["深度与分割","Depth & masks"], digits:["数字复核","Digit review"],
  video_analysis:["视频分析","Video analysis"], video_generation:["视频生成","Video generation"],
  ready:["已完成","Completed"], running:["运行中","Running"], queued:["排队中","Queued"], cancelling:["正在取消","Cancelling"],
  failed:["失败","Failed"], cancelled:["已取消","Cancelled"], partial:["部分完成","Partial"], superseded:["版本失效","Outdated"],
  needs_review:["待复核","Review needed"], starting:["正在准备","Preparing"], generation:["等待生成结果","Waiting for result"],
  hud:["HUD 字段","HUD fields"], ocr:["OCR 文字","OCR text"], people:["人物检测","People"], vehicles:["车辆检测","Vehicles"],
  discovery:["发现可标注内容","Discovering labels"],
  labels:["保存标签","Saving labels"], layout:["分析布局","Reading layout"], depth:["深度估计","Depth"], segmentation:["分割","Segmentation"],
  review:["复核实例","Reviewing instances"], bundle:["打包","Packaging"], locate:["定位数字","Locating digits"], verify:["验证读数","Checking values"],
  analyzing:["逐帧分析","Analyzing frames"], exporting:["合成与导出","Rendering export"],
  paused:["队列已暂停","Queue paused"], dependency:["等待上游标注","Waiting for labels"], interrupted:["上次运行中断","Interrupted"],
  busy:["等待同一版本","Waiting for this version"], cpu_busy:["CPU 负载较高","High CPU load"], low_memory:["可用内存不足","Low available RAM"],
  low_vram:["可用显存不足","Low available VRAM"], capacity:["等待并发名额","Waiting for a slot"], heavy_capacity:["等待计算资源","Waiting for compute"],
  low_disk:["磁盘空间不足，新任务等待中","Low disk space, new work on hold"], disk_unavailable:["无法读取可用空间","Disk space unavailable"],
  worker_down:["有工作线程已停止","Worker offline"], worker_stalled:["有步骤长时间无进度","No recent progress"], worker_recovering:["工作线程恢复中","Worker recovering"],
  resource_busy:["等待调度","Waiting for scheduler"], hud_changed:["HUD 已变化，需重建","HUD changed, rebuild needed"],
  source_unavailable:["暂时无法读取原图","Source unavailable"], pack_unavailable:["等待数据包","Waiting for pack"],
  storage_unavailable:["存储暂不可用","Storage unavailable"], image_changed:["原图已更改","Source changed"],
  recovery_available:["可恢复查询，无需重新生成","Resume polling without resubmitting"], no_recovery:["请核对远端记录","Check provider records"],
  ocr_missing:["OCR 未完成","OCR incomplete"], analysis_failed:["分析失败，缓存已保留","Analysis failed, cache retained"],
  step_failed:["此步骤未完成","Step incomplete"], result_incomplete:["部分结果不可用","Some outputs unavailable"],
};

const jobText = (zh,en) => FrameI18n.locale === "en" ? en : zh;
const jobName = key => Object.hasOwn(jobLabels,key) ? jobText(...jobLabels[key]) : "";
const jobFilters = {all:["全部","All"], active:["进行中","Active"], attention:["需处理","Attention"], done:["已完成","Completed"], cancelled:["已取消","Cancelled"]};

// Only final image writes are submitted to the durable queue. Layout planning,
// mask previews and review reads keep their original request semantics.
function isImageJob(path) {
  return /^\/api\/(?:generations|screenshots|pairs|edits\/(?:gemini|remove|hud|hud-glyphs|composite|intent(?:\/gemini)?)|layouts\/[0-9a-f]{32}\/render)$/.test(path);
}

const unconfirmedImage = "任务结果暂时无法确认。请先到任务中心核对，避免重复提交。";
async function pollImageJob(id, progress, signal) {
  let failures = 0;
  while (!signal.aborted) {
    let row;
    try {
      row = await api("/api/jobs/images/" + id, {cache:"no-store", signal});
      failures = 0;
    } catch (error) {
      if (signal.aborted) break;
      if ((error.status && error.status < 500) || ++failures > 3) throw new Error(unconfirmedImage);
    }
    if (signal.aborted) break;
    if (row) {
      if (["ready","needs_review"].includes(row.state) && row.result?.case?.id) return row.result;
      if (row.state === "cancelled") throw new Error("任务已取消，可在任务中心继续。");
      if (row.reason === "uncertain_result") {
        throw new Error("未能确认模型调用结果。请先核对服务商记录，避免重复计费。");
      }
      if (["failed","needs_review"].includes(row.state)) {
        const error = new Error(row.error || "未能完成此步骤，请在任务中心查看。");
        error.status = row.status;
        error.code = row.code;
        throw error;
      }
      if (!["queued","running","cancelling"].includes(row.state)) throw new Error(unconfirmedImage);
      progress(row);
    }
    // Only retry status reads. A failed POST or an unknown provider result must
    // never cause a second draw from this page.
    await new Promise(done => {
      const finish = () => {
        clearTimeout(timer);
        signal.removeEventListener("abort",finish);
        done();
      };
      const timer = setTimeout(finish, failures ? 1000 * failures : 850);
      signal.addEventListener("abort",finish,{once:true});
    });
  }
  throw new Error(unconfirmedImage);
}

async function postImageJob(path, options) {
  const header = dialog.open && busy && $(".dialog-head", dialog);
  const composer = !header && path === "/api/edits/gemini" && $("#task-composer .model-progress");
  options.headers["X-ImageLab-Queue"] = "1";
  let receipt;
  try {
    receipt = await api(path, options);
  } catch (error) {
    if (!error.status) throw new Error(unconfirmedImage);
    throw error;
  }
  if (receipt.case?.id) return receipt; // Older synchronous workbench.
  const token = /^render:([0-9a-f]{32})$/.exec(receipt.job_id)?.[1];
  if (!token) throw new Error(unconfirmedImage);
  const controller = new AbortController();
  let strip;
  if (header?.isConnected && dialog.open) {
    strip = document.createElement("div");
    strip.className = "jc-wait";
    strip.innerHTML = `<span role="status"></span><button class="jc-transfer" type="button">${icon("queue")}转到任务中心</button>`;
    header.append(strip);
    $("button", strip).onclick = () => {
      // Close only this submission and stop waiting. The server owns the task.
      controller.abort();
      draftChanged = false;
      dialog.close();
      navigate("jobs");
    };
  }
  const status = strip ? $("span",strip) : composer && $('[role="status"]',composer);
  const progress = row => {
    if (status) status.textContent = jobName(row.reason) ||
      (row.state==="running" && jobName(row.stage)) || jobName(row.state);
  };
  progress(receipt);
  try {
    return await pollImageJob(token, progress, controller.signal);
  } finally {
    strip?.remove();
  }
}

function jobResources(stats) {
  const t = jobText;
  const memory = (label, total, free) => {
    const known = total > 0 && Number.isFinite(free);
    return metric(label, known ? 100*(total-free)/total : null,
      known ? `${((total-free)/1024).toFixed(1)} / ${(total/1024).toFixed(1)} GB` : "—");
  };
  function metric(label, percent, text) {
    return `<div class="jc-metric"><div><span>${label}</span><b>${text}</b></div>
      <progress max="100" value="${Number.isFinite(percent) ? Math.round(percent) : 0}" aria-label="${label}"></progress></div>`;
  }
  return `<div class="jc-slots"><i>${icon("pulse")}</i><div>
    <span>${t("并发任务","Active slots")}</span><strong>${stats.active} <small>/ ${stats.limit}</small></strong></div></div>
    ${metric("CPU",stats.cpu_percent,Number.isFinite(stats.cpu_percent) ? Math.round(stats.cpu_percent)+"%" : "—")}
    ${memory(t("内存","RAM"),stats.memory_total_mb,stats.memory_available_mb)}
    ${memory(t("显存","VRAM"),stats.gpu_total_mb,stats.gpu_available_mb)}
    <div class="jc-modes" role="group" aria-label="${t("调度模式","Scheduling mode")}">
    ${["auto","eco"].map(mode=>`<button type="button" data-jc="mode" data-value="${mode}" aria-pressed="${stats.mode===mode}"
      title="${mode==="auto" ? t("根据本机负载调节并发","Adjust concurrency to device load") : t("一次运行一个后台分析步骤","Run one background analysis at a time")}">
      ${mode==="auto" ? t("自动","Auto") : t("低占用","Eco")}</button>`).join("")}</div>`;
}

function jobStep(row) {
  const t = jobText;
  const {state,total,done,lane} = row;
  const live = ["running","cancelling"].includes(state);
  const video = lane === "video_analysis";
  const stage = live && row.stage === "digits" ? t("读取数字","Reading digits") : live && jobName(row.stage);
  const extra = video && row.features?.length ? row.features.map(jobName).join(" · ") : "";
  const reason = jobName(row.reason) || (lane === "video_generation" && live ? t("远端执行中，无法在本机取消","Running remotely, cannot cancel locally") : "");
  const progress = live && total > 0 ? `${done} / ${total} ${video ? t("帧","frames") : t("步","steps")}` : "";
  const missing = (row.missing || []).map(jobName).filter(Boolean).join(" / ");
  const detail = missing ? missing + t(" 未完成"," incomplete") : reason || stage || extra;
  const note = [detail,progress].filter(Boolean).join(" · ");
  const action = row.can_cancel ? "cancel" : row.can_retry ? "retry" : "";
  const label = action === "cancel" ? t("取消","Cancel") : lane==="video_generation" ? t("恢复查询","Resume poll") :
    state==="cancelled" ? t("继续","Resume") : t("重试","Retry");
  return `<div class="jc-step" data-state="${h(state)}">
    <div class="jc-type">${icon(({image_generation:"scene",image_edit:"edit",image_import:"upload",
      annotations:"box",perception:"layers",digits:"search",video_analysis:"frame",video_generation:"video"})[lane])}
      <span>${jobName(lane)}</span></div>
    <div class="jc-stage">${note ? `<span title="${h(note)}">${h(note)}</span>` : ""}
      ${live ? `<progress aria-label="${jobName(lane)}" ${total>0 ? `max="${total}" value="${done}"`:""}></progress>` : ""}
    </div>
    <span class="jc-status">${jobName(state)}</span>
    <div class="jc-action">${action ? `<button type="button" data-jc="${action}" data-value="${h(row.id)}" aria-label="${label} · ${jobName(lane)}">
      ${icon(action==="cancel"?"stop":state==="cancelled"?"play":"reload")}${label}</button>` : ""}</div>
  </div>`;
}

function jobGroupView(group, expanded) {
  const t = jobText, row = group.rows[0];
  const video = row.lane.startsWith("video_");
  const params = new URLSearchParams();
  if (row.task_id) params.set("task",row.task_id);
  if (row.case_id) params.set("case",row.case_id);
  const link = packUrl("/?"+params+"#workspace");
  const title = !row.title || row.title === row.case_id ? t("图像 ","Image ") + group.key.slice(-8) : row.title;
  const version = row.version ? `<span class="jc-version">V${String(row.version).padStart(2,"0")}</span>` : "";
  const checkText = {passed:t("数据通过","Data passed"),review:t("数据待复核","Review data"),failed:t("数据异常","Data issue")}[group.integrity] || t("检查数据","Check data");
  const cancellable = group.rows.filter(r=>r.can_cancel).length;
  const open = expanded.get(group.key) ?? ["active","attention"].includes(group.filter);
  const date = new Date(group.updated * 1000);
  const when = new Intl.DateTimeFormat(FrameI18n.locale, {month:"short",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false}).format(date);
  return `<article class="jc-item" data-key="${h(group.key)}">
    <div class="jc-item-heading">
      <button class="jc-disclose" type="button" data-jc="expand" data-value="${h(group.key)}" aria-expanded="${open}">
        ${icon("chevron")}${icon(video ? "video" : "image")}
        <strong title="${h(title)}">${h(title)}</strong>${version}
      </button>
      ${open ? "" : `<span class="jc-status" data-state="${h(group.state)}">${jobName(group.state)}</span>`}
      ${cancellable > 1 ? `<button type="button" class="jc-stop-all" data-jc="stop-group" data-value="${h(group.key)}">${t("取消本版本","Cancel version")}</button>` : ""}
      <time datetime="${date.toISOString()}">${h(when)}</time>
      ${row.case_id ? `<button type="button" data-jc="integrity" data-value="${h(row.case_id)}" data-check="${h(group.integrity || "")}" title="${t("重新检查此版本的数据","Check saved data again")}">${icon("check")}${checkText}</button>` : ""}
      ${row.case_id || (video && row.task_id) ? `<a href="${h(link)}" class="jc-open" title="${t("打开任务","Open task")}">${t("打开","Open")}${icon("arrow")}</a>` : ""}
    </div>
    ${open ? `<div class="jc-steps">${group.rows.map(jobStep).join("")}</div>`:""}
  </article>`;
}

function integrityReport(report) {
  const t = jobText;
  const names = {
    rgb:["原图","RGB"], objects:["目标框","Object boxes"], ocr:["OCR 文字","OCR text"], hud:["HUD 字段","HUD fields"],
    depth:["相对深度","Relative depth"], segmentation:["语义分割","Semantic masks"],
    instances:["实例分割","Instance masks"], edit_pairs:["前后图配对","Edit pairs"],
    passed:["通过","Passed"], review:["待复核","Review"], failed:["未通过","Failed"], skipped:["跳过","Skipped"],
    not_applicable:["不适用","Not applicable"], disabled:["未启用","Disabled"], pending:["等待处理","Pending"],
    missing:["缺少结果","Missing output"], incomplete:["结果不完整","Incomplete"], stale:["版本不匹配","Outdated"],
    invalid:["数据无效","Invalid data"], duplicate:["存在重复","Duplicates"], uncertain:["结果存疑","Uncertain"],
    empty:["内容为空","Empty"], flat:["像素值无变化","Constant values"], unverified:["未验证","Unverified"],
  };
  const label = key => Object.hasOwn(names,key) ? t(...names[key]) : h(key);
  return `<div class="jc-integrity-summary"><code title="${h(report.image_sha256)}">${h(report.case_id)}</code>
    <strong data-status="${h(report.status)}">${label(report.status)}</strong></div>
    ${report.checks.map(check=>`<div class="jc-check" data-status="${h(check.status)}">
      <span>${label(check.kind)}${Number.isInteger(check.count) ? `<small>${check.count}</small>` : ""}</span>
      <span>${check.code && check.code!=="ok" ? label(check.code) : ""}</span><b>${label(check.status)}</b>
    </div>`).join("")}
    <p>${t("本次仅检查已保存的数据。训练用途和识别准确性仍需单独核对。","Only saved data was checked. Verify label accuracy and training eligibility separately.")}</p>`;
}

async function inspectJobData(cid) {
  modal("数据完整性",`<section class="jc-integrity" role="status" data-i18n-skip></section>`);
  const panel = $(".jc-integrity",dialog);
  panel.textContent = jobText("正在检查…","Checking saved data…");
  try {
    const report = await api("/api/jobs/integrity/"+encodeURIComponent(cid),{cache:"no-store"});
    if (report.case_id!==cid || !Array.isArray(report.checks)) throw new Error();
    panel._paint = () => { panel.innerHTML = integrityReport(report); };
    panel._paint();
  } catch {
    panel.textContent = jobText("无法检查此版本，请稍后重试。","Could not check this version. Try again later.");
  }
}

// An image can finish while the originating dialog is closed. Update the
// sidebar without disturbing search, filters, scroll position or open checks.
async function syncFinishedImages(rows, current) {
  const renders = rows.filter(r=>r.lane.startsWith("image_") && r.case_id);
  if (!renders.length) return;
  const known = new Set(state.tasks.flatMap(task=>task.case_ids));
  if (renders.some(r=>r.task_id && !known.has(r.case_id))) {
    const {tasks} = await api("/api/tasks",{cache:"no-store"});
    if (!current()) return;
    state.tasks = tasks;
    $("#task-list").innerHTML = taskSidebarView(tasks,null);
    watchVideoTasks();
  }
  if (state.catalogReady) {
    const images = new Set(state.cases.map(c=>c.id));
    if (renders.some(r=>!images.has(r.case_id))) state.catalogReady = false;
  }
}

function jobHealthView(info) {
  if (!info) return "";
  const t=jobText, disk=info.disk_available_mb;
  const laneStates={idle:["空闲","Idle"],busy:["运行中","Working"],starting:["准备中","Starting"],standby:["待命","Standby"],inactive:["未启动","Inactive"],
    stalled:["进度超时","Stalled"],recovering:["恢复中","Recovering"],down:["离线","Offline"]};
  const notices=(info.issues||[]).map(jobName).filter(Boolean);
  const title=notices.join(" · ") || (info.status==="ok" ? t("队列正常","Queues healthy") : t("队列未启动","Queues inactive"));
  return `<div class="jc-health-line" data-state="${h(info.status)}"><b>${h(title)}</b>
    <span>${t("磁盘可用","Free disk")} ${disk==null?"—":trainingSize(disk*1048576)} · ${t("预留","Reserve")} ${trainingSize(info.disk_reserve_mb*1048576)}</span></div>
    ${notices.length ? `<div class="jc-health-detail">${Object.entries(info.lanes||{}).map(([name,lane])=>
      `<span>${jobName(name)} · ${t(...(laneStates[lane.state]||laneStates.inactive))}</span>`).join("")}</div>` : ""}`;
}

function mountJobCenter(body, actions) {
  const t = jobText, expanded = new Map();
  let data = null, filter="all", page=0, timer, epoch=0, pending=false, listSignature="";
  actions.innerHTML = `<div class="jc-sync" data-i18n-skip><span role="status"></span><button type="button" class="icon-btn" data-jc-refresh>${icon("reload")}</button></div>`;
  body.innerHTML = `<section class="jc" data-i18n-skip>
    <section class="jc-resource-card"><div class="jc-resources"></div><div class="jc-health" role="status"></div>
      <details><summary><span></span>${icon("chevron")}</summary><div class="jc-lanes"></div></details></section>
    <details class="jc-exports" hidden><summary><span></span>${icon("chevron")}</summary><div class="jc-export-list"></div></details>
    <div class="jc-tools"><div class="jc-filters"></div><label>${icon("search")}<input type="search" maxlength="128"></label></div>
    <div class="jc-error" role="alert" hidden></div><div class="jc-list"></div><div class="jc-pages"></div>
  </section>`;
  const host = $(".jc",body), find = s => $(s,host), live = () => host.isConnected && state.route==="jobs";
  const sync = $(".jc-sync span",actions), refresh = $("[data-jc-refresh]",actions);
  const search = find("input"), list = find(".jc-list"), error = find(".jc-error"), size=8;
  const update = (node,html) => {
    if (node._last !== html) { node.innerHTML = html; node._last = html; }
  };
  function paint() {
    if (!live()) return;
    const focus = host.contains(document.activeElement) && document.activeElement.dataset;
    const previous = focus?.jc ? [focus.jc, focus.value] : null;
    const text = t("搜索任务","Search tasks");
    search.placeholder=text;
    search.setAttribute("aria-label",text);
    refresh.title=t("刷新","Refresh");
    refresh.setAttribute("aria-label",refresh.title);
    if (!data) {
      sync.textContent = error.hidden ? t("读取中…","Loading…") : t("连接失败","Disconnected");
      return;
    }
    sync.textContent = !error.hidden ? t("刷新失败","Refresh failed") : pending ? t("正在更新…","Updating…") : t("自动刷新","Live");
    sync.classList.toggle("live",error.hidden);
    update(find(".jc-resources"),jobResources(data.resources));
    update(find(".jc-health"),jobHealthView(data.worker_health));
    const exports=data.exports||[], section=find(".jc-exports");
    const active=exports.filter(r=>["queued","running","cancelling"].includes(r.state)).length;
    if (section.hidden && active) section.open=true;
    section.hidden=!exports.length;
    find(".jc-exports summary span").textContent=t("最近训练集导出","Recent dataset exports")+" · "+exports.length+
      (active ? "　"+active+t(" 项进行中"," active") : "");
    update(find(".jc-export-list"),exports.map(job=>trainingJobCard(job,packId)).join(""));
    const paused=data.paused;
    find("summary span").textContent = [t("调度设置","Queue controls"),
      paused.length ? t("已暂停 ","Paused ") + paused.length : "",
      data.jobs.some(r=>r.reason===data.resources.pressure && r.state==="queued") && jobName(data.resources.pressure)].filter(Boolean).join(" · ");
    update(find(".jc-lanes"),`<p>${t("设置对本机工作区的所有数据包生效。暂停仅阻止领取新任务，已运行的步骤会继续完成。","Applies to every pack in this workspace. Pausing keeps running steps active.")}</p>
      <div>${["render","annotations","perception","digits"].map(lane=>{
        const p=paused.includes(lane);
        return `<button type="button" data-jc="${p?"resume":"pause"}" data-value="${lane}" class="btn secondary">
          ${icon(p?"play":"pause")}${p?t("恢复","Resume "):t("暂停","Pause ")}${jobName(lane)}</button>`;
      }).join("")}</div>`);
    const all=jobGroups(data.jobs,search.value);
    const matches = (g,key) => key==="all" || g.filter===key || (key==="attention" &&
      g.rows.some(row=>["failed","partial","needs_review","superseded"].includes(row.state))) ||
      (key==="cancelled" && g.rows.some(row=>row.state==="cancelled"));
    const visible=all.filter(g=>matches(g,filter));
    const pages=Math.ceil(visible.length/size);
    page=Math.max(0,Math.min(page,pages-1));
    update(find(".jc-filters"),Object.entries(jobFilters).map(([key,names])=>
      `<button type="button" data-jc="filter" data-value="${key}" aria-pressed="${filter===key}">${t(...names)}<small>${all.filter(g=>matches(g,key)).length}</small></button>`).join(""));
    const shown=visible.slice(page*size,(page+1)*size);
    const sig=JSON.stringify([shown,FrameI18n.locale,[...expanded],data.jobs.length>0]);
    if (listSignature!==sig) {
      listSignature=sig;
      list.innerHTML=shown.length ? shown.map(g=>jobGroupView(g, expanded)).join("") :
        `<div class="jc-empty">${icon(data.jobs.length?"search":"queue")}<strong>${data.jobs.length?t("没有匹配的任务","No matching tasks"):t("暂无图像或视频任务","No image or video jobs yet")}</strong>
        <span>${data.jobs.length?t("可以切换筛选条件或清空搜索框。","Try another filter or clear the search field."):t("上传、生成或编辑图片后，在这里查看处理进度。","Track uploads, image generation, edits and annotations here.")}</span></div>`;
    }
    update(find(".jc-pages"),pages>1 ? `<button type="button" data-jc="prev" aria-label="${t("上一页","Previous")}" ${page?"":"disabled"}>${icon("left")}</button>
      <span>${page+1} / ${pages}</span><button type="button" data-jc="next" aria-label="${t("下一页","Next")}" ${page+1<pages?"":"disabled"}>${icon("right")}</button>` : "");
    if(previous && !host.contains(document.activeElement))
      $$("[data-jc]",host).find(b=>b.dataset.jc===previous[0] && b.dataset.value===previous[1])?.focus({preventScroll:true});
  }
  async function read() {
    clearTimeout(timer);
    if (!live() || pending) return;
    const seq=++epoch;
    try {
      const latest=await api("/api/jobs",{cache:"no-store"});
      if (seq!==epoch || !live()) return;
      if (!Array.isArray(latest.jobs) || !latest.resources) throw Error();
      data=latest;
      error.hidden=true;
      paint();
      syncFinishedImages(data.jobs,()=>seq===epoch && live()).catch(()=>{ /* Retried on the next status refresh. */ });
    } catch {
      if (seq!==epoch || !live()) return;
      error.hidden=false;
      error.textContent=t("任务列表读取失败，请刷新重试。","Could not load jobs. Refresh to retry.");
      paint();
    } finally {
      if (seq===epoch && live()) timer=setTimeout(read,document.hidden?12000:2500);
    }
  }
  refresh.onclick=read;
  search.oninput=()=>{page=0;paint();};
  host.onclick=async e=>{
    const control=e.target.closest("[data-export-action]");
    if (control && !pending && live()) {
      pending=true;
      ++epoch;
      control.disabled=true;
      try {
        await post("/api/training/jobs/control",{id:control.dataset.exportId,action:control.dataset.exportAction});
      } catch(err) { if (live()) toast(err.message); }
      finally { control.disabled=false; pending=false; await read(); }
      return;
    }
    const button=e.target.closest("[data-jc]");
    if (!button || button.disabled || pending || !data) return;
    const {jc:action,value}=button.dataset;
    if(action==="integrity") return inspectJobData(value);
    if(action==="filter") {filter=value;page=0;paint();return;}
    if(action==="expand") {expanded.set(value,button.getAttribute("aria-expanded")!=="true");paint();return;}
    if(action==="next" || action==="prev") {page+=action==="next"?1:-1;paint();find(".jc-tools").scrollIntoView({block:"nearest"});return;}
    const group=action==="stop-group";
    const targets=group?data.jobs.filter(r=>r.case_id===value && r.can_cancel):data.jobs.filter(r=>r.id===value);
    if ((group || action==="cancel") && !window.confirm(group
        ? t("取消此版本的所有待处理步骤？已保存的结果会保留。","Cancel all pending steps on this version? Saved results will be kept.")
        : t("取消此步骤？已开始的推理可能需要先完成，已保存的结果会保留。","Cancel this step? In-flight inference may finish first. Saved results will be kept."))) return;
    if (action==="retry" && targets.some(r=>!r.lane.startsWith("video_"))
        && !window.confirm(t("将从可恢复的位置继续，可能产生模型调用费用。继续吗？","Resume from the last available checkpoint? Model calls may incur charges."))) return;
    const requests = group ? targets.map(r=>({action:"cancel",id:r.id})) :
      [action==="mode" ? {action,mode:value} : ["pause","resume"].includes(action)?{action,lane:value}:{action,id:value}];
    pending=true; epoch++; clearTimeout(timer);
    button.disabled=true;
    try {
      const result=await Promise.allSettled(requests.map(payload=>post("/api/jobs/control",payload)));
      const failed=result.find(r=>r.status==="rejected");
      if (failed) throw failed.reason;
      if (targets.some(r=>r.task_id && r.lane.startsWith("video"))) {
        const {task}=await api("/api/tasks/"+targets[0].task_id);
        const old=state.tasks.find(item=>item.id===task.id);
        if (old) old.video=task.video;
        watchVideoTasks();
      }
      toast(action==="retry" ? t("已提交重试","Retry submitted") : group || action==="cancel" ?
        t("已提交取消请求","Cancellation requested") : t("调度设置已更新","Scheduling updated"));
    } catch(err) {
      toast(err.status===409 ? t("任务状态已变化，已刷新列表。","Job status changed. List refreshed.") :
        t("操作未完成，请刷新后重试。","Action failed. Refresh and retry."));
    } finally {
      pending=false; button.disabled=false; await read();
    }
  };
  host._paint=paint;
  paint();
  read();
}

document.addEventListener("framelab:language",()=>{
  document.querySelector(".jc")?._paint?.();
  document.querySelector(".jc-integrity")?._paint?.();
});
;
"use strict";

// An old source server can serve updated assets while still running old Python.
// Only the desktop launcher's preferred listener may advertise the replacement.
window.RazerWorkbenchHost = (() => {
  const preferred = "http://127.0.0.1:8795";
  const isId = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
  async function identity() {
    if (!["127.0.0.1", "localhost"].includes(location.hostname) || location.protocol !== "http:" ||
        location.origin === preferred) return null;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 2500);
    try {
      const response = await fetch(preferred + "/api/workbench-identity", {
        method: "GET", mode: "cors", credentials: "omit", referrerPolicy: "no-referrer",
        cache: "no-store", redirect: "error", signal: controller.signal,
      });
      if (!response.ok) return null;
      const candidate = await response.json();
      return candidate?.app === "RAZERImageLab" && isId(candidate.workspace_id) &&
        isId(candidate.dataset_id) && Array.isArray(candidate.capabilities) &&
        candidate.capabilities.includes("api-settings") ? candidate : null;
    } catch {
      return null;
    } finally {
      clearTimeout(timeout);
    }
  }
  return Object.freeze({
    async resolve(current) {
      if (current?.app !== "RAZERImageLab" || !isId(current.workspace_id) || !isId(current.dataset_id)) return null;
      const next = await identity();
      return next && next.workspace_id === current.workspace_id && next.dataset_id === current.dataset_id ? preferred : null;
    },
    async settingsOrigin() {
      return await identity() ? preferred : null;
    },
  });
})();
;
"use strict";

FrameI18n.add({
  "本地模型":"Local models",
  "模型管理器":"Model manager",
  "可用推理后端":"Available runtimes",
  "推理后端不可用":"No runtime available",
  "当前后端":"Current runtime",
  "尚未加载":"Not loaded",
  "模型就绪":"Ready",
  "文件异常":"Invalid files",
  "状态未知":"Unknown status",
  "默认模型":"Default model",
  "已注册模型":"Registered models",
  "安装缺失模型":"Install missing",
  "安装默认模型":"Install default",
  "重新安装":"Reinstall",
  "请检查外部模型路径":"Check external model path",
  "校验全部":"Verify all",
  "校验文件":"Verify files",
  "文件与自定义模型":"Files and custom models",
  "本地适配器":"Local adapter",
  "添加兼容模型":"Add compatible model",
  "仅使用可信来源的模型。输入和输出格式必须与此适配器一致。":
    "Use trusted models with the same input and output format as this adapter.",
  "显示名称":"Display name",
  "本机 ONNX 文件路径":"Local ONNX file path",
  "本机 PP-OCR 文件夹路径":"Local PP-OCR folder path",
  "目录需包含以下文件":"Required files in this folder",
  "SHA-256（可选）":"SHA-256 (optional)",
  "64 位十六进制校验值":"64 hexadecimal characters",
  "验证并启用":"Validate and activate",
  "导入离线模型包":"Import offline models",
  "本机 ZIP 文件路径":"Local ZIP file path",
  "导入模型包":"Import package",
  "粘贴本机绝对路径":"Paste an absolute local path",
  "只接受本机绝对路径。":"Enter an absolute path on this computer.",
  "请填写显示名称。":"Enter a display name.",
  "校验值须为 64 位十六进制字符。":"Use 64 hexadecimal characters for SHA-256.",
  "启用模型":"Activate",
  "移除模型":"Remove model",
  "确认移除这个未启用的自定义模型？":"Remove this inactive custom model?",
  "正在读取本地模型…":"Loading local models…",
  "正在处理模型…":"Updating local models…",
  "模型操作已完成。":"Model update complete.",
  "模型操作失败，请重试。":"Model update failed. Try again.",
  "本地模型配置已变化，请刷新后重试。":"Local models changed. Refresh and try again.",
  "请在自动标注中选择 OCR 引擎。":"Choose the OCR engine under Automatic annotations.",
  "模型输入名称不匹配。":"The model input names do not match the adapter.",
  "模型应只有一个图像输入。":"The model must have a single image input.",
  "需要兼容的 float32 NCHW 图像输入和动态尺寸。":"The adapter requires float32 NCHW input with compatible dynamic dimensions.",
  "模型输出应为有限的非空 float32 数组。":"Outputs must be nonempty float32 arrays with finite values.",
  "模型须直接输出概率。":"The model must output probabilities directly.",
  "OCR 字典需要每行一个非空符号。":"The OCR dictionary needs one nonempty symbol per line.",
  "PP-OCR 检测器须输出单通道热力图。":"The PP-OCR detector must output a single-channel heatmap.",
  "OCR 字典和识别模型不匹配。":"The OCR dictionary does not match the recognizer.",
  "CTC 输出需为归一化概率。":"The CTC output must contain normalized probabilities.",
  "需要 YOLOX COCO 的未解码输出 [1, 8400, 85]。":"Expected raw YOLOX COCO output [1, 8400, 85].",
  "深度图尺寸或远近变化无效。":"Invalid depth output dimensions or range.",
  "需要 MaskFormer COCO 133 类和空类，类别与掩膜查询数量须一致。":
    "Expected MaskFormer COCO with 133 classes plus background and matching class and mask query counts.",
}, [
  [/^([\w-]+) CPU 推理检查失败，请检查模型文件和运行环境。$/, "$1 CPU test failed. Check the model files and runtime."],
]);

const modelErrors = new Map([
  ["Choose a different model name.","名称已被使用，请换一个。"],
  ["Only inactive custom profiles can be removed.","只能移除未启用的自定义模型。"],
  ["Remove an unused profile before adding another.","已达到数量上限，请先移除一个未启用的模型。"],
  ["Profile unavailable. Check the model files.","模型不可用，请检查文件。"],
  ["Settings changed. Refresh Model Manager.","设置已变化，请刷新模型管理器。"],
  ["Model Manager is busy.","模型管理器正忙，请稍后重试。"],
  ["Use an absolute local path.","只接受本机绝对路径。"],
  ["Mapped network drives are not supported.","不支持映射的网络驱动器。"],
  ["Network shares are not supported.","不支持网络共享路径。"],
  ["A single .onnx file is required.","请选择一个 .onnx 文件。"],
  ["Select a model ZIP.","请选择 ZIP 格式的模型包。"],
  ["Check the model file names and sizes.","请检查模型文件名和大小。"],
  ["Model SHA-256 mismatch.","模型文件的 SHA-256 校验失败。"],
  ["Package SHA-256 mismatch.","模型包的 SHA-256 校验失败。"],
  ["Invalid model package or metadata.","模型包或元数据无效。"],
  ["Invalid ImageLab model package.","ImageLab 模型包无效。"],
  ["Unsupported model package.","不支持此模型包。"],
  ["Unexpected or missing package files.","模型包中的文件缺失或不符合要求。"],
  ["An external model path is configured. Register a separate profile instead.","已配置外部模型路径，请单独注册自定义模型。"],
]);
FrameI18n.add(Object.fromEntries([...modelErrors].map(([en, zh]) => [zh, en])));

function runtimeName(value) {
  return value.replaceAll("ExecutionProvider", "").replace(/\bDml\b/g, "DirectML (GPU)").replace(/\bCUDA\b/g, "CUDA (GPU)");
}

const localModelRoles = {people:"人物检测", ocr:"OCR", depth:"相对深度", segmentation:"语义分割"};

function modelSize(bytes) {
  if (!(bytes > 0)) return "—";
  const mib = bytes >= 1048576;
  return (bytes / (mib ? 1048576 : 1024)).toLocaleString("en-US", {maximumFractionDigits:1}) +
    (mib ? " MiB" : " KiB");
}

function modelStatus(status) {
  const text = {ready:"模型就绪", missing:"尚未安装", invalid:"文件异常"}[status] || "状态未知";
  return `<span class="api-status" data-verified="${status === "ready"}"><i aria-hidden="true"></i><span>${h(text)}</span></span>`;
}

function modelImportFields(id) {
  const ocr = id === "ocr", zip = id === "zip";
  const pathLabel = zip ? "本机 ZIP 文件路径" : ocr ? "本机 PP-OCR 文件夹路径" : "本机 ONNX 文件路径";
  const field = (key, label, extra = "") => `<label><span>${label}</span>
    <input class="input" type="text" autocomplete="off" spellcheck="false" data-field="${key}" ${extra}></label>`;
  return `<div class="model-import" data-import="${id}">
    ${zip ? "" : `<h4>添加兼容模型</h4>
      <p class="api-help">仅使用可信来源的模型。输入和输出格式必须与此适配器一致。</p>
      ${ocr ? `<p class="api-help"><span>目录需包含以下文件</span>
        <code>onnx/det_medium.onnx · onnx/ppocr_rec_batch_en.onnx · en_dict.txt</code></p>` : ""}
      ${field("name", "显示名称", 'maxlength="64" required')}`}
    ${field("path", pathLabel, 'placeholder="粘贴本机绝对路径" maxlength="2048" required')}
    ${ocr ? "" : field("sha256", "SHA-256（可选）", 'placeholder="64 位十六进制校验值"')}
    <button type="button" class="btn secondary" data-model-action="${zip ? "import" : "register"}">
      ${zip ? "导入模型包" : "验证并启用"}</button>
    <p role="alert" class="api-role-note" hidden></p>
  </div>`;
}

function localModelCard(row, backend) {
  const role = localModelRoles[row.id];
  const custom = row.profiles.filter(p => p.id !== "builtin");
  const variants = [{...row, id:"builtin"}, ...custom];
  const active = variants.find(p => p.id === row.active);
  const action = (type, title, extra = "") =>
    `<button type="button" class="btn secondary" data-model-action="${type}" ${extra}>${title}</button>`;
  const file = (entry, profile = false) => `<div class="model-file">
    <div class="model-row"><strong data-i18n-skip>${h(entry.name)}</strong>
      <small>${modelSize(entry.bytes)}</small>${modelStatus(entry.status)}
      ${profile && entry.id !== row.active ? action("remove", "移除模型", `data-profile="${h(entry.id)}"`) : ""}
    </div>${entry.sha256 ? `<code>SHA-256  ${h(entry.sha256)}</code>` : ""}
  </div>`;
  const install = row.status === "ready" ? "" : row.downloadable ?
    action("install",row.status === "invalid" ? "重新安装" : "安装默认模型") : '<small>请检查外部模型路径</small>';
  return `<section class="model-card" data-role="${row.id}">
    <div class="model-row">
      <h4 id="model-${row.id}">${role}</h4>${modelStatus(active?.status)}
      ${active?.status === "ready" ? `<small class="model-runtime"><span>当前后端</span>
        <b>${backend ? h(runtimeName(backend)) : "尚未加载"}</b></small>` : ""}
    </div>
    <div class="model-row">
      <select aria-labelledby="model-${row.id}" data-variant ${custom.length ? "" : "disabled"}>
        ${variants.map(p => `<option data-i18n-skip value="${h(p.id)}"${p.id === row.active ? " selected" : ""}
          ${p.status !== "ready" ? " disabled" : ""}>${h(p.name)}${p.version ? " · " + h(p.version) : ""} · ${modelSize(p.bytes)}</option>`).join("")}
      </select>
      ${action("select", "启用模型", "hidden")}${install}
    </div>
    <details data-details="${row.id}"><summary>文件与自定义模型</summary>
      <div class="model-row"><small><span>本地适配器</span> · <span data-i18n-skip>${h(row.adapter)}</span></small>
        ${action("verify","校验文件")}</div>
      <h4>默认模型</h4>
      ${row.files.map(entry => file(entry)).join("")}
      ${custom.length ? "<h4>已注册模型</h4>" : ""}
      ${custom.map(entry => file(entry, true)).join("")}
      ${modelImportFields(row.id)}
    </details>
  </section>`;
}

function localModelDashboard(snapshot) {
  const providers = snapshot.providers.map(p => h(runtimeName(p))).join(" · ");
  return `<div class="model-row">
    <h3>模型管理器</h3>
    ${snapshot.models.some(row => row.downloadable && row.status !== "ready") ?
      '<button type="button" class="btn lime" data-model-action="install">安装缺失模型</button>' : ""}
    <button type="button" class="btn secondary" data-model-action="verify">校验全部</button>
    <button type="button" class="text-btn" data-model-action="refresh">刷新</button>
  </div>
  <p class="api-help">${providers ? `<span>可用推理后端</span> · <b data-i18n-skip>${providers}</b>` : "推理后端不可用"}</p>
  <p class="api-help">请在自动标注中选择 OCR 引擎。</p>
  <details data-details="zip"><summary>导入离线模型包</summary>${modelImportFields("zip")}</details>
  ${snapshot.models.filter(row => Object.hasOwn(localModelRoles, row.id))
    .map(row => localModelCard(row, snapshot.effective[row.id])).join("")}`;
}

function modelImportRequest(id, fields) {
  const path = fields.path.trim().replace(/^"(.*)"$/, "$1");
  if (!/^(?:[a-zA-Z]:[\\/]|\/(?!\/))/.test(path) || path.length > 2048 || /[\x00-\x1F]/.test(path))
    throw new Error("只接受本机绝对路径。");
  const request = id === "zip" ? {action:"import", path} : {action:"register", role:id, path, name:fields.name.trim()};
  if (id !== "zip" && (!request.name || request.name.length > 64)) throw new Error("请填写显示名称。");
  if (id !== "ocr" && fields.sha256?.trim()) {
    request.sha256 = fields.sha256.trim().toLowerCase();
    if (!/^[a-f0-9]{64}$/.test(request.sha256)) throw new Error("校验值须为 64 位十六进制字符。");
  }
  return request;
}

function bindLocalModels(panel, onChange, setDirty, dashboard = localModelDashboard, onStatus) {
  let snapshot, pending = false, poll, submitted;
  const here = () => panel.isConnected && dialog.open;
  const find = selector => $(selector, panel);
  panel.innerHTML = '<fieldset></fieldset><div class="api-feedback" role="status" aria-live="polite" hidden></div>';
  const content = find("fieldset"), message = find(".api-feedback");
  function feedback(text, type = "", job = null) {
    message.setAttribute("role", type === "error" ? "alert" : "status");
    message.dataset.type = type;
    message.hidden = !text;
    message.textContent = modelErrors.get(text) || text;
    if (job?.total > 0) {
      const bar = document.createElement("progress");
      bar.max = job.total;
      bar.value = job.done;
      message.append(bar, Math.floor(bar.position * 100) + "%");
    }
  }
  function inputs(group) {
    return Object.fromEntries($$("[data-field]", group).map(el => [el.dataset.field, el.value]));
  }
  function render(next, clear) {
    const drafts = {};
    for (const group of $$("[data-import]", panel)) {
      if (clear !== group.dataset.import) drafts[group.dataset.import] = inputs(group);
    }
    const open = new Set($$("details[open]", panel).map(el => el.dataset.details));
    content.innerHTML = dashboard(next);
    for (const details of $$("details", panel)) details.open = open.has(details.dataset.details);
    for (const group of $$("[data-import]", panel)) {
      const values = drafts[group.dataset.import];
      if (values) for (const field of $$("[data-field]", group)) field.value = values[field.dataset.field];
    }
    panel.oninput();
  }
  async function load(payload) {
    if (pending || !here()) return;
    clearTimeout(poll);
    pending = true;
    content.disabled = true;
    onStatus?.(snapshot, true);
    panel.setAttribute("aria-busy","true");
    if (payload) submitted = payload;
    if (!snapshot) feedback("正在读取本地模型…");
    else if (payload) feedback("正在处理模型…");
    try {
      const body = payload ? {...payload, revision:snapshot.revision} : undefined;
      const next = await requestApiSettings("/local-models", body);
      if (!here()) return;
      const job = next.job;
      if (job?.state === "running") {
        if (!snapshot) render(next);
        snapshot = next;
        feedback("正在处理模型…", "", job);
        poll = setTimeout(() => load(), 1000);
        return;
      }
      const changed = submitted || snapshot?.job?.state === "running" ||
        (snapshot && snapshot.revision !== next.revision);
      const failed = job?.state === "failed";
      const clear = failed ? null : submitted?.action === "import" ? "zip" :
        submitted?.action === "register" ? submitted.role : null;
      render(next, clear);
      snapshot = next;
      submitted = null;
      if (failed) feedback(job.error || "模型操作失败，请重试。", "error");
      else if (changed) feedback("模型操作已完成。", "success");
      else feedback("");
      if (changed) onChange();
    } catch (error) {
      if (!here()) return;
      submitted = null;
      feedback(error.status === 409 ? "本地模型配置已变化，请刷新后重试。" : error.message, "error");
      if (!snapshot) content.innerHTML = '<button class="btn secondary" type="button" data-model-action="refresh">刷新</button>';
    } finally {
      pending = false;
      if (here()) {
        content.disabled = snapshot?.job?.state === "running" && message.dataset.type !== "error";
        panel.setAttribute("aria-busy", String(content.disabled));
        onStatus?.(snapshot, content.disabled);
      }
    }
  }
  panel.oninput = () => setDirty($$("[data-field]", panel).some(el => !!el.value.trim()));
  panel.onchange = event => {
    const select = event.target.closest("[data-variant]");
    if (!select) return;
    const card = select.closest("[data-role]");
    const row = snapshot.models.find(row => row.id === card.dataset.role);
    $('[data-model-action="select"]', card).hidden = select.value === row.active;
  };
  panel.onclick = event => {
    const button = event.target.closest("[data-model-action]");
    if (!button || content.disabled || pending) return;
    const action = button.dataset.modelAction;
    if (action === "refresh") return load();
    const card = button.closest("[data-role]"), role = card?.dataset.role || "all";
    if (action === "remove") {
      if (window.confirm(FrameI18n.t("确认移除这个未启用的自定义模型？")))
        return load({action, role, profile:button.dataset.profile});
    } else if (action === "select") {
      return load({action, role, profile:$("[data-variant]", card).value});
    } else if (action === "register" || action === "import") {
      const group = button.closest("[data-import]"), alert = $('[role="alert"]', group);
      alert.hidden = true;
      try {
        return load(modelImportRequest(group.dataset.import, inputs(group)));
      } catch (error) {
        alert.hidden = false;
        alert.textContent = error.message;
      }
    } else if (action === "install" || action === "verify") return load({action, role});
  };
  return active => {
    panel.hidden = !active;
    if (active && (!snapshot || snapshot.job?.state !== "running")) return load();
  };
}
;
"use strict";

FrameI18n.add({
  "设置向导":"Setup guide",
  "设置 ImageLab":"Set up ImageLab",
  "环境检查":"System check",
  "API 连接":"API connection",
  "配置概览":"Summary",
  "检查 Windows 运行环境":"Check your Windows environment",
  "检查在本机完成，不会下载模型或发送图片。":"These checks run locally. No downloads or image uploads.",
  "正在检查运行环境…":"Checking your system…",
  "工作区与设置":"Workspace and settings",
  "可读写":"Writable",
  "请检查数据目录的写入权限":"Check write access to your data folder",
  "视频编解码":"Video encoding and decoding",
  "内置 FFmpeg":"Bundled FFmpeg",
  "外部 FFmpeg":"External FFmpeg",
  "请重新解压完整的 Windows 包":"Extract the entire Windows package again",
  "视频测试超时，请重试":"Video test timed out. Try again",
  "本地推理":"Local inference",
  "模型存储空间":"Model storage",
  "无法读取可用空间":"Could not check disk space",
  "可用空间":"Free",
  "还需下载":"To download",
  "请先释放磁盘空间":"Free up disk space before installing",
  "重新检查":"Check again",
  "安装自动标注模型":"Install models for automatic annotation",
  "只下载缺失或损坏的文件，并校验 SHA-256。已有模型和自定义选择会保留。":
    "Only missing or damaged files are downloaded and checked against SHA-256. Your model selections are preserved.",
  "下载并校验":"Download and verify",
  "全部模型已就绪":"All models are ready",
  "稍后安装":"Install later",
  "连接云端服务（可选）":"Connect a provider (optional)",
  "本地分析可以跳过。生成或编辑图片需要图像模型。测试成功后自动保存，服务商可能收取少量费用。":
    "Skip this for local analysis. Generating or editing images requires an image model. A successful test saves your connection. The provider may charge for the test.",
  "连接已验证并保存。":"Connection verified and saved.",
  "暂不连接":"Skip connection",
  "检查结果":"Check results",
  "已通过":"Passed",
  "待处理":"Needs attention",
  "尚未验证":"Not verified",
  "已验证视觉模型":"Vision verified",
  "已验证视觉模型，可选图像模型":"Vision verified, image models listed",
  "可随时在左下角的「API 与模型设置」中重新打开向导、配置模型或补做检查。":
    "Reopen this guide, manage models or repeat checks in API & model settings at the bottom left.",
  "进入工作台":"Open workbench",
  "稍后设置":"Set up later",
  "退出向导":"Exit setup",
  "测试并保存":"Test and save",
  "重新测试":"Test again",
  "继续设置":"Continue setup",
  "上一步":"Back",
  "下一步":"Next",
  "设置状态未保存，请重试。":"Setup status could not be saved. Try again.",
});

async function maybeOpenWindowsSetup() {
  try {
    const status = await api("/api/setup", {cache:"no-store"}, false);
    if (status.auto_show && !dialog.open && !busy) openWindowsSetup();
  } catch { /* Setup is optional. Users can reopen it from Settings. */ }
}

function setupRow(name, detail, good, info = "") {
  return `<div class="setup-row"><div><strong>${h(name)}</strong>${info ? `<small data-i18n-skip>${h(info)}</small>` : ""}</div>
    <span class="setup-value" data-ok="${!!good}">${detail}</span></div>`;
}

function setupCheckRow(check) {
  const name = {workspace:"工作区与设置",ffmpeg:"视频编解码",inference:"本地推理",disk:"模型存储空间"}[check.id];
  let detail;
  if (check.id === "disk") {
    detail = check.free_bytes == null ? "无法读取可用空间" :
      `<span>可用空间</span> ${modelSize(check.free_bytes)} · <span>还需下载</span> ${check.required_bytes ? modelSize(check.required_bytes) : "0 MiB"}`;
    if (check.detail === "insufficient") detail += "<br><span>请先释放磁盘空间</span>";
  } else if (!check.ok) {
    detail = check.id === "workspace" ? "请检查数据目录的写入权限" :
      check.detail === "timeout" ? "视频测试超时，请重试" : "请重新解压完整的 Windows 包";
  } else if (check.id === "ffmpeg") detail = check.bundled ? "内置 FFmpeg" : "外部 FFmpeg";
  else if (check.id === "inference") detail = h(check.providers.map(runtimeName).join(" · "));
  else detail = "可读写";
  return setupRow(name, detail, check.ok);
}

function setupModelInfo(snapshot) {
  const rows = (snapshot?.models || []).map(row => {
    const active = row.active === "builtin" ? row : row.profiles.find(item => item.id === row.active);
    return {id:row.id, name:active?.name || row.name, ready:active?.status === "ready",
      bytes:row.status !== "ready" && row.downloadable ? row.bytes : 0};
  });
  const ready = rows.filter(row => row.ready).length;
  return {rows, ready, complete:ready > 0 && ready === rows.length,
    bytes:rows.reduce((n, row) => n + row.bytes, 0)};
}

function setupModelDashboard(snapshot) {
  const info = setupModelInfo(snapshot);
  const rows = info.rows.map(row => setupRow(localModelRoles[row.id],
    row.ready ? "模型就绪" : row.bytes ? modelSize(row.bytes) : "请检查外部模型路径", row.ready, row.name));
  return `<div class="setup-list">${rows.join("")}</div><div class="setup-model-actions">
    ${info.complete ? '<strong>全部模型已就绪</strong>' : info.bytes ?
      `<button class="btn lime" type="button" data-model-action="install">${icon("download")}<span>下载并校验</span> · ${modelSize(info.bytes)}</button>` : ""}
    <button type="button" class="text-btn" data-model-action="refresh">刷新</button></div>
    <details data-details="zip"><summary>导入离线模型包</summary>${modelImportFields("zip")}</details>`;
}

async function setupCheckRequest(active) {
  // A just-closed wizard may still own the local codec test. Never retry a write.
  for (let attempt = 0; active(); attempt++) {
    try {
      return await api("/api/setup/check", {cache:"no-store"}, false);
    } catch (error) {
      if (error.status !== 409 || attempt >= 5) throw error;
      await new Promise(resolve => setTimeout(resolve, 250 * (attempt+1)));
    }
  }
}

function openWindowsSetup() {
  const stages = ["环境检查", "本地模型", "API 连接", "配置概览"];
  modal("设置 ImageLab", `<div id="windows-setup">
    <ol class="setup-steps">${stages.map((name, i) => `<li><b>${i+1}</b><span>${name}</span></li>`).join("")}</ol>
    <div id="setup-body"></div>
    <p class="form-error" role="alert" id="setup-error" hidden></p>
    <div class="setup-actions">
      <button type="button" class="text-btn" id="setup-skip">稍后设置</button>
      <button type="button" class="btn secondary" id="setup-prev">上一步</button>
      <button type="button" class="btn lime" id="setup-next">下一步</button>
    </div></div>`);
  const body = $("#setup-body"), next = $("#setup-next"), prev = $("#setup-prev");
  const skip = $("#setup-skip"), error = $("#setup-error");
  const here = () => dialog.open && body.isConnected;
  const setDirty = dirty => { draftChanged = dirty; };
  let step = 0, environment, models, connection, waiting = false;
  function update(pending = false) {
    waiting = pending;
    prev.hidden = step === 0;
    prev.disabled = next.disabled = waiting;
    skip.hidden = step === 3;
    skip.disabled = busy;
    skip.textContent = step === 0 ? "稍后设置" : "退出向导";
    const postpone = step === 1 && !models?.complete || step === 2 && !connection?.verified;
    next.classList.toggle("lime", !postpone);
    next.classList.toggle("secondary", postpone);
    next.textContent = step === 3 ? "进入工作台" : step === 0 && !environment?.ok ? "继续设置" :
      postpone ? (step === 1 ? "稍后安装" : "暂不连接") : "下一步";
  }
  function heading(title, intro = "") {
    return `<h3 tabindex="-1">${title}</h3>${intro ? `<p class="setup-intro">${intro}</p>` : ""}`;
  }
  async function check() {
    update(true);
    body.innerHTML = heading("检查 Windows 运行环境", "检查在本机完成，不会下载模型或发送图片。") +
      '<div id="setup-checks" role="status">正在检查运行环境…</div>';
    const panel = $("#setup-checks");
    environment = null;
    try {
      const result = await setupCheckRequest(() => here() && panel.isConnected);
      if (!result || !here() || !panel.isConnected) return;
      environment = result;
      panel.innerHTML = `<div class="setup-list">${result.checks.map(setupCheckRow).join("")}</div>`;
    } catch (e) {
      if (!here() || !panel.isConnected) return;
      panel.textContent = e.message;
    }
    const retry = document.createElement("button");
    retry.type = "button";
    retry.className = "text-btn";
    retry.textContent = "重新检查";
    retry.onclick = check;
    panel.append(retry);
    update();
  }
  function show(index) {
    step = index;
    setDirty(false);
    error.hidden = true;
    $$(".setup-steps li", dialog).forEach((node, i) => {
      if (step === i) node.setAttribute("aria-current", "step");
      else node.removeAttribute("aria-current");
    });
    update();
    if (step === 0) check();
    if (step === 1) {
      body.innerHTML = heading("安装自动标注模型", "只下载缺失或损坏的文件，并校验 SHA-256。已有模型和自定义选择会保留。") +
        '<section id="api-models"></section>';
      bindLocalModels($("#api-models"), () => {}, setDirty, setupModelDashboard, (snapshot, pending) => {
        models = snapshot ? setupModelInfo(snapshot) : null;
        update(pending);
      })(true);
    }
    if (step === 2) {
      body.innerHTML = heading("连接云端服务（可选）", "本地分析可以跳过。生成或编辑图片需要图像模型。测试成功后自动保存，服务商可能收取少量费用。") +
        '<div id="setup-connection"></div>';
      bindApiConnection($("#setup-connection"), setDirty, (snapshot, pending) => {
        connection = {verified:snapshot.models.vision.length > 0, image:snapshot.models.image.length > 0};
        update(pending);
      });
    }
    if (step === 3) {
      const apiStatus = !connection?.verified ? "尚未验证" : connection.image ? "已验证视觉模型，可选图像模型" : "已验证视觉模型";
      body.innerHTML = heading("检查结果") + `<div class="setup-list">
        ${setupRow(stages[0], environment?.ok ? "已通过" : "待处理", environment?.ok)}
        ${setupRow(stages[1], models ? models.ready + " / " + models.rows.length : "待处理", models?.complete)}
        ${setupRow(stages[2], apiStatus, connection?.verified)}
        </div><p class="setup-intro">可随时在左下角的「API 与模型设置」中重新打开向导、配置模型或补做检查。</p>`;
    }
    dialog.scrollTop = 0;
    $("h3", body).focus({preventScroll:true});
  }
  async function finish(action) {
    busy = true;
    update(true);
    try {
      await api("/api/setup", {method:"POST", cache:"no-store", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({action})}, false);
      if (here()) {
        setDirty(false);
        dialog.close();
      }
    } catch {
      if (here()) {
        error.textContent = "设置状态未保存，请重试。";
        error.hidden = false;
      }
    } finally {
      busy = false;
      if (here()) update();
    }
  }
  skip.onclick = () => { if (!busy && mayDiscardDraft()) finish("skip"); };
  prev.onclick = () => { if (!waiting && !busy && mayDiscardDraft()) show(step-1); };
  next.onclick = () => {
    if (waiting || busy || !mayDiscardDraft()) return;
    if (step === 3) finish("complete");
    else show(step+1);
  };
  show(0);
}
;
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
;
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
;
"use strict";

// Retain only the opaque request ID and a digest of the request while its outcome is unknown.
const FrameEditRequests = (() => {
  const pending = new Map();
  function load(key) {
    if (pending.has(key)) return pending.get(key);
    try { return sessionStorage.getItem(key); }
    catch { return null; }
  }
  function store(key, value) {
    pending.set(key, value);
    try {
      if (value) sessionStorage.setItem(key, value);
      else {
        sessionStorage.removeItem(key);
        pending.delete(key);
      }
    } catch { /* A local null also prevents a failed removal from reviving a completed request. */ }
  }
  async function send(scope, payload, submit) {
    const signature = JSON.stringify([scope, payload.case_id, payload.frame, payload.instruction.trim(),
      Boolean(payload.annotate_people), payload.source_image]);
    const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(signature));
    const key = "razerimagelab.edit." + Array.from(new Uint8Array(bytes), n => n.toString(16).padStart(2, "0")).join("");
    const token = load(key) || crypto.randomUUID();
    store(key, token);
    try {
      const result = await submit({...payload, request_id: token});
      if (!result?.case?.id || (payload.case_id && result.case.parent_case_id !== payload.case_id)) {
        throw new Error("服务返回了无效的数据，请刷新后重试。");
      }
      if (load(key) === token) store(key, null);
      return result;
    } catch (error) {
      if (error.code === "edit_attempt_closed" && load(key) === token) store(key, null);
      throw error;
    }
  }
  return {send};
})();
;
"use strict";

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const escapeHTML = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const icons = {
  queue: '<path d="M9 5h12M9 12h12M9 19h12M2 5l1.5 1.5L6 3.5M2 12l1.5 1.5L6 10.5"/><circle cx="4" cy="19" r="1"/>',
  pulse: '<path d="M2 12h5l3-8 4 16 3-8h5"/>',
  reload: '<path d="M20 11a8 8 0 1 0-2 6M20 4v7h-7"/>',
  stop: '<rect x="5" y="5" width="14" height="14" rx="3"/>',
  pause: '<path d="M8 5v14M16 5v14"/>',
  work: '<path d="M3 5h18v14H3z M9 5v14 M6 9h0 M6 12h0"/>',
  library:
    '<rect x="3" y="3" width="7.5" height="7.5" rx="1.6"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="1.6"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="1.6"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1.6"/>',
  flask:
    '<path d="M9 3h6 M10 3v6L4.6 18a2 2 0 0 0 1.8 3h11.2a2 2 0 0 0 1.8-3L14 9V3 M8 15h8"/>',
  compare:
    '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M12 3v18"/>',
  frame: '<path d="M8 3H4v4 M16 3h4v4 M20 17v4h-4 M4 17v4h4 M9 8h6v8H9z"/>',
  panel:
    '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M15 4v16 M6 9h6 M6 12h4"/>',
  file: '<path d="M5 3h9l5 5v13H5z M14 3v5h5 M8 12h8 M8 16h6"/>',
  video: '<rect x="3" y="5" width="13" height="14" rx="3"/><path d="m16 10 5-3v10l-5-3"/>',
  play: '<path d="m9 5 10 7-10 7z" fill="currentColor" stroke="none"/>',
  upload: '<path d="M12 15V3m-5 5 5-5 5 5 M4 15v5h16v-5"/>',
  image:
    '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8" cy="9" r="1"/><path d="m4 18 6-6 4 4 3-3 4 4"/>',
  scene: '<path d="m15 3 1.3 3.7L20 8l-3.7 1.3L15 13l-1.3-3.7L10 8l3.7-1.3L15 3z M20 13v6a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h4 M4 17l5-5 5 5"/>',
  diff: '<circle cx="9" cy="12" r="6"/><circle cx="15" cy="12" r="6"/>',
  box: '<rect x="4" y="4" width="16" height="16" rx="1.5" stroke-dasharray="4 3"/>',
  edit: '<path d="M4 20l4.6-1 11-11-3.6-3.6-11 11z M14.5 5.5l4 4"/>',
  erase: '<path d="m4 13 9-9a2 2 0 0 1 3 0l4 4a2 2 0 0 1 0 3l-8 8H8l-4-4a1.5 1.5 0 0 1 0-2z M8 9l8 7 M11 19h10"/>',
  expand: '<path d="M9 3H3v6 M15 3h6v6 M21 15v6h-6 M3 15v6h6"/>',
  shrink: '<path d="M3 9h6V3 M15 3v6h6 M21 15h-6v6 M9 21v-6H3"/>',
  grip: '<path d="m8.5 8-4 4 4 4 M15.5 8l4 4-4 4"/>',
  left: '<path d="m14.5 5-7 7 7 7"/>',
  right: '<path d="m9.5 5 7 7-7 7"/>',
  check: '<path d="m4 12 5 5L20 6"/>',
  close: '<path d="M6 6l12 12 M18 6 6 18"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
  chart: '<path d="M3 4v16h18 M7 16v-4 M12 16V7 M17 16v-6"/>',
  layers: '<path d="m3 8 9-5 9 5-9 5z m0 5 9 5 9-5 M3 17l9 5 9-5"/>',
  pencil: '<path d="M4 20h5L20 9l-5-5L4 15z M13 6l5 5"/>',
  download: '<path d="M12 3v12m-5-5 5 5 5-5 M4 17v4h16v-4"/>',
  arrow: '<path d="M5 12h14m-5-5 5 5-5 5"/>',
  chevron: '<path d="m6 9 6 6 6-6"/>',
  blind: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
};
const icon = (name) =>
  `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${icons[name] || ""}</svg>`;
const h = escapeHTML;
const routes = {
  workspace: ["工作台", "work", "图像工作台"],
  batches: ["批量生产", "layers", "批量生产"],
  jobs: ["任务中心", "queue", "任务中心"],
  library: ["素材库", "library", "素材库"],
  experiments: ["实验记录", "flask", "实验记录"],
};
const strategies = {
  "diff-envelope": "全图差异外接框",
  components: "连通区域定位",
  "hysteresis-components": "双阈值连通区域",
  "object-regions": "完整实例区域",
};
const initialQuery = new URLSearchParams(location.search);
let packId = initialQuery.get("pack") || "base";
const showcasePack = "public-scenes-01";
function packUrl(path, key = packId) {
  const url = new URL(path, location.origin);
  if (key !== "base" || ["/", "/blind"].includes(url.pathname)) url.searchParams.set("pack", key);
  else url.searchParams.delete("pack");
  return url.pathname + url.search + url.hash;
}
const splitName = (value) =>
  ({ all: "全部", dev: "开发集", test: "测试集", unassigned: "未分组" })[value] || value || "未分组";
const groupName = (value) =>
  ({
    game: "游戏场景",
    public: "公开配对",
    local: "本地样本",
    user: "本地样本",
    imported: "本地样本",
  })[value] || "本地样本";
const state = {
  cases: [],
  catalogReady: false,
  catalogError: "",
  tasks: [],
  taskId: null,
  runs: [],
  run: null,
  predRun: null,
  activeId: null,
  mode: "after",
  cut: 50,
  boxes: initialQuery.get("boxes") === "1",
  ocr: initialQuery.get("ocr") === "1",
  route: "workspace",
  group: "all",
  search: "",
  config: {},
  loadVersion: 0,
  loadingRun: null,
  historyLoaded: false,
  historyError: "",
};
const getCase = () => state.cases.find((c) => c.id === state.activeId);
function singleFrameLabel(c) {
  if (c?.source_kind === "dataset_import") return "导入成图";
  if (c?.source_kind === "generated_scene") return "已生成图像";
  return c?.source_kind === "screenshot" ? "原图" : "";
}
function comparisonSource(c) {
  if (!c?.after_url || c.source_kind === "screenshot" || c.source_kind === "dataset_import") return null;
  if (c.source_kind === "generated_scene") {
    if (!c.reference_url || c.reference_url === c.after_url ||
        (c.reference_sha256 && c.reference_sha256 === c.after_sha256)) return null;
    return {url: c.reference_url, reference: true, left: "参考图", right: "成图"};
  }
  return c.before_url ? {url: c.before_url, reference: false, left: "编辑前", right: "编辑后"} : null;
}
function editFrameLabel(c) {
  if (c.source_kind === "screenshot") return "当前截图";
  return singleFrameLabel(c) || "成图（继续编辑）";
}
const getPrediction = (c) =>
  state.predRun?.per_case?.find(
    (row) =>
      row.case_id === c.id &&
      row.hashes?.after &&
      row.hashes.after === c.after_sha256,
  );
const percent = (v) => (Number.isFinite(v) ? `${(v * 100).toFixed(1)}%` : "—");
const fmtDate = (d) =>
  d && !Number.isNaN(Date.parse(d))
    ? new Intl.DateTimeFormat(document.documentElement.lang || "zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      }).format(new Date(d))
    : "—";
const safeUrl = (s) => {
  try {
    const u = new URL(s, location.href);
    return ["http:", "https:"].includes(u.protocol) ? u.href : "";
  } catch {
    return "";
  }
};
const mediaUrl = (s) => {
  try {
    const u = new URL(s, location.origin);
    return typeof s === "string" && s && u.origin === location.origin
      ? u.pathname + u.search
      : "";
  } catch {
    return "";
  }
};
const btn = (label, action, style = "secondary", glyph = "") =>
  `<button type="button" class="btn ${style}" data-act="${action}">${glyph ? icon(glyph) : ""}${label}</button>`;
const ib = (label, action, glyph) =>
  `<button type="button" class="icon-btn" title="${label}" aria-label="${label}" data-act="${action}">${icon(glyph)}</button>`;
const objectList = (c) => (Array.isArray(c.objects) ? c.objects : []);
const peopleRequests = new Map();
function peopleDetection(c) {
  const detection = c?.people_detection;
  if (!detection || detection.image_sha256 !== c.after_sha256 ||
      detection.image_size?.[0] !== c.width || detection.image_size?.[1] !== c.height ||
      !Array.isArray(detection.objects)) return null;
  return detection;
}
const humanGold = (c) =>
  c.annotation_source === "human" ||
  c.annotation_source === "human_local" ||
  /human/i.test(c.annotation_provenance || "") ||
  c.objects?.some((o) => /human/.test(o.source || ""));
function annotationLabel(c) {
  if (c.removal?.review_object_ids?.length && !c.label_revision)
    return "移除区域标注待复核";
  if (c.has_object_reference && Array.isArray(c.reference_object_ids) &&
      c.reference_object_ids.length < objectList(c).length) return "含待复核对象";
  if (c.annotation_source === "verified_plan_and_pixel_difference")
    return "生成前布局 · 像素校验";
  if (c.layout_plan_id && c.layout_verification?.status === "pass" && !humanGold(c))
    return "生成前布局 · 像素校验";
  if (c.annotation_source === "verified_bar_pixels") return "成图像素校验";
  if (humanGold(c)) return "人工参考框";
  if (c.annotation_source === "asset_alpha") return "素材透明度参考框";
  if (
    objectList(c).length &&
    (c.has_object_reference === false || c.annotation_source === "vlm_estimate")
  )
    return "VLM 候选框";
  if (c.group === "game" && objectList(c).length) return "程序参考框";
  if (objectList(c).length) return "参考框";
  return c.has_object_reference === true ? "已核对 · 无编辑目标" : "未标注";
}
async function api(path, options, packScoped = true) {
  let response;
  try {
    response = await fetch(packScoped ? packUrl(path) : path, options);
  } catch {
    throw new Error("无法连接本地工作台，请检查服务后重试。");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(data?.error || data?.message || `请求失败（${response.status}）`);
    error.status = response.status;
    error.code = data?.code;
    throw error;
  }
  if (!data || typeof data !== "object" || Array.isArray(data)) throw new Error("服务返回了无效的数据，请刷新后重试。");
  return data;
}
const post = (path, payload) => {
  const submit = isImageJob(path) ? postImageJob : api;
  return submit(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
};
function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => el.classList.remove("show"), 2700);
}
function activeRoute() {
  const value = location.hash.slice(1).split("/")[0];
  return routes[value] ? value : "workspace";
}
function navigate(route) {
  if (location.hash !== `#${route}`) {
    location.hash = route;
  } else {
    state.route = route;
    render();
  }
}
function selectCase(id, fromExperiment = false) {
  if (!state.cases.some(c => c.id === id)) return;
  const task = taskForCase(id);
  if (task && !task.case_ids.includes(id)) {
    rememberTask({...task, case_ids: [...task.case_ids, id], latest_case_id: id});
  }
  showWorkspaceSelection(task?.id || null, id, fromExperiment);
}
async function refresh({navigationOnly = false} = {}) {
  const v = ++state.loadVersion;
  const [config, tasks, catalog] = await Promise.all([
    api("/api/config"), api("/api/tasks"), navigationOnly ? null : api("/api/cases"),
  ]);
  if (v !== state.loadVersion) return;
  if (catalog) {
    state.cases = catalog.cases;
    state.catalogReady = true;
    state.catalogError = "";
  }
  state.tasks = tasks.tasks;
  state.historyLoaded = false;
  state.historyError = "";
  applyWorkbenchConfig(config);
  const picker = $("#pack-select");
  picker.replaceChildren(...(config.packs || [{id: "base", title: "基础配对集"}])
    .map(({ id, title }) => new Option(id === showcasePack ? "公开游戏场景" : title, id, false, id === packId)));
  picker.onchange = () => location.assign(packUrl("/" + location.hash, picker.value));
  loadWorkspaceSelection();
  render();
}
function applyWorkbenchConfig(config) {
  state.config = { ...config, pack: packId };
  const memoryNav = $("#game-memory-nav");
  if (memoryNav) memoryNav.hidden = !config.game_memory_available;
  $("#engine-state").dataset.ready = String(config.gemini_available);
  $("#engine-state span").textContent = config.gemini_available ? "API 已配置" : "API 尚未配置";
}
function render() {
  state.route = activeRoute();
  const currentTask = getTask();
  watchVideoTasks();
  const taskLanding = state.route === "workspace" && !state.activeId;
  document.body.classList.toggle("task-start", taskLanding);
  $("#task-list").innerHTML = taskSidebarView(state.tasks, state.route === "workspace" ? state.taskId : null);
  const nav = $("#main-nav");
  nav.innerHTML = Object.entries(routes).filter(([id]) => id !== "experiments")
    .map(
      ([id, [label, glyph]]) =>
        `<a href="#${id}" class="nav-link ${state.route === id ? "active" : ""}" ${state.route === id ? 'aria-current="page"' : ""}>${icon(glyph)}<span>${label}</span></a>`,
    )
    .join("");
  const research = $("#research-nav");
  if (research) research.innerHTML = `<details class="research-nav"><summary>${icon("flask")}<span>研究工具</span>${icon("chevron")}</summary><div class="research-links"><a href="#experiments" ${state.route === "experiments" ? 'aria-current="page"' : ""}>${icon("chart")}实验记录</a><a href="${h(packUrl("/blind"))}">${icon("blind")}盲评</a></div></details>`;
  const heading = state.route === "workspace" ? currentTask?.title || getCase()?.title || (taskLanding ? "新建任务" : "图像工作台") : routes[state.route][2];
  const named = state.route === "workspace" && (currentTask || getCase());
  $("#page-heading").toggleAttribute("data-i18n-skip", Boolean(named));
  $("#page-heading").textContent = heading;
  document.title = `${named ? heading : FrameI18n.t(heading)} · RAZERImageLab`;
  const sub = {
    batches: "",
    jobs: "",
    workspace: "",
    library: `当前数据包中有 ${state.cases.length} 个素材`,
    experiments: "在固定图像对上比较定位策略。",
  };
  $("#page-meta").textContent = sub[state.route];
  $("#page-meta").hidden = !sub[state.route];
  const createActions = btn("打开截图", "import-screenshot", "secondary", "upload") +
    btn("生成场景", "generate-scene", "lime", "scene");
  const actions = {
    batches: "",
    jobs: "",
    workspace: !taskLanding && new URLSearchParams(location.search).has("batch") ?
      `<a class="btn secondary" data-back-to-batch href="#batches">${icon("layers")}返回批次</a>` : "",
    library: (state.config.dataset_exchange_available && /^data-[a-f0-9]{32}$/.test(packId)
      ? `<a class="btn secondary" href="${h(packUrl("/api/datasets/original.zip"))}" download>下载原始数据包</a>` : "") +
      (state.config.dataset_exchange_available ? btn("导入数据包", "import-dataset", "secondary", "upload") : "") +
      (state.config.training_export_available ? btn("训练集导出", "training-export", "secondary", "download") : "") +
      btn("导入图像对", "import", "secondary", "compare") + createActions,
    experiments: btn("冻结对照", "challenge", "secondary", "chart") + btn("运行实验", "run", "lime", "play"),
  };
  $("#page-actions").innerHTML = actions[state.route];
  const body = $("#page-body");
  if (state.route === "batches") {
    body.setAttribute("aria-busy", "false");
    BatchStudio.mount(body, $("#page-actions"));
    return;
  }
  if (state.route === "jobs") {
    body.setAttribute("aria-busy", "false");
    mountJobCenter(body, $("#page-actions"));
    return;
  }
  if (!taskLanding && !state.catalogReady) {
    body.setAttribute("aria-busy", String(!state.catalogError));
    body.innerHTML = state.catalogError
      ? `<div class="empty" role="alert">${h(state.catalogError)} ${btn("重试", "retry-catalog")}</div>`
      : '<div class="loading-panel" role="status">正在读取本地数据…</div>';
    if (!state.catalogError) ensureCatalog();
    return;
  }
  body.setAttribute("aria-busy", "false");
  if (state.route === "workspace" && state.activeId && !getCase()) {
    body.innerHTML = `<div class="empty" role="alert">当前数据包中找不到指定样本。 ${btn("重试", "retry-catalog")}</div>`;
    return;
  }
  if (state.route === "workspace") {
    if (taskLanding && currentTask?.video) {
      renderVideoTask(body, currentTask);
      return;
    }
    body.innerHTML = taskLanding ? taskStartView(currentTask) : workspace();
    bindInspectorTabs();
    bindViewer();
    bindTaskComposer();
    bindFidelityPanel();
    bindHudPlan(getCase());
    if (state.config.frame_annotations_available) bindFrameAnnotations(getCase());
    if (state.config.perception_available) bindPerception(getCase());
    if (state.config.hud_digit_audit_available) bindDigitAudit(getCase());
    if (state.config.pubg_validation_available !== undefined) bindPubgPanel();
  }
  if (state.route === "library") {
    body.innerHTML = library();
    updateLibrary();
  }
  if (state.route === "experiments") {
    if (!state.historyLoaded) {
      body.innerHTML = state.historyError
        ? `<div class="empty" role="alert">${h(state.historyError)}${btn("重试", "retry-history")}</div>`
        : '<div class="loading-panel" role="status">正在加载实验详情…</div>';
      if (!state.historyError) loadHistory();
      return;
    }
    body.innerHTML = experimentPage();
    if (state.runs.length && !state.run && !state.loadingRun)
      openRun(state.runs[0].id, false);
  }
}
let pendingHistory = null;
async function loadHistory() {
  if (pendingHistory) return;
  const version = state.loadVersion;
  pendingHistory = api("/api/experiments");
  try {
    const history = await pendingHistory;
    if (version !== state.loadVersion) return;
    state.runs = history.runs || [];
    state.historyLoaded = true;
    state.historyError = "";
    if (!state.runs.some(r => r.id === state.run?.id)) state.run = null;
  } catch (error) {
    if (version === state.loadVersion) state.historyError = error.message;
  } finally {
    pendingHistory = null;
    if (activeRoute() === "experiments") render();
  }
}
function sourceText(c) {
  return c.id.startsWith("local-") && !c.removal ? " data-i18n-skip" : "";
}
function thumb(c, selected = false) {
  return `<button type="button" class="case-card ${selected ? "selected" : ""}" data-case="${h(c.id)}" ${selected ? 'aria-current="true"' : ""}>
    <div class="thumb"><img loading="lazy" alt="" src="${h(mediaUrl(c.after_url))}"></div>
    <div class="case-copy"><strong${sourceText(c)} title="${h(c.title)}">${h(c.title)}</strong><small>${h(c.width)} × ${h(c.height)}</small>${humanReviewCardStatus(c)}</div></button>`;
}
function workspace() {
  const c = getCase();
  const task = getTask();
  const source = comparisonSource(c);
  const modes = {after: [singleFrameLabel(c) || "成图", "image"]};
  if (source) modes.compare = ["滑动对比", "compare"];
  if (source && !source.reference) modes.difference = ["差异", "diff"];
  const title = task?.root_case_id === c.id ? "<span>图像预览</span>" : `<span${sourceText(c)}>${h(c.title)}</span>`;
  return `<div class="workspace-grid"><section class="panel inspector"><div class="panel-head"><h2 class="panel-title">${icon("image")}${title}</h2><span class="image-size mono">${h(c.width)} × ${h(c.height)}</span></div>
    <div class="viewer" id="viewer"><div class="viewport" id="viewport"></div>
    <div class="viewer-bar"><div class="segmented" role="group" aria-label="查看模式">${Object.entries(modes)
      .map(
        ([mode, [label, glyph]]) =>
          `<button type="button" data-mode="${mode}" class="mode" aria-controls="viewport">${icon(glyph)}${label}</button>`,
      )
      .join("")}</div>
    <div class="viewer-tools"><span class="fine" data-frame-annotation-status role="status"></span>
    <button type="button" class="text-btn" data-target-retry-link hidden>查看重试选项</button>
    <button type="button" class="chip-control" data-act="boxes" title="显示参考框、人物检测框或当前实验预测">${icon("box")}目标框</button>${state.config.frame_annotations_available && !state.predRun ? '<button type="button" class="chip-control" data-act="ocr-boxes"><span>OCR 框</span></button>' : ""}<span class="vert-rule"></span><a class="icon-btn" data-download-image href="${h(mediaUrl(c.after_url))}" download="${h(c.id)}${h(c.after_extension || "")}" aria-label="下载当前图像" title="下载当前图像">${icon("download")}</a>${ib("全屏查看", "fullscreen", "expand")}</div></div></div>${task ? taskComposerView(task, c) : ""}</section>
    ${details(c, task && state.cases.find(item => item.id === task.root_case_id))}
    ${getTask() ? taskVersionsView(getTask(), state.cases, c.id) : ""}</div>`;
}
function ownerInfo(o) {
  return o.owner_id ? ` <small class="fine">归属 ${h(o.owner_id)}</small>` : "";
}
function peoplePanel(c) {
  const detection = peopleDetection(c);
  const request = peopleRequests.get(c.id);
  const configured = state.config.gemini_available;
  const action = request?.pending ? "正在检测…" : detection ? "查看检测结果" : "检测人物";
  const button = `<button type="button" class="text-btn" data-act="detect-people" ${request?.pending || (!detection && !configured) ? "disabled" : ""}>${icon("frame")}${action}</button>`;
  const refresh = detection && configured && detection.model !== state.config.people_detection_model
    ? `<button type="button" class="text-btn" data-act="refresh-people" ${request?.pending ? "disabled" : ""}>重新检测人物</button>` : "";
  const setup = !detection && !configured ? '<p class="fine">连接视觉模型即可检测人物。</p>' : "";
  const error = request?.error ? `<p class="people-error" role="alert">${h(request.error)}</p>` : "";
  let results = "";
  if (detection) {
    const rows = detection.objects.map((o) => `<li><span><b>${h(o.id)}</b> · ${h(o.category)}</span>${Number.isFinite(o.score) ? `<span>置信度 ${percent(o.score)}</span>` : ""}
      <code>[${h(o.bbox_xyxy.join(", "))}) px</code></li>`).join("");
    const path = "/api/annotations/people/" + encodeURIComponent(c.id);
    results = `<p class="fine">${h(detection.model)} · 待人工复核 · ${detection.objects.length} 人</p>
      ${rows ? `<p class="fine">成图像素坐标 [左, 上, 右, 下)</p><ul class="people-list">${rows}</ul>` : '<p class="fine">模型未检出人物。</p>'}
      <div class="people-actions">${rows ? '<button type="button" class="text-btn" data-act="review-people">加入标注草稿并复核</button>' : ""}
        <a class="text-btn" href="${h(packUrl(path))}" download="people.json">${icon("download")}导出 JSON</a>
        <a class="text-btn" href="${h(packUrl(path + "/preview.png"))}" download="people-preview.png">下载标框图</a></div>`;
  }
  return `<section class="people-panel"><div class="object-head">${button}${refresh}</div>${setup}${results}${error}</section>`;
}
async function detectPeople(requestNewDetection = false) {
  const c = getCase();
  if (!c || peopleRequests.get(c.id)?.pending) return;
  if (peopleDetection(c) && !requestNewDetection) {
    state.mode = "after";
    state.boxes = true;
    state.predRun = null;
    render();
    return;
  }
  if (!state.config.gemini_available) return;
  peopleRequests.set(c.id, { pending: true });
  render();
  try {
    const result = await post("/api/annotations/people", {
      case_id: c.id,
      after_sha256: c.after_sha256,
      annotation_revision: c.label_revision || null,
    });
    const detection = peopleDetection(result.case);
    if (!detection || detection.image_sha256 !== c.after_sha256)
      throw new Error("检测结果与当前成图不匹配，请重新载入样本。");
    const current = state.cases.find((item) => item.id === c.id);
    if (current?.after_sha256 === c.after_sha256) {
      current.people_detection = detection;
      if (state.activeId === c.id && state.route === "workspace") {
        state.mode = "after";
        state.boxes = true;
        state.predRun = null;
      }
    }
    peopleRequests.set(c.id, { completed: true });
  } catch (error) {
    peopleRequests.set(c.id, { error: error.message });
    if (error.status === 409) await refresh().catch(() => {});
  } finally {
    if (state.activeId === c.id && state.route === "workspace") render();
  }
}
function objectAnnotationPanel(c) {
  const objects = objectList(c);
  let hasCandidates = false;
  const rows = objects.map(obj => {
    const reference = FrameExport.isReferenceBox(c, obj);
    if (!reference) hasCandidates = true;
    const box = Array.isArray(obj.bbox_xyxy) && obj.bbox_xyxy.length === 4 ? `[${obj.bbox_xyxy.join(", ")}]` : "—";
    return `<li data-object-id="${h(obj.id)}" data-reference="${reference ? "reference" : "candidate"}">
      <div class="object-identity"><strong data-object-category data-i18n-skip>${h(obj.category)}</strong>
        <span class="object-status">${reference ? "参考框" : "待复核候选框"}</span></div>
      <div class="object-position"><span class="object-id" data-i18n-skip>${h(obj.id)}</span>
        <code data-object-bbox>${h(box)}</code></div>${ownerInfo(obj)}</li>`;
  }).join("");
  const pred = getPrediction(c);
  return `<div class="annotation-actions inspector-export">${btn(hasCandidates ? "复核标注" : "标注", "annotate", "secondary", "pencil")}${btn("导出标注", "export-annotations", "secondary", "download")}</div>
    <details class="inspector-fold annotation-block"><summary><span>对象标注 <span class="count">${objects.length}</span></span>${icon("chevron")}</summary>
    ${rows ? `<p class="fine">成图像素坐标 [左, 上, 右, 下)</p><ul class="object-coordinates" data-object-coordinates${objects.length > 5 ? ' tabindex="0" aria-label="对象框坐标"' : ""}>${rows}</ul>` :
      c.source_kind === "model_edit" && !(c.has_object_reference ?? c.ground_truth) ? '<p class="fine">本次审查未提供目标框，可在成图中标注。</p>' : '<p class="fine">当前图像没有已保存的对象框。</p>'}
    ${hasCandidates && c.after_sha256 ? `<button type="button" class="text-btn" data-act="export-candidates" data-candidate-case="${h(c.id)}">${icon("download")}下载候选 JSON</button>` : ""}
    ${pred ? `<div class="fine" style="margin-top:8px;color:var(--cyan)">实验 ${h(state.predRun.id.slice(0, 8))} · 蓝色预测 ${pred.predictions.length} 个框。
      ${Array.isArray(pred.reference_boxes_xyxy) ? "绿色为当次参考框。" : "这次运行未保存参考框。"}</div>` : ""}</details>`;
}
const inspectorTabs = {edit: ["编辑", "edit"], labels: ["数据标注", "layers"], review: ["质量复核", "check"]};
let activeInspectorTab = initialQuery.get("panel")==="review" ? "review" : "edit";

function bindInspectorTabs() {
  const list = $("[data-inspector-tabs]");
  if (!list) return;
  const tabs = $$('[role="tab"]', list);
  function select(tab) {
    activeInspectorTab = tab.dataset.inspectorTab;
    for (const item of tabs) {
      const selected = item === tab;
      item.setAttribute("aria-selected", String(selected));
      item.tabIndex = selected ? 0 : -1;
      document.getElementById(item.getAttribute("aria-controls")).hidden = !selected;
    }
  }
  for (const [index, tab] of tabs.entries()) {
    tab.onclick = () => select(tab);
    tab.onkeydown = event => {
      const next = {ArrowLeft: (index + tabs.length - 1) % tabs.length, ArrowRight: (index + 1) % tabs.length,
        Home: 0, End: tabs.length - 1}[event.key];
      if (next === undefined) return;
      event.preventDefault();
      select(tabs[next]);
      tabs[next].focus();
    };
  }
}

function details(c, rootCase) {
  const prompt = c.generation?.prompt || c.generation_origin?.prompt || rootCase?.generation?.prompt;
  const reference = annotationLabel(c);
  const reviewStatus =
    c.review_status &&
    ({
      pass: "通过",
      fail: "未通过",
      needs_review: "待复核",
      not_requested: "未启用",
      error: "服务异常",
    }[c.review_status] ||
      c.review_status);
  const reasons = Array.isArray(c.review_reasons)
    ? c.review_reasons
    : typeof c.review_reasons === "string"
      ? [c.review_reasons]
      : [];
  const reviewSummary = reviewStatus
    ? `<div class="divider"></div><div><div class="minor-title">模型审查 <span class="pill">${h(reviewStatus)}</span></div>${reasons.length ? `<p class="fine"${sourceText(c)} title="${h(reasons.join("；"))}">${h(reasons.slice(0, 2).join("；").slice(0, 180))}</p>` : ""}</div>`
    : "";
  const sourceTxt =
    typeof c.attribution === "string" ? c.attribution : c.source;
  const sourceLink = c.source_url && safeUrl(c.source_url);
  const layers = c.asset_url && c.alpha_url ? `<div class="divider"></div><div class="row"><a class="text-btn" download="asset.png" href="${h(mediaUrl(c.asset_url))}">前景素材 PNG</a><a class="text-btn" download="alpha.png" href="${h(mediaUrl(c.alpha_url))}">透明度蒙版 PNG</a></div>` : "";
  const reports = objectRepairSummary(c) + layoutCaseReport(c) + intentVerification(c) + removalReport(c) +
    (c.semantic_review || c.semantic_recheck ? semanticTrace(c) : reviewSummary);
  const tool = (act, glyph, title, note) => `<button type="button" class="studio-action" data-act="${act}"><span class="tool-icon">${icon(glyph)}</span><span class="tool-copy"><strong>${title}</strong><small>${note}</small></span>${icon("right")}</button>`;
  const generated = c.source_kind === "generated_scene";
  const edit = tool("edit", "edit", "编辑图像", "调整 HUD、插入素材或使用模型");
  const remove = hasRemovalEditor(state.config) ? tool("remove", "erase",
    generated ? "从生成图中移除对象" : "移除对象", "点选人物、画框或使用蒙版") : "";
  const restore = c.restore_target_id ? `<button type="button" class="studio-action" data-act="restore-insertion" ${pendingRestores.has(c.id) ? "disabled" : ""}><span class="tool-icon">${icon("layers")}</span><span class="tool-copy">
    <strong>撤去刚添加的对象</strong><small><span>从添加前的图层还原</span> · <span data-i18n-skip>${h(c.restore_target_id)}</span></small></span>${icon("right")}</button>` : "";
  const tabs = Object.entries(inspectorTabs).map(([key, [label, glyph]]) => {
    const selected = key === activeInspectorTab;
    return `<button type="button" role="tab" data-inspector-tab="${key}" id="inspector-tab-${key}" aria-controls="inspector-pane-${key}" aria-selected="${selected}" tabindex="${selected ? 0 : -1}">${icon(glyph)}<span>${label}</span>${key === "review" ? '<i data-audit-indicator hidden role="img" aria-label="有数字需复核" title="有数字需复核"></i>' : ""}</button>`;
  }).join("");
  const pane = key => `<section class="inspector-pane" role="tabpanel" id="inspector-pane-${key}" aria-labelledby="inspector-tab-${key}" tabindex="0"${key === activeInspectorTab ? "" : " hidden"}>`;
  return `<aside class="panel notes"><div class="panel-head"><h2 class="panel-title" id="inspector-title">${icon("panel")}编辑工具</h2></div>
    <div class="inspector-tabs" role="tablist" aria-labelledby="inspector-title" data-inspector-tabs>${tabs}</div>
    ${pane("edit")}<div class="studio-actions">${edit + restore + remove}
      ${state.config.hud_glyphs_available && c.after_sha256 ? tool("hud-glyphs", "frame", "HUD 字符校对", "放大核对数字和字母，局部修正") : ""}
      ${canRefineRemoval(c) ? tool("refine-removal", "layers", "调整选区并复用生成图", "修改上次蒙版，无需重新生成") : ""}
      ${tool("layout", "layers", "人物布局", "绘制人物框，放置透明素材")}</div>
      ${prompt ? `<details class="inspector-fold prompt-fold"><summary><span>生成提示词</span>${icon("chevron")}</summary><p class="instruction scene-prompt" data-i18n-skip>${h(prompt)}</p></details>` : ""}
      ${removalSourceLinks(c)}
      ${generationDetails(c)}
      <details class="inspector-fold"><summary>图像详情${icon("chevron")}</summary>
        ${btn("以此图为参考新建任务", "generate-with-reference", "text-btn", "scene")}
        ${c.instruction && c.source_kind !== "generated_scene" ? `<section class="brief"><h3 class="side-label">编辑指令</h3><p class="instruction"${sourceText(c)}>${h(c.instruction)}</p></section>` : ""}
        <dl class="meta-list"><dt>数据来源</dt><dd${sourceText(c)}>${h(c.source || groupName(c.group))}</dd><dt>数据切分</dt><dd>${h(splitName(c.split))}</dd><dt>标注来源</dt><dd>${h(reference)}</dd></dl>
        ${!singleFrameLabel(c) ? `<a class="text-btn" data-download-source href="${h(mediaUrl(c.before_url))}" download="${h(c.id)}-before${h(c.before_extension || "")}">${icon("download")}下载输入画面</a>` : ""}</details>
      <details class="inspector-fold source-note"><summary>来源与授权${icon("chevron")}</summary><p${sourceText(c)}>${h(sourceTxt || "本地提供")} ${h(c.license || "")}</p>
        <dl class="meta-list"><dt>场景分组</dt><dd${sourceText(c)}>${h(c.scene_group || "—")}</dd></dl>
        ${sourceLink ? `<a href="${h(sourceLink)}" target="_blank" rel="noopener noreferrer">查看来源</a>` : ""}${layers}</details>
    </section>
    ${pane("labels")}
      ${state.config.perception_available ? perceptionPanel(c) : ""}
      ${frameAnnotationPanel(c)}
      ${objectAnnotationPanel(c)}
      ${hudPanel(c)}
      ${(c.generation?.hud_plan || c.hud_plan) ? hudPlanPanel(c) : ""}
      <details class="inspector-fold"${peopleRequests.has(c.id) ? " open" : ""}><summary>人物检测${icon("chevron")}</summary>${peoplePanel(c)}</details>
    </section>
    ${pane("review")}
      <div class="studio-actions">${humanReviewButton(c)}
      ${state.config.case_recheck_available && c.after_sha256 && c.before_sha256 ? tool("recheck-case", "frame", "模型复查", "重新核验成图") : ""}
      ${state.config.object_diagnostics_available && c.source_kind === "layout_edit" && c.layout_verification?.objects?.length
        ? tool("inspect-object", "frame", "人物诊断", "核对成图、冻结框和标签") : ""}</div>
      ${state.config.hud_digit_audit_available && c.after_sha256 ? '<section class="people-panel" data-digit-audit aria-live="polite"></section>' : ""}
      ${cs2AuditPanel(c)}
      ${fidelityPanel(c)}
      ${state.config.pubg_validation_available !== undefined ? pubgPanel(c) : ""}
      ${reports ? `<details class="inspector-fold"><summary>校验记录${icon("chevron")}</summary>${reports}</details>` : ""}
    </section></aside>`;
}
function labelTag(side, tag, label) {
  return `<span class="scene-tag ${side}"><b>${tag}</b>${label}</span>`;
}
const overlaySize = new ResizeObserver(() => renderOverlay());
function bindViewer() {
  const c = getCase(),
    v = $("#viewport");
  overlaySize.disconnect();
  if (!v || !c) return;
  const source = comparisonSource(c);
  const alignable = source && !source.reference &&
    (!c.before_width || c.before_width === c.width) &&
    (!c.before_height || c.before_height === c.height);
  const single = singleFrameLabel(c);
  if (!source || (source.reference && state.mode === "difference")) state.mode = "after";
  else if (!alignable && state.mode === "difference") state.mode = "compare";
  const compare = state.mode === "compare",
    diff = state.mode === "difference";
  v.className = "viewport " + state.mode;
  v.style.setProperty("--cut", `${state.cut}%`);
  const img = (url, cls, alt) =>
    `<img class="scene-layer ${cls}" src="${h(mediaUrl(url))}" alt="${alt}" draggable="false">`;
  $("#viewer-image-error")?.remove();
  v.innerHTML =
    img(c.after_url, "after-layer", single || "编辑后图像") +
    (compare || diff ? img(source.url, "before-layer", source.reference ? "参考图" : "编辑前图像") : "") +
    `<svg class="boxes" viewBox="0 0 ${Number(c.width) || 1} ${Number(c.height) || 1}" aria-label="目标位置"></svg>` +
    (compare
      ? `<div class="split-rule"><div class="split-grip">${icon("grip")}</div></div><input class="split-range" type="range" min="0" max="100" value="${state.cut}" aria-label="左右图像比较分界位置">${labelTag("left", "A", source.left)}${labelTag("right", "B", source.right)}`
      : diff
        ? labelTag("left", "Δ", "像素差异")
        : single ? "" : labelTag("right", "B", "编辑后"));
  for (const layer of $$(".scene-layer", v)) {
    const failed = () => {
      if (!layer.isConnected || $("#viewer-image-error")) return;
      v.insertAdjacentHTML("afterend", `<div id="viewer-image-error" class="people-error" role="alert">无法读取画面。 ${btn("重试", "retry-image")}</div>`);
    };
    layer.addEventListener("error", failed, {once: true});
    if (layer.complete && !layer.naturalWidth) failed();
  }
  $$("[data-mode]").forEach((b) => {
    b.classList.toggle("active", b.dataset.mode === state.mode);
    b.setAttribute("aria-pressed", b.dataset.mode === state.mode);
    if (b.dataset.mode === "compare")
      b.title = compare ? "关闭滑动对比" : "拖动绿线查看两张图";
    if (b.dataset.mode === "difference") {
      b.disabled = !alignable;
      b.title = alignable ? "逐像素绝对差" : "图像尺寸不同，无法直接计算像素差";
    }
  });
  $("[data-act=boxes]")?.setAttribute("aria-pressed", String(state.boxes));
  $("[data-act=ocr-boxes]")?.setAttribute("aria-pressed", String(state.ocr));
  $(".split-range")?.addEventListener("input", (e) => {
    state.cut = Number(e.target.value);
    v.style.setProperty("--cut", `${state.cut}%`);
    rememberViewerChoice();
  });
  overlaySize.observe(v);
  renderOverlay();
}
function renderOverlay() {
  const svg = $(".boxes"),
    c = getCase();
  if (!svg || !c) return;
  const url = new URL(location.href);
  if (!state.predRun && (viewerChoices.has(c.id) || state.mode === "after" && state.boxes)) {
    url.searchParams.set("case", c.id);
    url.searchParams.set("boxes", state.boxes ? "1" : "0");
    if (state.mode === "after") url.searchParams.delete("view");
    else url.searchParams.set("view", state.mode);
  } else {
    url.searchParams.delete("boxes");
    url.searchParams.delete("view");
  }
  if (state.ocr) url.searchParams.set("ocr","1");
  else url.searchParams.delete("ocr");
  if (url.href !== location.href) history.replaceState(null, "", url);
  const predictions = getPrediction(c)?.predictions || [];
  const scale = Math.min(svg.clientWidth / c.width, svg.clientHeight / c.height) || 1;
  const stroke = Math.max(c.width / 380, 1.5 / scale),
    font = Math.max(c.width / 85, 11 / scale);
  const captions = [];
  function box(o, colour, label, beside = false, below = false, candidate = false) {
    const b = o.bbox_xyxy;
    if (!Array.isArray(b) || b.length !== 4 || !b.every(Number.isFinite))
      return "";
    const [x, y, r, d] = b,
      caption = h(label);
    const above = y > font * 1.7;
    let textY = above
      ? y - font * 0.43
      : Math.min(c.height - font * 0.3, y + font * 1.2);
    const labelWidth = Math.min(
      c.width,
      Math.max(font * 2.3, Math.min(22, String(label).length) * font * 0.84),
    );
    let labelX = Math.min(x, c.width - labelWidth);
    if (below && d + font * 1.65 < c.height) {
      textY = d + font * 1.25;
    } else if (beside) {
      const gap = font * 0.3;
      if (r + gap + labelWidth <= c.width || x >= labelWidth + gap) {
        labelX = r + gap + labelWidth <= c.width ? r + gap : x - labelWidth - gap;
        textY = Math.min(c.height - font * 0.35, y + font);
      }
    }
    if (o.track_id || candidate) {
      // Keep labels legible when a row of distant targets shares the same horizon.
      labelX = Math.max(0, Math.min((x+r-labelWidth)/2, c.width-labelWidth));
      const step = font * 1.55;
      const fits = top => top >= 0 && top+step < c.height && !captions.some(([l,t,right]) =>
        l < labelX+labelWidth+stroke && right+stroke > labelX && Math.abs(t-top)<step);
      for (let i=0; i<12; i++) {
        const top = y - (i+1)*step;
        if (fits(top)) { textY=top+font; break; }
        if (fits(d+stroke+i*step)) { textY=d+stroke+i*step+font; break; }
      }
      captions.push([labelX,textY-font,labelX+labelWidth]);
    }
    const dash = candidate ? 'data-target-candidate stroke-dasharray="7 4" ' : "";
    return `<g>${o.track_id ? `<title>${h(o.category)} · ${h(o.track_id)}</title>` : ""}<rect ${dash}x="${x}" y="${y}" width="${Math.max(0, r - x)}" height="${Math.max(0, d - y)}" fill="none" stroke="${colour}" stroke-width="${stroke}"/><rect x="${labelX}" y="${textY - font}" width="${labelWidth}" height="${font * 1.35}" fill="${colour}"/><text x="${labelX + font * 0.2}" y="${textY}" fill="#172111" font-size="${font}">${caption}</text></g>`;
  }
  function proposal(o) {
    if (!inFrame(o.bbox_xyxy, c.width, c.height)) return "";
    const label = o.category || o.label || o.id || "";
    return box(o, "#ffbd72", `${FrameI18n.t("待审")} · ${label}`, false, false, true);
  }
  const focused = frameLabelFocus?.id === c.id && frameLabelFocus.sha === c.after_sha256 && state.mode === "after"
    ? box(frameLabelFocus, "#72eafa", frameLabelFocus.label, true) : "";
  const plan = $("[data-layout-toggle][aria-pressed=true]")?.plan;
  const checks = !state.predRun && plan?.id === c.id && plan.sha === c.after_sha256 ? plan.checks : null;
  const plannedRects = (checks || []).map((row,i) => {
    const b = row.planned_xyxy;
    if (!Array.isArray(b) || b.length !== 4 || !b.every(Number.isFinite)) return "";
    const [x,y,r,d] = b;
    return `<g><rect data-planned-box x="${x}" y="${y}" width="${r-x}" height="${d-y}" fill="none"
      stroke="#72eafa" stroke-width="2" stroke-dasharray="6 4" vector-effect="non-scaling-stroke"/>
      <text x="${x}" y="${Math.max(font, y-font*.4)}" font-size="${font}" fill="#72eafa" stroke="#101411"
      stroke-width="${font*.23}" paint-order="stroke">#${i+1}</text></g>`;
  }).join("");
  const people = !state.predRun && (state.boxes || checks)
    ? (checks ? c.reviewedPlayers : c.reviewedTargets) ?? c.reviewedPlayers ?? peopleDetection(c)?.objects ?? [] : [];
  const peopleRects = people.map(o => {
    const n = checks?.findIndex(row=>row.observed_id === o.id) ?? -1;
    const name = {player:"Player",pedestrian:"Pedestrian",person:"Person",vehicle:"Vehicle"}[o.category] || o.id;
    const label = c.discovered && !checks ? (o.label || o.category || o.id).replaceAll("_"," ")
      : o.track_id ? name[0]+" "+o.track_id.slice(-5) : name;
    const colour = o.track_status==="uncertain" ? "#ff8383" : c.discovered && !checks
      ? discoveryColour(o.category) : o.category==="vehicle" ? "#71e4de" : "#ffbd72";
    return box(o,colour,n < 0 ? label : `#${n+1} ${label}`,true, n >= 0);
  }).join("");
  const ocrRects = state.ocr && !state.predRun ? (c.textBoxes || []).map(row => {
    const [x,y,r,b] = row.bbox_xyxy;
    return `<rect data-ocr-box x="${x}" y="${y}" width="${r-x}" height="${b-y}" fill="none" stroke="#71dbff" stroke-width="1" vector-effect="non-scaling-stroke"><title>${h(row.text)}</title></rect>`;
  }).join("") : "";
  const sceneRects = c.showSceneText && !state.predRun ? (c.sceneTexts || []).map(row => {
    const [x,y,r,b] = row.bbox_xyxy;
    const style = row.status === "supported" ? 'stroke="#c8ff65"' : 'stroke="#ffbd72" stroke-dasharray="4 3"';
    return `<rect data-scene-box x="${x}" y="${y}" width="${r-x}" height="${b-y}" fill="none" ${style} stroke-width="2"
      vector-effect="non-scaling-stroke"><title>${h(row.text || FrameI18n.t("未能读取"))}</title></rect>`;
  }).join("") : "";
  const targetRects = (state.boxes
    ? [
        ...(getPrediction(c)
          ? (getPrediction(c).reference_boxes_xyxy || []).map((bbox_xyxy) => ({
              bbox_xyxy,
              category: "运行参考",
            }))
          : objectList(c).filter(o => state.predRun || (c.reviewedTargets == null &&
              !(state.config.frame_annotations_available && c.after_sha256 && c.source_kind === "model_edit")) ||
              c.showEditProposals || FrameExport.isReferenceBox(c,o))
        ).map(o => {
          if (!state.predRun && !FrameExport.isReferenceBox(c, o)) return proposal(o);
          const label = (c.layout_plan_id || c.source_kind === "model_edit") && o.id;
          return box(o, "#adff54", label || o.category || "参考");
        }),
        ...(!state.predRun && !checks ? (c.pendingTargets || []).map(proposal) : []),
        ...predictions.map((p, i) => box(p, "#76dbef", `P${i + 1}`)),
      ].join("")
    : "") + peopleRects;
  svg.innerHTML = ocrRects + sceneRects + targetRects + plannedRects + focused;
  svg.style.clipPath =
    state.mode === "compare" ? "inset(0 0 0 var(--cut))" : "none";
  return Boolean(targetRects);
}
function library() {
  return `<div class="library-tools"><label class="searchbox">${icon("search")}<input class="input" type="search" id="case-search" placeholder="搜索样本名称、指令或来源" aria-label="搜索样本" value="${h(state.search)}"></label><div class="segmented" role="group" aria-label="数据来源">${[
    ["all", "全部"],
    ["game", "游戏场景"],
    ["public", "公开配对"],
    ["local", "本地样本"],
  ]
    .map(
      ([id, label]) =>
        `<button class="mode ${state.group === id ? "active" : ""}" data-group="${id}">${label}</button>`,
    )
    .join(
      "",
    )}</div></div><div class="library-grid" id="library-results"></div>`;
}
function updateLibrary() {
  const target = $("#library-results");
  if (!target) return;
  const query = state.search.trim().toLocaleLowerCase();
  const local = (c) =>
    c.id.startsWith("local-") || !["game", "public"].includes(c.group);
  const filtered = state.cases.filter(
    (c) =>
      (state.group === "all" ||
        (state.group === "local"
          ? local(c)
          : c.group === state.group && !local(c))) &&
        [c.id, c.title, c.instruction, c.generation?.prompt, c.source, c.scene_group,
         ...(c.id.startsWith("local-") ? [] : [FrameI18n.t(c.title), FrameI18n.t(c.instruction)])]
        .join(" ")
        .toLocaleLowerCase()
        .includes(query),
  );
  target.innerHTML = filtered.length
    ? filtered.map((c) => thumb(c)).join("")
    : `<div class="empty">${icon("search")}${state.cases.length ? `没有符合条件的样本。${btn("清除筛选", "clear-filters")}` : "打开截图或生成场景，即可开始编辑。"}</div>`;
}
function experimentPage() {
  if (!state.runs.length)
    return `<div class="empty">${icon("flask")}暂无实验记录。选择定位策略与评测切分即可运行本地基准。<br>${btn("运行首个实验", "run", "lime", "play")}</div>`;
  const r = state.run,
    rows = state.runs;
  const list = `<aside class="panel"><div class="panel-head"><h2 class="panel-title">${icon("layers")}运行历史</h2><span class="count">${rows.length}</span></div><div class="history-list">${rows.map((x) => `<button class="history-item ${r?.id === x.id ? "active" : ""}" data-run="${h(x.id)}"><strong>${h(strategies[x.strategy] || x.method || x.strategy)}</strong><small>${h(fmtDate(x.created_at))} · ${h(splitName(x.split))} · ${h(x.id.slice(0, 8))}</small></button>`).join("")}</div></aside>`;
  if (!r)
    return `<div class="experiment-layout">${list}<div class="loading-panel">正在加载实验详情…</div></div>`;
  const a = r.aggregate || {},
    deltas = r.comparison?.deltas || {};
  const metrics = [
    ["precision", "定位精确率"],
    ["recall", "定位召回率"],
    ["f1", "F1"],
    ["mean_iou", "匹配框平均 IoU"],
  ];
  const denominators = {
    precision: `${a.tp} 命中 / ${a.scored_prediction_count} 个已评分预测`,
    recall: `${a.tp} 命中 / ${a.reference_count} 个参考框`,
    f1: "按所有已评分目标汇总",
    mean_iou: `仅统计 ${a.tp} 个命中框`,
  };
  const boxes = metrics
    .map(
      ([key, name]) =>
        `<div class="metric"><small>${name}</small><strong>${percent(a[key])}</strong><div class="delta">${h(denominators[key])}</div>${Number.isFinite(deltas[key]) ? `<div class="delta">较上次 ${deltas[key] >= 0 ? "+" : ""}${(deltas[key] * 100).toFixed(1)} 个百分点</div>` : ""}</div>`,
    )
    .join("");
  const resultRows = (r.per_case || [])
    .map(
      (x) =>
        `<tr><td>${state.cases.some((c) => c.id === x.case_id) ? `<button class="run-case" data-drill="${h(x.case_id)}">${h(x.title || x.case_id)}</button>` : h(x.title || x.case_id)}</td><td>${h(groupName(x.group))}</td><td class="mono">${x.prediction_status === "skipped_dimension_mismatch" ? "尺寸不同 · 已跳过" : (x.predictions?.length ?? "—")}</td><td class="mono">${x.metrics ? `${x.metrics.tp} / ${x.metrics.fp} / ${x.metrics.fn}` : "无参考框"}</td><td class="mono">${percent(x.background_preservation)}</td></tr>`,
    )
    .join("");
  return `<div class="experiment-layout">${list}<div><section class="panel run-stats"><div class="panel-head"><h2 class="panel-title">${icon("chart")}${h(strategies[r.strategy] || r.method || r.strategy)}</h2><span class="pill lime">${h(splitName(r.split))}</span></div><div class="metrics-grid">${boxes}</div><div class="run-facts"><span>已评分 <b>${h(a.scored_cases)} / ${h(a.case_count)}</b> 组</span><span>保护区保留率 <b>${percent(a.background_preservation)}</b>（${h(a.masked_cases)} 组有保护区）</span><span>耗时 <b>${Number.isFinite(a.elapsed_ms) ? Math.round(a.elapsed_ms) + " ms" : "—"}</b></span></div>${r.comparison ? `<p class="report-meta">变化值相对同一数据切分的上次运行 · ${h(strategies[r.comparison.baseline_strategy] || r.comparison.baseline_strategy)}</p>` : ""}<details class="report-meta"><summary>运行与数据版本</summary><div>运行 ID <code>${h(r.id)}</code></div><div>数据摘要 <code>${h(r.dataset_sha256)}</code></div><div>策略参数 <code>${h(JSON.stringify(r.params || {}))}</code></div></details></section><section class="panel"><div class="panel-head"><h2 class="panel-title">${icon("frame")}逐样本结果</h2><span class="fine">选择样本查看框的位置</span></div><div class="table-wrap"><table><thead><tr><th>图像对</th><th>来源</th><th>预测框</th><th title="以 IoU 0.5 匹配">命中 / 多检 / 漏检</th><th>保护区保留率</th></tr></thead><tbody>${resultRows}</tbody></table></div></section></div></div>`;
}
async function openRun(id, changeRoute = true) {
  const token = Symbol();
  state.loadingRun = token;
  try {
    const run = await api("/api/experiments/" + encodeURIComponent(id));
    if (state.loadingRun !== token) return;
    state.run = run;
    if (changeRoute) navigate("experiments");
    else render();
  } catch (e) {
    if (state.loadingRun === token && activeRoute() === "experiments") {
      $("#page-body").innerHTML =
        `<div class="empty">${h(e.message)} ${btn("重试", "retry", "secondary", "flask")}</div>`;
    }
  } finally {
    if (state.loadingRun === token) state.loadingRun = null;
  }
}
const dialog = $("#modal");
let busy = false;
let annotationDraft = [];
let draftChanged = false;
function mayDiscardDraft() {
  return !draftChanged || window.confirm(FrameI18n.t("放弃尚未保存的更改？"));
}
function modal(title, contents) {
  draftChanged = false;
  dialog.dataset.origin = location.href;
  $("#modal-body").innerHTML =
    `<div class="dialog-head"><h2 id="modal-heading" tabindex="-1">${title}</h2><div class="dialog-tools"><select data-ui-language aria-label="中文 / English"><option value="zh-CN">中文</option><option value="en">English</option></select>${ib("关闭对话框", "dismiss", "close")}</div></div><div class="dialog-main">${contents}</div>`;
  if (!dialog.open) dialog.showModal();
  else $("#modal-heading").focus();
}
function formEnd(label) {
  return `<p class="form-error" role="alert" hidden></p><div class="dialog-foot">${btn("取消", "dismiss", "secondary")}<button type="submit" class="btn lime">${label}</button></div>`;
}
const exportFormats = {
  yolo: ["YOLO", "每个参考框保存为类别编号、归一化中心点和宽高。类别顺序见 classes.txt。"],
  coco: ["COCO", "instances.json 包含类别、图像信息和像素坐标框 [左, 上, 宽, 高]。"],
  framelab: ["RAZERImageLab JSON", "manifest.json 保留对象 ID、像素边界框、属性和归属关系。"],
};
const exportScopes = {
  saved: "当前成图 · 已保存标注",
  pixels: "当前成图 · 像素复读 HUD",
  case: "当前成图 · 仅审核通过",
  pack: "当前数据包 · 仅审核通过",
};
function exportScopePicker(scope) {
  const options = Object.entries(exportScopes).filter(([id]) => id !== "pixels" || state.config.dataset_exchange_available).map(([id, name]) =>
    `<option value="${id}" ${id === scope ? "selected" : ""}>${h(name)}</option>`).join("");
  return `<label for="export-scope">导出范围</label><select id="export-scope">${options}</select>` +
    (state.config.training_export_available ? '<button class="text-btn training-export-link" type="button" data-act="training-export">按训练用途预检与导出</button>' : "");
}
function bindExportScope(format) {
  const control = $("#export-scope", dialog);
  control.onchange = () => exportModal($("#export-format", dialog)?.value || format, "", control.value);
}
function reviewedExportModal(c, format, scope) {
  const options = Object.entries(exportFormats).map(([id, [name]]) =>
    `<option value="${id}" ${id === format ? "selected" : ""}>${h(name)}</option>`).join("");
  const frames = scope === "case" ? [c] : state.cases;
  const approved = frames.filter(row => row.human_review?.status === "approved" && !row.human_review.stale).length;
  modal("导出标注", `<section class="annotation-export">${exportScopePicker(scope)}
    <p class="fine"><span>范围内已审核通过</span> <strong data-reviewed-count>${approved} / ${frames.length}</strong></p>
    <label for="export-format">导出格式</label><select id="export-format">${options}</select>
    <p class="form-help">ZIP 保存已通过的成图和人工审核后的标签。仅含 HUD 的样本单独保存。</p>
    <p role="status" id="export-status"></p>
    <div class="dialog-foot"><button type="button" id="export-download" class="btn lime">${icon("download")}下载 ZIP</button></div></section>`);
  bindExportScope(format);
  const panel = $(".annotation-export", dialog), picker = $("#export-format", panel);
  const range = $("#export-scope", panel), download = $("#export-download", panel), status = $("#export-status", panel);
  const key = packId;
  download.onclick = async () => {
    if (download.disabled) return;
    download.disabled = range.disabled = picker.disabled = true;
    status.className = "";
    status.textContent = "正在校验成图并准备 ZIP…";
    try {
      const kind = picker.value === "framelab" ? "json" : picker.value;
      const params = new URLSearchParams({scope, format: kind});
      if (scope === "case") params.set("case_id", c.id);
      const response = await fetch(packUrl("/api/human-review/export.zip?" + params, key), {cache: "no-store"});
      if (!response.ok) {
        const error = await response.json().catch(() => null);
        throw new Error(error?.error || "导出失败，请检查本地连接后重试。");
      }
      if (!(response.headers.get("Content-Type") || "").startsWith("application/zip")) throw new Error("服务返回了无效的数据，请刷新后重试。");
      const blob = await response.blob();
      if (!dialog.open || !panel.isConnected || getCase()?.id !== c.id || packId !== key) return;
      const filename = `${scope === "case" ? c.id : key}-approved-${kind}.zip`;
      downloadFile({filename, blob});
      status.className = "export-success";
      status.innerHTML = `<span>ZIP 下载已开始。</span> <code>${h(filename)}</code>`;
    } catch (error) {
      status.className = "form-error";
      status.textContent = error instanceof TypeError ? "导出失败，请检查本地连接后重试。" : error.message;
    } finally {
      download.disabled = range.disabled = picker.disabled = false;
    }
  };
}
function exportModal(format = "yolo", notice = "", scope = "") {
  const c = getCase();
  if (!c) return;
  if (!scope) {
    const hasHud = c.hud_readings?.fields?.some(f => f.status === "observed") ||
      c.objects?.some(o => /hud|text|health|combo|score|readout/i.test(o.category));
    scope = state.config.dataset_exchange_available && hasHud && c.has_object_reference !== true ? "pixels" : "saved";
  }
  if (scope === "pixels") return pixelExportModal(c);
  if (scope === "case" || scope === "pack") return reviewedExportModal(c, format, scope);
  const inspected = FrameExport.inspect(c);
  const allowed = ["labeled", "empty"].includes(inspected.status);
  const hud = FrameExport.hudReport(c);
  if (!allowed && hud) {
    modal("导出标注", `<section class="annotation-export"><strong${sourceText(c)}>${h(c.title || c.id)}</strong>${exportScopePicker(scope)}
    <p class="form-help">候选读数可供复核，像素复读标签可在导出范围中选择。</p>
      <div class="dialog-foot">${hudExportButton(c)}</div></section>`);
    bindExportScope(format);
    return;
  }
  const classes = FrameExport.classes(state.cases);
  const counts = new Map();
  if (allowed) {
    for (const obj of c.objects) counts.set(obj.category, (counts.get(obj.category) || 0) + 1);
  }
  const path = packUrl("/media/" + encodeURIComponent(c.id) + "/after");
  modal("导出标注", `<section class="annotation-export">
    <div class="export-sample"><img src="${h(path)}" alt=""><div><strong${sourceText(c)}>${h(c.title || c.id)}</strong>
      <div class="export-meta"><span>${h(c.width)} × ${h(c.height)} px</span><span>参考对象</span><b>${allowed ? inspected.count : "—"}</b></div></div></div>
    ${exportScopePicker(scope)}<label for="export-format">导出格式</label>
    <select id="export-format" aria-describedby="export-format-help">${Object.entries(exportFormats).map(([key, [name]]) =>
      `<option value="${key}" ${key === format ? "selected" : ""}>${name}</option>`).join("")}</select>
    <p class="form-help" id="export-format-help"></p>
    <div class="export-classes"><table><caption>数据包类别</caption><thead></thead><tbody></tbody></table></div>
    <p class="fine">${hud ? "ZIP 包含成图、已保存的对象标注和 HUD 数值 JSON。" : "ZIP 包含当前成图原文件，仅导出已保存的对象标注。其他场景对象和检测候选框需先经人工复核并保存。"}</p>
    ${inspected.status === "empty" ? '<p class="fine">已核对为空，此样本将导出零个参考框。</p>' : ""}
    ${!allowed ? `<p class="form-error">${h(inspected.reason)}</p>` : ""}
    <p role="status" id="export-status"></p>
    <div class="dialog-foot">${hud ? hudExportButton(c) : ""}${!allowed ? btn("标注", "annotate", "secondary", "pencil") : ""}
      <button type="button" id="export-download" class="btn lime" ${allowed ? "" : "disabled"}>${icon("download")}下载 ZIP</button></div>
    </section>`);
  bindExportScope(format);
  const panel = $(".annotation-export", dialog);
  const picker = $("#export-format", panel);
  const download = $("#export-download", panel);
  const status = $("#export-status", panel);
  function showFormat() {
    const nativeFormat = picker.value === "framelab";
    $("#export-format-help", panel).textContent = exportFormats[picker.value][1];
    $("thead", panel).innerHTML = `<tr>${nativeFormat ? "" : '<th scope="col">ID</th>'}<th scope="col">类别名称</th><th scope="col">当前成图对象数</th></tr>`;
    $("tbody", panel).innerHTML = classes.length ? classes.map((name, i) =>
      `<tr>${nativeFormat ? "" : `<td>${i + (picker.value === "coco" ? 1 : 0)}</td>`}<td data-i18n-skip>${h(name)}</td><td>${allowed ? counts.get(name) || 0 : "—"}</td></tr>`).join("") :
      `<tr><td colspan="${nativeFormat ? 2 : 3}">此数据包暂无参考类别。</td></tr>`;
    status.textContent = "";
    status.className = "";
  }
  showFormat();
  status.textContent = notice;
  picker.onchange = showFormat;
  download.onclick = async () => {
    if (!allowed || download.disabled) return;
    download.disabled = picker.disabled = true;
    status.className = "";
    status.textContent = "正在校验成图并准备 ZIP…";
    try {
      const [catalog, response] = await Promise.all([api("/api/cases", {cache: "no-store"}), fetch(path, {cache: "no-store"})]);
      if (!dialog.open || !panel.isConnected) return;
      if (!response.ok) throw new Error("无法读取成图，请重试。");
      const current = catalog.cases.find(item => item.id === c.id);
      if (getCase()?.id !== c.id || !current || state.route !== "workspace") {
        throw new Error("当前样本已变化，请重新打开导出窗口。");
      }
      const referenceVersion = item => JSON.stringify([item.after_sha256, item.width, item.height,
        item.label_revision, item.has_object_reference, item.ground_truth, item.annotation_source, item.objects, item.hud_readings]);
      if (referenceVersion(c) !== referenceVersion(current) ||
          JSON.stringify(classes) !== JSON.stringify(FrameExport.classes(catalog.cases))) {
        state.cases = catalog.cases;
        render();
        exportModal(picker.value, "标注或类别表已更新，请核对后重新下载。");
        return;
      }
      const archive = await FrameExport.build({format: picker.value, caseRecord: current, packCases: catalog.cases,
        packId, image: await response.blob()});
      if (!dialog.open || !panel.isConnected || getCase()?.id !== c.id || state.route !== "workspace") return;
      downloadFile(archive);
      status.className = "export-success";
      status.innerHTML = `<span>ZIP 下载已开始。</span> <code>${h(archive.filename)}</code>`;
    } catch (error) {
      status.className = "form-error";
      status.textContent = error instanceof TypeError ? "导出失败，请检查本地连接后重试。" : error.message;
    } finally {
      picker.disabled = download.disabled = false;
    }
  };
}
function downloadFile(file) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file.blob);
  link.download = file.filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
}
function modelProgress(message, pending = false) {
  return `<div class="model-progress" ${pending ? "" : "hidden"}><span class="model-spinner" aria-hidden="true"></span><span role="status">${h(message)}</span><time aria-hidden="true"></time></div>`;
}
async function postModelEdit(form, path, payload) {
  const progress = $(".model-progress", form), elapsed = $("time", progress);
  const inputs = [...form.elements].filter((el) => !el.disabled);
  inputs.forEach((el) => { el.disabled = true; });
  progress.hidden = false;
  progress.scrollIntoView({block: "nearest"});
  const start = performance.now();
  elapsed.textContent = "0 s";
  const timer = setInterval(() => { elapsed.textContent = `${Math.floor((performance.now() - start) / 1000)} s`; }, 1000);
  try {
    if (path === "/api/edits/gemini") {
      return await FrameEditRequests.send([state.config.workspace_id, state.config.dataset_id, packId],
        payload, request => post(path, request));
    }
    return await post(path, payload);
  } finally {
    clearInterval(timer);
    inputs.forEach((el) => { el.disabled = false; });
    progress.hidden = true;
  }
}
function runModal() {
  const eligible = state.cases.filter(c => !singleFrameLabel(c) && c.split !== "unassigned");
  const count = eligible.filter((c) => c.split === "dev").length;
  modal(
    "运行定位实验",
    `<form id="runner"><p class="form-help">在固定的编辑前后图上预测变化区域，用已有参考框核对定位结果。此次运行在本机完成。</p><label>定位策略<select name="strategy">${(state.config.strategies || Object.keys(strategies))
      .map(
        (key) =>
          `<option value="${h(key)}" ${key === "components" ? "selected" : ""}>${h(strategies[key] || key)}</option>`,
      )
      .join(
        "",
      )}</select></label><label>评测切分<select name="split"><option value="dev">开发集</option><option value="test">测试集</option><option value="all">全部样本</option></select></label><p class="fine" id="run-count">本次评测 ${count} 组图像对。</p>${formEnd("开始运行")}</form>`,
  );
  $("#runner [type=submit]").disabled = !count;
  $("#runner [name=split]").onchange = (e) => {
    const size = eligible.filter(c => e.target.value === "all" || c.split === e.target.value).length;
    $("#run-count").textContent = `本次评测 ${size} 组图像对。`;
    $("#runner [type=submit]").disabled = !size;
  };
}
const challengeOptions = {
  "v2-v3": ["hysteresis-components", "object-regions"],
  "v1-v2": ["components", "hysteresis-components"],
};
function challengeSummary(run, comparison) {
  const scores = run?.summary;
  if (!scores || (run.comparison_id || "v1-v2") !== comparison)
    return '<p class="fine">此对照尚无运行记录。</p>';
  const names = ["baseline", "candidate"].map((role, i) => {
    const key = run.methods?.[role]?.strategy || challengeOptions[comparison][i];
    return h(strategies[key] || key);
  });
  const rows = [scores.baseline, scores.candidate].map((s, i) =>
    `<tr><td>${names[i]}</td><td>${percent(s.f1)}</td><td>${h(s.tp)}</td><td>${h(s.fp)}</td><td>${h(s.fn)}</td></tr>`
  ).join("");
  const diagnostic = run.positive_only ? `<p class="fine">含目标样本 F1 为 ${percent(run.positive_only.baseline.f1)} → ${percent(run.positive_only.candidate.f1)}。${scores.candidate.negative_cases ? `空目标样本中，${names[1]}有 ${h(scores.candidate.negative_cases_with_false_alarms)} / ${h(scores.candidate.negative_cases)} 组出现误报。` : ""}</p>` : "";
  return `<div class="table-wrap"><table><thead><tr><th>定位器</th><th>F1</th><th>命中</th><th>多检</th><th>漏检</th></tr></thead><tbody>${rows}</tbody></table></div><p class="fine">${h(splitName(run.split))} · ${h(scores.candidate.scored)} 组有参考 · ${h(fmtDate(run.created_at))}</p>${diagnostic}`;
}
function challengeModal(run, comparison = "v2-v3") {
  const options = Object.entries(challengeOptions).map(([key, pair]) =>
    `<option value="${key}" ${key === comparison ? "selected" : ""}>${key} · ${pair.map(id => h(strategies[id])).join(" → ")}</option>`
  ).join("");
  modal("冻结参数对照", `<form id="challenge-runner"><label>对照方法<select name="comparison">${options}</select></label><div id="challenge-summary" aria-live="polite"></div><p class="form-help">两种定位器在当前数据包随附的测试图上使用相同输入。实验沿用冻结参数，个人导入和修改的标签不参与本次复测。</p>${formEnd("在测试集运行")}</form>`);
  const form = $("#challenge-runner"), summary = $("#challenge-summary"), picker = form.elements.comparison;
  let version = 0;
  async function loadSummary() {
    const current = ++version, selected = picker.value;
    summary.textContent = "正在读取最近记录…";
    try {
      const {challenge} = await api("/api/challenges/latest?comparison=" + encodeURIComponent(selected));
      if (current === version && form.isConnected) summary.innerHTML = challengeSummary(challenge, selected);
    } catch (error) {
      if (current === version && form.isConnected) summary.textContent = error.message;
    }
  }
  picker.onchange = loadSummary;
  if (run) summary.innerHTML = challengeSummary(run, comparison);
  else loadSummary();
}
function pixelExportModal(c) {
  modal("导出标注", `<section class="annotation-export">${exportScopePicker("pixels")}
    <p>仅导出与当前成图局部盲读一致的文字及坐标。</p><div role="status" id="pixel-status"></div>
    <div class="dialog-foot"><button class="btn lime" id="pixel-check">检查并复读</button></div></section>`);
  bindExportScope("framelab");
  const check=$("#pixel-check",dialog), status=$("#pixel-status",dialog), key=packId;
  check.onclick=async () => {
    check.disabled=true;
    status.textContent=FrameI18n.t("定位与盲读中…");
    try {
      const {report}=await post("/api/pixel-labels",{case_id:c.id,after_sha256:c.after_sha256});
      if (!status.isConnected || key!==packId) return;
      if(report.image_sha256!==c.after_sha256 || report.case_id!==c.id) throw new Error("校对记录与成图不符，请重新打开。");
      const rows=report.rows, matched=rows.filter(r=>r.status==="matched");
      status.innerHTML=rows.length ? `<ul>${rows.map(r=>`<li><code>${h(r.field)} · ${h(r.observed_text || "—")}</code>　<span>${h(FrameI18n.t(r.status==="matched"?"已匹配":"待复核"))}</span></li>`).join("")}</ul>` : h(FrameI18n.t("无可核对字段"));
      if(matched.length) {
        const a=document.createElement("a"); a.className="text-btn"; a.textContent=FrameI18n.t("下载已匹配标签");
        a.href=packUrl("/api/pixel-labels/export.zip?"+new URLSearchParams({case_id:c.id,after_sha256:c.after_sha256}),key);
        a.download=c.id+"-hud.zip"; status.append(a);
      }
    } catch(error) { status.textContent=error.message; }
    finally { check.disabled=false; }
  };
}

function importDatasetModal() {
  modal("导入数据包", `<form id="dataset-import"><label>选择工作台导出的 ZIP<input type="file" class="input" name="archive" accept=".zip,application/zip" required></label>
    <p class="form-help">数据包最大为 256 MiB。</p>${formEnd("导入并打开")}</form>`);
  const form=$("#dataset-import",dialog);
  form.onsubmit=async e=>{
    e.preventDefault();
    const file=form.elements.archive.files[0], button=form.querySelector("[type=submit]");
    if(!file || button.disabled) return;
    if(file.size>256*1024**2) return formError(FrameI18n.t("数据包最大为 256 MiB。"));
    button.disabled=true;
    try {
      button.textContent=FrameI18n.t("正在校验数据包…");
      const response=await fetch(packUrl("/api/datasets/import"),{method:"POST",headers:{"Content-Type":"application/zip"},body:file});
      const result=await response.json();
      if(!response.ok) throw new Error(result.error);
      if(form.isConnected && dialog.open) location.assign(packUrl("/?case="+encodeURIComponent(result.case_id)+"#workspace",result.pack));
    } catch(error) {formError(error.message);}
    finally {button.disabled=false;button.textContent=FrameI18n.t("导入并打开");}
  };
}
function importModal() {
  modal(
    "导入图像对",
    `<form id="importer"><label>样本名称<input name="title" class="input" required maxlength="80" placeholder="例如：雨夜赛道上的蓝色赛车"></label><label>编辑指令<textarea name="instruction" class="input" required maxlength="1500" placeholder="描述原图到成图发生的修改"></textarea></label><div class="field-row"><label>编辑前<input type="file" class="input" name="before" accept="image/png,image/webp,image/jpeg" required></label><label>编辑后<input type="file" class="input" name="after" accept="image/png,image/webp,image/jpeg" required></label></div><p class="form-help">选择显示尺寸一致的单帧 PNG、JPEG 或 WebP，每张最多 8 MiB。导入后可添加人工参考框。</p>
    <label class="check"><input type="checkbox" name="measure_hud"><span>注册原生血条量测</span></label>
    <fieldset name="hud_region" hidden disabled><p class="fine">请在指令中写明起止血量，例如“将血条从100%改为65%”。下方坐标使用原图像素，依次为左、上、右、下。</p>
    <label>血条内部采样区域<input name="track_xyxy" class="input" required placeholder="1005, 1377, 1553, 1393"></label>
    <label>允许修改的范围<input name="support_xyxy" class="input" required placeholder="999, 1368, 1559, 1406"></label></fieldset>
    ${formEnd("保存图像对")}</form>`,
  );
  const form = $("#importer"), region = form.elements.hud_region;
  form.elements.measure_hud.onchange = e => {region.hidden = region.disabled = !e.target.checked;};
}
function screenshotModal(taskId) {
  if (!state.config.screenshot_import_available) {
    modal("打开截图", '<p class="form-help">当前服务版本不支持单张截图。请更新并重启服务。</p>');
    return;
  }
  modal("上传图像", `<form id="screenshot-importer">
    <label class="source-drop">
      <input type="file" name="source_image" aria-label="选择截图" accept="image/png,image/jpeg,image/webp" required>
      <span class="source-drop-art" aria-hidden="true">${icon("upload")}</span>
      <strong class="source-drop-label">拖入图像，或点击选择</strong>
      <small class="source-drop-info">PNG、JPEG 或 WebP，最大 8 MiB</small>
    </label>
    <label>项目名称（可选）<input type="text" name="title" class="input" maxlength="160" placeholder="留空使用创建时间"></label>
    ${state.config.frame_annotations_available ? annotationRequestFields() : ""}
    ${formEnd("打开图像")}</form>`);
  const form = $("#screenshot-importer");
  bindAnnotationRequest(form);
  if (taskId) form.dataset.taskId = taskId;
  const input = form.elements.source_image;
  const zone = $(".source-drop", form);
  const art = $(".source-drop-art", zone);
  const caption = $(".source-drop-label", zone);
  const info = $(".source-drop-info", zone);
  let sequence = 0;
  const submit = $("[type=submit]", form);
  submit.disabled = true;
  input.onchange = async () => {
    const token = ++sequence;
    const file = input.files[0];
    submit.disabled = true;
    formError("");
    zone.classList.remove("is-ready");
    art.innerHTML = icon("upload");
    caption.textContent = "拖入图像，或点击选择";
    info.textContent = "PNG、JPEG 或 WebP，最大 8 MiB";
    if (!file) return;
    let url;
    try {
      validateUpload(file);
      const preview = new Image();
      preview.alt = "";
      url = URL.createObjectURL(file);
      preview.src = url;
      await preview.decode();
      if (token !== sequence || !dialog.open || !form.isConnected) return;
      if (preview.naturalWidth * preview.naturalHeight > 16000000) throw new Error("图片最多 1600 万像素。");
      art.replaceChildren(preview);
      zone.classList.add("is-ready");
      caption.textContent = "点击更换图像";
      info.textContent = `${preview.naturalWidth} × ${preview.naturalHeight} · ${(file.size / 1048576).toFixed(2)} MiB`;
      submit.disabled = false;
    } catch (error) {
      if (token !== sequence || !dialog.open || !form.isConnected) return;
      input.value = "";
      formError(error.name === "EncodingError" ? "无法读取这张图像，请重新选择。" : error.message);
    } finally {
      if (url) URL.revokeObjectURL(url);
    }
  };
  zone.ondragover = e => {
    e.preventDefault();
    if (!busy) zone.classList.add("drag-over");
  };
  zone.ondragleave = e => { if (!zone.contains(e.relatedTarget)) zone.classList.remove("drag-over"); };
  zone.ondrop = e => {
    e.preventDefault();
    zone.classList.remove("drag-over");
    if (busy) return;
    if (e.dataTransfer.files.length !== 1) {
      input.value = "";
      input.onchange();
      formError("每个任务请选择一张起始图像。");
      return;
    }
    input.files = e.dataTransfer.files;
    input.dispatchEvent(new Event("change", {bubbles:true}));
  };
}
function editModal(tab, reuseDraw = false) {
  const c = getCase();
  if (!c && tab !== "remove") return;
  tab ??= "gemini";
  const options = `<label>输入版本<select name="frame">${c ? `<option value="after">${editFrameLabel(c)}</option>` : ""}${c && !singleFrameLabel(c) && tab !== "intent" ? '<option value="before">原图（编辑前）</option>' : ""}${getTask() ? "" : '<option value="upload">上传新截图</option>'}</select></label><label id="new-source-field" hidden>新截图<input class="input" type="file" name="source_image" accept="image/png,image/jpeg,image/webp" disabled></label>`;
  function syncUploadField(form) {
    const upload = form.elements.frame.value === "upload";
    $("#new-source-field", form).hidden = !upload;
    form.elements.source_image.disabled = !upload;
    form.elements.source_image.required = upload;
    if (!upload) form.elements.source_image.value = "";
  }
  const editors = [
    ["gemini", "模型编辑"], ["intent", "按指令改数值"], ["hud", "本地 HUD"], ["composite", "插入素材"],
  ];
  const tabs = `<div class="tabs-inline" role="group" aria-label="编辑方式">${editors.map(([key, label]) => `<button type="button" class="mode ${key === tab ? "active" : ""}" aria-pressed="${key === tab}" data-edit-tab="${key}">${label}</button>`).join("")}</div>`;
  if (tab === "remove" && hasRemovalEditor(state.config)) return openRemovalEditor(c, "", options, syncUploadField, reuseDraw);
  if (tab === "layout") return openLayoutEditor(c);
  if (tab === "intent") return openIntentEditor(c, tabs, options, syncUploadField);
  if (tab === "composite") return openCompositeEditor(c, tabs, options, syncUploadField);
  if (tab === "gemini") {
    const model = state.config.agents?.edit || state.config.gemini_image_model;
    const configured = state.config.image_edit_available ?? state.config.gemini_available;
    const setup = !configured ? '<div class="removal-setup"><strong>此模型尚未配置</strong><p class="form-help"><button type="button" class="text-btn" data-act="api-settings">打开 API 与模型设置</button></p></div>' : "";
    modal(
      "编辑样本",
      `${tabs}${setup}<form id="gemini-editor">${model ? `<p class="form-help">图像模型 · <code>${h(model)}</code></p>` : ""}${options}
        <label>编辑指令<textarea class="input" name="instruction" maxlength="2000" required placeholder="描述要编辑的对象与目标效果"></textarea></label>
        <p class="form-help">视觉模型会对照原图与编辑指令审查成图。</p>
        <label class="check-option"><input type="checkbox" name="annotate_people">成图后检测人物</label>
        ${modelProgress(`正在等待 ${model || "Gemini"} 返回编辑结果…`)}${formEnd("生成编辑图")}</form>`,
    );
    const form = $(`#${tab}-editor`);
    $("[type=submit]", form).disabled = !configured;
    form.elements.frame.onchange = () => syncUploadField(form);
    return;
  }
  const owners = Array.isArray(c.reference_object_ids)
    ? objectList(c).filter(o => c.reference_object_ids.includes(o.id))
    : FrameExport.inspect(c).status === "labeled" ? objectList(c) : [];
  const ownerSelect = `<label id="owner-field" hidden>关联对象（可选）<select name="owner_id" disabled><option value="">不关联</option>${owners.map((o) => `<option value="${h(o.id)}">${h(o.category || "对象")} · ${h(o.id)}</option>`).join("")}</select></label>`;
  modal(
    "编辑样本",
    `${tabs}<form id="hud-editor">${options}${ownerSelect}<div class="hud-preview"><div class="hud-surface"><canvas id="hud-preview" aria-label="血条预览，点击画面设置左上角位置"></canvas></div><span class="note">点击预览设置血条左上角，或输入像素坐标。</span></div><label>血量（%）<input class="input" type="number" name="hp" value="65" min="0" max="100" required></label><div class="field-row three"><label>横坐标 X<input type="number" name="x" class="input" min="0" required></label><label>纵坐标 Y<input type="number" name="y" class="input" min="0" required></label><label>宽度（px）<input type="number" name="width" class="input" min="8" required></label></div><p class="fine">本地绘制 HUD，并同步记录血量与像素框。</p>${formEnd("保存编辑结果")}</form>`,
  );
  const form = $("#hud-editor"),
    canvas = $("#hud-preview");
  const preview = $(".hud-surface", form);
  const note = $(".hud-preview .note", form);
  const submit = $("[type=submit]", form);
  let picture = null,
    version = 0;
  async function reset() {
    const generation = ++version;
    const frame = form.elements.frame.value;
    syncUploadField(form);
    const canAssociate = frame === "after" && owners.length > 0;
    form.elements.owner_id.value = "";
    form.elements.owner_id.disabled = !canAssociate;
    $("#owner-field", form).hidden = !canAssociate;
    submit.disabled = true;
    preview.hidden = true;
    picture = null;
    formError("");
    if (frame === "upload" && !form.elements.source_image.files.length) {
      note.textContent = "选择一张新截图以预览血条。";
      return;
    }
    const image = new Image();
    note.textContent = "正在读取截图…";
    try {
      image.src =
        frame === "upload"
          ? await asDataURL(validateUpload(form.elements.source_image.files[0]))
          : mediaUrl(frame === "before" ? c.before_url : c.after_url);
      await image.decode();
      if (generation !== version || !form.isConnected) return;
      if (image.naturalWidth < 8 || image.naturalHeight < 6)
        throw new Error("截图尺寸过小，无法放置血条。");
    } catch (err) {
      if (generation === version && form.isConnected) {
        formError(err.message || "无法读取图片。");
        note.textContent = "请选择可解码的单帧截图。";
      }
      return;
    }
    picture = image;
    const w = image.naturalWidth,
      ht = image.naturalHeight;
    preview.hidden = false;
    note.textContent = `${w} × ${ht} 像素 · 点击预览设置血条左上角。`;
    submit.disabled = false;
    canvas.width = w;
    canvas.height = ht;
    const size = Math.min(w, Math.max(8, Math.round(w * 0.13)));
    const reference = frame === "after" ? owners[0]?.bbox_xyxy : null;
    form.elements.width.value = size;
    form.elements.width.max = w;
    form.elements.x.value = Math.max(
      0,
      Math.min(
        w - size,
        reference
          ? Math.round((reference[0] + reference[2] - size) / 2)
          : Math.round(w * 0.43),
      ),
    );
    form.elements.y.value = Math.max(
      0,
      Math.min(
        ht - Math.max(6, Math.round(size / 9)),
        reference ? Math.round(reference[1] - size / 7) : Math.round(ht * 0.36),
      ),
    );
    paint();
  }
  function paint() {
    const ctx = canvas.getContext("2d"),
      w = Number(form.elements.width.value),
      x = Number(form.elements.x.value),
      y = Number(form.elements.y.value),
      hp = Number(form.elements.hp.value);
    form.elements.x.max = Math.max(0, canvas.width - w);
    form.elements.y.max = Math.max(
      0,
      canvas.height - Math.max(6, Math.round(w / 9)),
    );
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (picture && picture.complete && picture.naturalWidth)
      ctx.drawImage(picture, 0, 0, canvas.width, canvas.height);
    const ht = Math.max(6, Math.round(w / 9));
    ctx.fillStyle = "#101918";
    ctx.fillRect(x, y, w, ht);
    ctx.fillStyle = "#45504c";
    ctx.fillRect(x + 2, y + 2, Math.max(0, w - 4), ht - 4);
    ctx.fillStyle = "#a3ff49";
    ctx.fillRect(
      x + 2,
      y + 2,
      Math.max(0, Math.round(((w - 4) * hp) / 100)),
      ht - 4,
    );
  }
  canvas.onpointerdown = (e) => {
    const b = canvas.getBoundingClientRect();
    form.elements.x.value = Math.max(
      0,
      Math.min(
        Number(form.elements.x.max),
        Math.round(((e.clientX - b.left) * canvas.width) / b.width),
      ),
    );
    form.elements.y.value = Math.max(
      0,
      Math.min(
        Number(form.elements.y.max),
        Math.round(((e.clientY - b.top) * canvas.height) / b.height),
      ),
    );
    paint();
  };
  form.addEventListener("input", (e) => {
    if (e.target.name !== "frame") paint();
  });
  form.elements.frame.onchange = reset;
  form.elements.source_image.onchange = reset;
  reset();
}
function annotateModal(includePeople = false) {
  const c = getCase();
  if (!c) return;
  annotationDraft = objectList(c).map((o) => ({
    ...o,
    bbox_xyxy: [...o.bbox_xyxy],
  }));
  if (includePeople) {
    for (const o of peopleDetection(c)?.objects || []) {
      if (annotationDraft.some((item) => item.category === o.category &&
          item.bbox_xyxy.every((v, i) => v === o.bbox_xyxy[i]))) continue;
      annotationDraft.push({ candidateId: o.id, category: o.category, bbox_xyxy: [...o.bbox_xyxy] });
    }
  }
  modal(
    "标注最终成图",
    `<form id="annotator"><p class="form-help">在成图上拖出矩形，或直接输入 [左, 上, 右, 下) 像素坐标。保存后此样本使用人工参考框。</p><div class="annotation-stage"><canvas id="annotation-canvas" width="${c.width}" height="${c.height}" aria-label="拖动绘制对象边界框"></canvas></div><label>对象类别<input class="input" id="category" maxlength="80" value="object"></label><div class="box-inputs">${["左 X", "上 Y", "右 X", "下 Y"].map((text, i) => `<label>${text}<input type="number" class="input" id="coord-${i}" step="1"></label>`).join("")}</div><button type="button" class="btn secondary" data-act="add-box">${icon("box")}加入列表</button><div class="draft-list" id="draft-list"></div>${formEnd("保存标注")}</form>`,
  );
  const canvas = $("#annotation-canvas"),
    ctx = canvas.getContext("2d"),
    pic = new Image();
  const form = $("#annotator");
  if (includePeople && annotationDraft.length > objectList(c).length) draftChanged = true;
  form.dataset.caseId = c.id;
  form.dataset.annotationRevision = c.label_revision || "";
  let editingObject = null;
  let start = null,
    drag = null;
  const drawBox = (b, txt, color) => {
    const line = Math.max(2, c.width / 260);
    ctx.strokeStyle = color;
    ctx.lineWidth = line;
    ctx.strokeRect(b[0], b[1], b[2] - b[0], b[3] - b[1]);
    ctx.font = `bold ${Math.max(12, c.width / 47)}px system-ui`;
    ctx.fillStyle = color;
    ctx.fillText(txt, b[0] + 2, Math.max(c.width / 40, b[1] - 3));
  };
  function paint() {
    ctx.clearRect(0, 0, c.width, c.height);
    if (pic.complete && pic.naturalWidth)
      ctx.drawImage(pic, 0, 0, c.width, c.height);
    annotationDraft.forEach((o) => drawBox(o.bbox_xyxy, o.candidateId || o.category,
      o.candidateId ? "#ffbd72" : "#adff54"));
    if (drag) drawBox(drag, $("#category").value, "#76dbef");
  }
  function refreshDraft() {
    $("#draft-list").innerHTML = annotationDraft
      .map(
        (o, i) =>
          `<div class="draft-row"><span>${h(o.category)}${o.candidateId ? ` · ${h(o.candidateId)}` : ""}${ownerInfo(o)}</span><code>${o.bbox_xyxy.join(", ")}</code><button class="text-btn" type="button" aria-label="调整第 ${i + 1} 个框" data-edit-box="${i}">${icon("pencil")}</button><button class="text-btn" type="button" aria-label="删除第 ${i + 1} 个框" data-remove-box="${i}">${icon("close")}</button></div>`,
      )
      .join("");
    paint();
  }
  const coord = (e) => {
    const b = canvas.getBoundingClientRect();
    return [
      Math.round(
        Math.max(
          0,
          Math.min(c.width, ((e.clientX - b.left) * c.width) / b.width),
        ),
      ),
      Math.round(
        Math.max(
          0,
          Math.min(c.height, ((e.clientY - b.top) * c.height) / b.height),
        ),
      ),
    ];
  };
  canvas.onpointerdown = (e) => {
    canvas.setPointerCapture(e.pointerId);
    start = coord(e);
    drag = null;
  };
  canvas.onpointermove = (e) => {
    if (!start) return;
    const [x, y] = coord(e);
    drag = [
      Math.min(x, start[0]),
      Math.min(y, start[1]),
      Math.max(x, start[0]),
      Math.max(y, start[1]),
    ];
    paint();
  };
  canvas.onpointerup = (e) => {
    if (!start) return;
    const [x, y] = coord(e);
    const b = [
      Math.min(x, start[0]),
      Math.min(y, start[1]),
      Math.max(x, start[0]),
      Math.max(y, start[1]),
    ];
    start = null;
    drag = null;
    if (b[0] < b[2] && b[1] < b[3]) {
      b.forEach((v, i) => ($(`#coord-${i}`).value = v));
      addBox();
    }
    paint();
  };
  canvas.onpointercancel = () => {
    start = null;
    drag = null;
    paint();
  };
  function addBox() {
    const cat = $("#category").value.trim();
    const b = [0, 1, 2, 3].map((i) => $(`#coord-${i}`).valueAsNumber);
    if (
      !cat ||
      !b.every(Number.isInteger) ||
      !(
        0 <= b[0] &&
        b[0] < b[2] &&
        b[2] <= c.width &&
        0 <= b[1] &&
        b[1] < b[3] &&
        b[3] <= c.height
      )
    ) {
      formError("请输入类别与图像范围内的有效矩形。");
      return;
    }
    formError("");
    if (editingObject) {
      editingObject.category = cat;
      editingObject.bbox_xyxy = b;
    } else {
      annotationDraft.push({ category: cat, bbox_xyxy: b });
    }
    draftChanged = true;
    resetBoxEditor();
    refreshDraft();
  }
  function resetBoxEditor() {
    editingObject = null;
    [0, 1, 2, 3].forEach((i) => ($(`#coord-${i}`).value = ""));
    $("[data-act=add-box]").innerHTML = icon("box") + "加入列表";
  }
  $("[data-act=add-box]").onclick = addBox;
  $("#draft-list").onclick = (e) => {
    const edit = e.target.closest("[data-edit-box]");
    if (edit) {
      editingObject = annotationDraft[Number(edit.dataset.editBox)];
      $("#category").value = editingObject.category;
      editingObject.bbox_xyxy.forEach((value, i) => {
        $(`#coord-${i}`).value = value;
      });
      $("[data-act=add-box]").innerHTML = icon("check") + "应用调整";
      $("#coord-0").focus();
      return;
    }
    const rm = e.target.closest("[data-remove-box]");
    if (!rm) return;
    const [removed] = annotationDraft.splice(Number(rm.dataset.removeBox), 1);
    draftChanged = true;
    if (removed === editingObject) resetBoxEditor();
    refreshDraft();
  };
  pic.onload = paint;
  pic.src = mediaUrl(c.after_url);
  refreshDraft();
}
function formError(text) {
  const msg = $(".form-error", dialog);
  if (msg) {
    msg.textContent = text;
    msg.hidden = !text;
  }
}
function validateUpload(file) {
  if (
    !file ||
    !["image/png", "image/jpeg", "image/webp"].includes(file.type) ||
    file.size > (state.config.max_upload_bytes || 8 * 1024 ** 2)
  )
    throw new Error("请选择不超过 8 MiB 的 PNG、JPEG 或 WebP 图片。");
  return file;
}
function asDataURL(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("读取图片失败。"));
    reader.onload = () => resolve(reader.result);
    reader.readAsDataURL(file);
  });
}
async function submitModal(event) {
  const form = event.target;
  if (!dialog.contains(form) || form.tagName !== "FORM") return;
  event.preventDefault();
  if (busy || $("[type=submit]", form).disabled) return;
  formError("");
  const commit = $("[type=submit]", form),
    label = FrameI18n.sourceText(commit);
  busy = true;
  commit.disabled = true;
  commit.textContent = "处理中…";
  const active = getCase();
  const origin = location.href;
  try {
    let result;
    if (form.id === "video-generator") {
      await submitVideo(form);
      return;
    }
    if (form.id === "challenge-runner") {
      const picker = form.elements.comparison, comparison = picker.value;
      picker.disabled = true;
      const { challenge } = await post("/api/challenges", {split: "test", comparison});
      state.historyLoaded = false;
      state.historyError = "";
      challengeModal(challenge, comparison);
      return;
    }
    if (form.id === "runner") {
      const detail = await post("/api/experiments", {
        strategy: form.elements.strategy.value,
        split: form.elements.split.value,
      });
      state.run = detail;
      state.predRun = null;
      state.historyLoaded = false;
      state.historyError = "";
      dialog.close();
      navigate("experiments");
      toast("实验已完成");
      return;
    }
    if (form.id === "scene-generator") {
      result = await submitSceneGeneration(form);
    } else if (form.id === "screenshot-importer") {
      result = await post("/api/screenshots", {
        task_id: form.dataset.taskId,
        title: form.elements.title.value.trim(),
        annotation_request: readAnnotationRequest(form),
        source_image: await asDataURL(validateUpload(form.elements.source_image.files[0])),
      });
    } else if (form.id === "importer") {
      const before = validateUpload(form.elements.before.files[0]);
      const after = validateUpload(form.elements.after.files[0]);
      let hudRegistration;
      if (form.elements.measure_hud.checked) {
        hudRegistration = {};
        for (const field of ["track_xyxy", "support_xyxy"]) {
          const parts = form.elements[field].value.trim().split(/[\s,，]+/);
          if (parts.length !== 4 || !parts.every(v => /^\d+$/.test(v)))
            throw new Error("每个区域需要四个非负整数坐标。");
          hudRegistration[field] = parts.map(Number);
        }
      }
      const [a, b] = await Promise.all([asDataURL(before), asDataURL(after)]);
      result = await post("/api/pairs", {
        title: form.elements.title.value,
        instruction: form.elements.instruction.value,
        before: a,
        after: b,
        ...(hudRegistration ? {hud_registration:hudRegistration} : {}),
      });
    } else if (form.id === "intent-editor") {
      result = await submitIntentEditor(form);
    } else if (form.id === "removal-editor") {
      result = await submitRemovalEditor(form);
    } else if (form.id === "composite-editor") {
      result = await submitCompositeEditor(form, active);
    } else if (form.id === "hud-editor") {
      const payload = { frame: form.elements.frame.value };
      if (payload.frame === "upload")
        payload.source_image = await asDataURL(
          validateUpload(form.elements.source_image.files[0]),
        );
      else payload.case_id = active.id;
      for (const key of ["x", "y", "width", "hp"])
        payload[key] = Number(form.elements[key].value);
      if (payload.frame === "after" && form.elements.owner_id.value) {
        payload.owner_id = form.elements.owner_id.value;
      }
      result = await post("/api/edits/hud", payload);
    } else if (form.id === "gemini-editor") {
      const frame = form.elements.frame.value;
      const payload = { frame, instruction: form.elements.instruction.value };
      if (form.elements.annotate_people.checked) payload.annotate_people = true;
      if (frame === "upload")
        payload.source_image = await asDataURL(
          validateUpload(form.elements.source_image.files[0]),
        );
      else payload.case_id = active.id;
      result = await postModelEdit(form, "/api/edits/gemini", payload);
    } else if (form.id === "annotator") {
      if ([0, 1, 2, 3].some((i) => $(`#coord-${i}`).value !== ""))
        throw new Error("请先将填写的坐标加入列表。");
      result = await post("/api/annotations", {
        case_id: form.dataset.caseId,
        annotation_revision: form.dataset.annotationRevision || null,
        objects: annotationDraft.map(({ id, category, bbox_xyxy }) => ({
          ...(id ? { id } : {}),
          category,
          bbox_xyxy,
        })),
      });
    }
    if (location.href !== origin || !dialog.open || !form.isConnected) return;
    const saved = result?.case || result;
    if (form.id === "scene-generator" && result?.report) rememberFidelity(saved, result.report, true);
    if (result?.pubg_validation_report || result?.pubg_validation_error) rememberPubgResult(saved, result);
    if (result?.task) rememberTask(result.task);
    state.predRun = null;
    if (saved?.people_detection_error)
      peopleRequests.set(saved.id, { error: `成图已保存。人物检测失败，可在此重试。${saved.people_detection_error}` });
    try {
      await refresh();
    } catch (error) {
      if (!saved?.id) throw error;
      state.cases = [...state.cases.filter(item => item.id !== saved.id), saved];
    }
    if (saved?.id && !state.cases.some(item => item.id === saved.id)) state.cases.push(saved);
    if (location.href !== origin || !dialog.open || !form.isConnected) return;
    dialog.close();
    if (saved?.id) selectCase(saved.id);
    if (form.id === "annotator") {
      state.boxes = true;
      state.mode = "after";
      bindViewer();
      toast("人工标注已保存");
    } else if (saved?.people_detection_error || saved?.people_detection) {
      state.mode = "after";
      state.boxes = Boolean(saved.people_detection);
      bindViewer();
      toast(saved.people_detection_error ? "成图已保存，请在人物检测区重试。" : "成图与人物检测结果已保存");
    } else if (form.id === "removal-editor") {
      toast("移除结果已保存，可点击「滑动对比」查看变化。");
    } else if (form.id === "screenshot-importer" || form.id === "scene-generator") {
      toast("任务图像已保存");
    } else {
      toast(getTask() ? "编辑版本已保存" : "已保存新样本");
    }
  } catch (err) {
    if (location.href !== origin || !dialog.open || !form.isConnected) return;
    formError(err.message);
    if (form.id === "intent-editor" && err.status === 409) {
      const retry = $("#recheck-intent", form);
      retry.hidden = false;
      retry.onclick = async () => {
        const text = form.elements.instruction.value;
        const id = form.elements.target_id.value;
        const engine = form.elements.engine.value;
        try {
          await refresh();
          editModal("intent");
          const newForm = $("#intent-editor");
          if ([...newForm.elements.target_id.options].some((o) => o.value === id)) {
            newForm.elements.target_id.value = id;
            newForm.elements.target_id.dispatchEvent(new Event("change"));
          }
          if ([...newForm.elements.engine.options].some((o) => o.value === engine)) {
            newForm.elements.engine.value = engine;
            newForm.elements.engine.dispatchEvent(new Event("change"));
          }
          newForm.elements.instruction.value = text;
        } catch (error) { formError(error.message); }
      };
    }
  } finally {
    busy = false;
    if (form.id === "challenge-runner") form.elements.comparison.disabled = false;
    commit.disabled = false;
    commit.textContent = label;
    if (form.id === "removal-editor" && dialog.open && form.isConnected) form.pointRemoval.paint();
  }
}
dialog.addEventListener("submit", submitModal);
dialog.addEventListener("input", e => {
  if (e.target.closest("form:not(#runner):not(#challenge-runner), #layout-draft, #layout-assets")) draftChanged = true;
});
window.addEventListener("beforeunload", event => {
  if (composerJobs.size || unsavedComposerKeys.size || (dialog.open && (busy || draftChanged))) {
    event.preventDefault();
    event.returnValue = true;
  }
});
dialog.addEventListener("cancel", (e) => {
  if (busy || !mayDiscardDraft()) e.preventDefault();
});
dialog.addEventListener("click", (e) => {
  if (e.target === dialog && !busy) {
    const b = dialog.getBoundingClientRect();
    if (
      (e.clientX < b.left ||
      e.clientX > b.right ||
      e.clientY < b.top ||
      e.clientY > b.bottom) && mayDiscardDraft()
    )
      dialog.close();
  }
});
document.addEventListener("input", (e) => {
  if (e.target.id === "case-search") {
    state.search = e.target.value;
    updateLibrary();
  }
});
document.addEventListener("click", async (e) => {
  const el = e.target.closest("button,a");
  if (!el || el.disabled) return;
  if (busy && dialog.contains(el)) return;
  const taskAction = el.dataset.act;
  if (["new-task", "task-upload", "task-generate", "task-video"].includes(taskAction)) {
    await beginTask(taskAction);
    return;
  }
  if (taskAction === "select-task") {
    const task = state.tasks.find(item => item.id === el.dataset.taskId);
    if (task) showWorkspaceSelection(task.id, task.latest_case_id);
    return;
  }
  if (taskAction === "task-version") {
    if (getTask()?.case_ids.includes(el.dataset.caseId)) selectCase(el.dataset.caseId);
    return;
  }
  if (el.dataset.intentExample) {
    if (!mayDiscardDraft()) return;
    selectCase(el.dataset.intentExample);
    editModal("intent");
    return;
  }
  if (el.dataset.editTab) {
    if (el.getAttribute("aria-pressed") === "true" || !mayDiscardDraft()) return;
    editModal(el.dataset.editTab);
    return;
  }
  if (el.dataset.case) {
    selectCase(el.dataset.case);
    return;
  }
  if (el.dataset.mode) {
    state.mode = el.dataset.mode === "compare" && state.mode === "compare" ? "after" : el.dataset.mode;
    rememberViewerChoice();
    bindViewer();
    return;
  }
  if (el.dataset.group) {
    state.group = el.dataset.group;
    render();
    return;
  }
  if (el.dataset.run) {
    await openRun(el.dataset.run);
    return;
  }
  if (el.dataset.drill) {
    state.predRun = state.run;
    state.boxes = true;
    selectCase(el.dataset.drill, true);
    if (!getPrediction(getCase()))
      toast("当前图片与运行快照不匹配，已隐藏历史预测。");
    state.mode = "after";
    bindViewer();
    return;
  }
  const act = el.dataset.act;
  if (!act) return;
  if (act === "human-review") {
    await humanReviewModal(getCase());
    return;
  }
  if (act === "api-settings") {
    if (!dialog.open || mayDiscardDraft()) openApiSettings();
    return;
  }
  if (act === "refine-removal" && canRefineRemoval(getCase())) {
    editModal("remove", true);
    return;
  }
  if (act === "challenge") {
    challengeModal();
    return;
  }
  if (act === "dismiss") {
    if (!busy && mayDiscardDraft()) dialog.close();
    return;
  }
  if (act === "edit") {
    editModal();
    return;
  }
  if (act === "remove" && hasRemovalEditor(state.config)) {
    editModal("remove");
    return;
  }
  if (act === "restore-insertion") {
    await restoreInsertion(getCase(), el);
    return;
  }
  if (act === "layout") {
    openLayoutEditor(getCase());
    return;
  }
  if (act === "inspect-object") {
    openObjectDiagnostics(getCase());
    return;
  }
  if (act === "recheck-case") {
    await recheckSavedCase(getCase());
    return;
  }
  if (act === "cs2-feedback") {
    const c=getCase(), pack=packId;
    el.disabled=true;
    el.textContent=FrameI18n.t("正在反馈修复…");
    try {
      const result=await post("/api/reviews/cs2-feedback",{case_id:c.id,after_sha256:c.after_sha256});
      if (packId!==pack || getCase()?.id!==c.id) return;
      const saved={...result.case,cs2_feedback_report:result.report};
      await refresh();
      if (packId!==pack || (getCase() && ![c.id,saved.id].includes(getCase().id))) return;
      state.cases=[...state.cases.filter(row=>row.id!==saved.id),saved];
      selectCase(saved.id);
      const panel=$("[data-cs2-audit]");
      if (panel) panel.open=true;
      toast(result.report.visual_decision==="pixels_adopted" ? "修复采用" : "保留原图");
    } finally {
      if (el.isConnected) {el.disabled=false;el.textContent=FrameI18n.t("诊断并修复");}
    }
    return;
  }
  if (act === "cs2-page-audit") {
    const c=getCase(), pack=packId;
    el.disabled=true;
    el.textContent=FrameI18n.t("同页型校对中…");
    try {
      const {report}=await post("/api/reviews/cs2-page",{case_id:c.id,after_sha256:c.after_sha256});
      if (packId===pack && getCase()?.id===c.id && report.image_sha256===c.after_sha256) {
        c.cs2_page_audit=report;
        delete c.cs2_page_audit_error;
        render();
        const panel=$("[data-cs2-audit]");
        if (panel) panel.open=true;
      }
    } finally {
      if (el.isConnected) {el.disabled=false;el.textContent=FrameI18n.t("核对页面与数字归属");}
    }
    return;
  }
  if (act === "annotate") {
    annotateModal();
    return;
  }
  if (act === "export-annotations") {
    exportModal();
    return;
  }
  if (act === "training-export" && state.config.training_export_available) {
    const origin = location.href;
    if (!state.catalogReady && !await ensureCatalog()) return toast(state.catalogError || "请重试。");
    if (origin !== location.href) return;
    trainingExportModal(state.route === "library" ? "pack" : "case");
    return;
  }
  if (act === "read-hud" || act === "bind-hud") {
    await readHud(act === "bind-hud");
    return;
  }
  if (act === "hud-glyphs" && state.config.hud_glyphs_available) {
    openHudGlyphs(getCase());
    return;
  }
  if (act === "export-hud") {
    const current = getCase();
    if (current && el.dataset.exportHud === current.id) {
      try { downloadFile(FrameExport.hudFile(current)); }
      catch (error) { toast(error.message); }
    }
    return;
  }
  if (act === "export-candidates") {
    const current = getCase();
    if (current && el.dataset.candidateCase === current.id) {
      try { downloadFile(FrameExport.candidateFile(current)); }
      catch (error) { toast(error.message); }
    }
    return;
  }
  if (act === "detect-people" || act === "refresh-people") {
    await detectPeople(act === "refresh-people");
    return;
  }
  if (act === "review-people") {
    annotateModal(true);
    return;
  }
  if (act === "game-memory") {
    if (!state.catalogReady && (state.activeId || initialQuery.has("case"))) await ensureCatalog();
    return openGameMemory(getCase());
  }
  if (act === "import-dataset") return importDatasetModal();
  if (act === "import") {
    importModal();
    return;
  }
  if (act === "import-screenshot") {
    await beginTask("task-upload");
    return;
  }
  if (act === "generate-scene" || act === "generate-with-reference") {
    await beginTask("task-generate", getCase(), act === "generate-with-reference");
    return;
  }
  if (act === "clear-filters") {
    state.search = "";
    state.group = "all";
    render();
    $("#case-search")?.focus();
    return;
  }
  if (act === "retry-history") {
    state.historyError = "";
    render();
    return;
  }
  if (act === "retry-catalog") {
    state.catalogError = "";
    state.catalogReady = false;
    await boot();
    return;
  }
  if (act === "retry-image") {
    bindViewer();
    return;
  }
  if (act === "run") {
    runModal();
    return;
  }
  if (act === "ocr-boxes") {
    state.ocr = !state.ocr;
    if (!state.ocr && frameLabelFocus?.layer === "ocr") frameLabelFocus = null;
    rememberViewerChoice();
    el.setAttribute("aria-pressed", String(state.ocr));
    renderOverlay();
    if (state.ocr && !getCase()?.textBoxes?.length) toast("此图暂无文字框");
    return;
  }
  if (act === "boxes") {
    state.boxes = !state.boxes;
    if (!state.boxes && frameLabelFocus?.layer === "player") frameLabelFocus = null;
    rememberViewerChoice();
    el.setAttribute("aria-pressed", String(state.boxes));
    const visible = renderOverlay();
    if (state.boxes && !visible)
      toast(FrameI18n.t((!state.predRun && getCase()?.targetNotice) || "此样本暂无可显示的目标框"));
    return;
  }
  if (act === "fullscreen") {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await $("#viewer").requestFullscreen();
    } catch {
      toast("当前浏览器不支持全屏查看");
    }
    return;
  }
  if (act === "retry") boot();
});
document.addEventListener("fullscreenchange", () => {
  const b = $("[data-act=fullscreen]");
  if (b) {
    const l = document.fullscreenElement ? "退出全屏" : "全屏查看";
    b.innerHTML = icon(document.fullscreenElement ? "shrink" : "expand");
    b.title = l;
    b.setAttribute("aria-label", l);
  }
});
window.addEventListener("hashchange", render);
window.addEventListener("popstate", () => {
  if (dialog.open) {
    if (busy || !mayDiscardDraft()) {
      history.pushState(null, "", dialog.dataset.origin);
      return;
    }
    dialog.close();
  }
  state.predRun = null;
  loadWorkspaceSelection(true);
  render();
});
document.addEventListener("click", e => {
  const menu = $(".research-nav[open]");
  if (menu && !menu.contains(e.target)) menu.open = false;
});
document.addEventListener("keydown", e => {
  const menu = $(".research-nav[open]");
  if (menu && e.key === "Escape") {
    menu.open = false;
    $("summary", menu).focus();
  }
});
async function boot() {
  const body = $("#page-body");
  const showSettings = consumeSettingsLink();
  $("#new-task").disabled = true;
  body.setAttribute("aria-busy", "true");
  body.innerHTML = '<div class="loading-panel" role="status">正在读取本地数据…</div>';
  try {
    await refresh({navigationOnly: true});
    $("#new-task").disabled = false;
    const layoutId = new URLSearchParams(location.search).get("layout");
    if (!showSettings && layoutId && state.route === "workspace" && await ensureCatalog()
        && new URLSearchParams(location.search).get("layout") === layoutId) openLayoutEditor(getCase(), layoutId);
  } catch (e) {
    $("#page-body").setAttribute("aria-busy", "false");
    $("#page-body").innerHTML =
      `<div class="empty">${h(e.message)}<br>${btn("重新连接", "retry", "secondary", "work")}</div>`;
  }
  if (showSettings && !dialog.open) openApiSettings(showSettings);
  else if (state.config?.windows_setup_available && !state.config.gemini_available && !dialog.open)
    await maybeOpenWindowsSetup();
}
boot();
