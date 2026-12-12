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
