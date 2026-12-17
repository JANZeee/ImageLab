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
