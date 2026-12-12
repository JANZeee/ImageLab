// Run with node --test tests/frontend/annotation-export.test.cjs from the checkout.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const {createHash, webcrypto} = require("node:crypto");
const {existsSync} = require("node:fs");
const path = require("node:path");
const {spawnSync} = require("node:child_process");
require("../../frontend/annotation-export.js");
const {build, classes, inspect} = globalThis.FrameExport;

test("candidate download retains the exact frame and excludes confirmed objects from mixed cases", async () => {
  const enemy = {id:"enemy_1", category:"opponent", source:"vlm_estimate", bbox_xyxy:[10, 7, 32, 40]};
  const saved = {id:"hud_1", category:"bar", source:"verified_bar_pixels", bbox_xyxy:[4, 3, 26, 6]};
  const c = {id:"edited", after_sha256:"a".repeat(64), width:80, height:50, objects:[enemy, saved],
    annotation_source:"mixed", has_object_reference:true, reference_object_ids:["hud_1"]};
  assert.equal(inspect(c).status, "unlabeled");
  assert.equal(FrameExport.isReferenceBox(c, enemy), false);
  assert.equal(FrameExport.isReferenceBox(c, saved), true);
  const file = FrameExport.candidateFile(c);
  assert.equal(file.filename, "edited-candidates.json");
  const data = JSON.parse(await file.blob.text());
  assert.deepEqual(data.objects,[enemy]);
  assert.equal(data.status, "unreviewed_candidates");
  assert.equal(data.frame, "after");
  assert.equal(data.image_sha256, c.after_sha256);
  assert.deepEqual(data.image_size, [80,50]);
  assert.equal(data.coordinate_system, "absolute_pixels_xyxy_half_open");
  assert.throws(() => FrameExport.candidateFile({...c, after_sha256:"stale"}));
  assert.throws(() => FrameExport.candidateFile({...c, objects:[saved]}));
  assert.throws(() => FrameExport.candidateFile({...c, objects:[{...enemy, bbox_xyxy:[10,7,81,40]}]}));
});

// The standard-library ZIP reader independently checks entry names, directories and CRCs.
// Pillow supplies the browser bitmap decoder for this Node test, including EXIF orientation.
const windows = process.platform === "win32";
const venv = path.resolve(__dirname, "../../.venv", windows ? "Scripts/python.exe" : "bin/python");
const python = existsSync(venv) ? venv : windows ? "python" : "python3";
function runPython(script, args = [], input) {
  const result = spawnSync(python, ["-c", script, ...args], {input});
  if (result.error) throw result.error;
  assert.equal(result.status, 0, result.stderr.toString());
  return result.stdout;
}
globalThis.crypto ??= webcrypto;
globalThis.createImageBitmap = async (blob, {imageOrientation}) => {
  assert.equal(imageOrientation, "from-image");
  const bytes = Buffer.from(await blob.arrayBuffer());
  const [width, height] = JSON.parse(runPython(`
import io, json, sys
from PIL import Image, ImageOps
im = Image.open(io.BytesIO(sys.stdin.buffer.read()))
im.load()
print(json.dumps(ImageOps.exif_transpose(im).size))
`, [], bytes));
  return {width, height, close() {}};
};

function makeImage(format = "PNG", orientation = 1) {
  return runPython(`
import io, sys
from PIL import Image
im = Image.new("RGB", (160, 90), (18, 59, 91))
exif = Image.Exif()
exif[274] = int(sys.argv[2])
out = io.BytesIO()
im.save(out, format=sys.argv[1], exif=exif)
sys.stdout.buffer.write(out.getvalue())
`, [format, String(orientation)]);
}
const bytes = makeImage();
const hash = b => createHash("sha256").update(b).digest("hex");
const image = new Blob([bytes], {type: "application/octet-stream"});
const objects = [
  {id: "player-1", category: "玩家", bbox_xyxy: [0, 1, 15, 90], attributes: {role: "pilot"}},
  {id: "badge-1", category: "badge", bbox_xyxy: [127, 0, 160, 19],
    owner_id: "player-1", attributes: {hp: 60}, bbox_source: "human_local"},
];
const sample = {
  fidelity_report_id: "19a8023a5ffa4bda80d92634226bba8d",
  id: "room", width: 160, height: 90, has_object_reference: true, objects,
  target_ids: ["badge-1"], annotation_source: "human_local", label_revision: "v1",
  source: "Scene author", license: "CC BY 4.0", attribution: "Author credit",
  before_sha256: "a".repeat(64), after_sha256: hash(bytes),
  layout_verification: {outside_changed_pixels: 0},
  object_repair: {action: "repair_annotation", steps_used: 1, changed_pixels: 0},
  removal: {model: "lama-onnx", removed_object_ids: ["former-player"]},
  generation_origin: {case_id: "game-scene", model: "scene-model", prompt: "Foggy road", image_sha256: "b".repeat(64)},
  people_detection: {objects: [{id: "candidate-1", category: "uncertain"}]},
};
const other = {...sample, id: "second", target_ids: [], objects: [{...objects[0], category: "animal"}]};
const pack = [sample, other];
const args = {caseRecord: sample, packCases: pack, packId: "public-scenes-01", image};

const hud = {
  case_id: sample.id, image_sha256: sample.after_sha256, image_size: [160, 90],
  schema_version: 1, source: "model_reading", provider: "gemini", model: "gemini-fixture",
  screen_type: "scoreboard", regions: [{id:"table", label:"Match standings", bbox_xyxy:[0, 0, 150, 75]}],
  fields: [
    {key: "round_timer", value: 75, unit: "s", raw_text: "1:15", status: "observed"},
    {key: "score_left", value: 0, raw_text: "0", status: "observed"},
    {key: "active_weapon", value: null, raw_text: "", status: "unreadable"},
    {key: "money", value: null, raw_text: "", status: "not_visible"},
    ...["Blue", "Red"].map((owner, i) => ({key: "division_badge", label: "Division badge", field_type: "component",
      region_id:"table", owner, value:true, status:"observed", raw_text:"", evidence_type:"icon",
      bbox_xyxy:[10, 12+i*20, 25, 25+i*20]})),
  ],
};

async function extract(format, overrides) {
  const {blob, filename} = await build({...args, format, ...overrides});
  assert.equal(blob.type, "application/zip");
  const entries = JSON.parse(runPython(`
import base64, io, json, sys, zipfile
with zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())) as z:
    assert z.testzip() is None
    assert not any(i.is_dir() or i.compress_type != zipfile.ZIP_STORED for i in z.infolist())
    names = z.namelist()
    assert len(set(names)) == len(names)
    print(json.dumps({name: base64.b64encode(z.read(name)).decode() for name in names}))
`, [], Buffer.from(await blob.arrayBuffer())));
  const files = Object.fromEntries(Object.entries(entries).map(([k, v]) => [k, Buffer.from(v, "base64")]));
  return {filename, files, manifest: JSON.parse(files["manifest.json"])};
}

test("YOLO geometry round-trips on a non-square image including the exclusive edges", async () => {
  const {filename, files, manifest} = await extract("yolo");
  assert.equal(filename, "room-yolo.zip");
  assert.deepEqual(files["images/room.png"], bytes);
  const names = files["classes.txt"].toString().trimEnd().split("\n");
  assert.deepEqual(names, ["animal", "badge", "玩家"]);
  const lines = files["labels/room.txt"].toString().trim().split("\n");
  assert.equal(lines.length, 2);
  lines.forEach((line, i) => {
    const [id, x, y, w, h] = line.split(" ").map(Number);
    assert.equal(names[id], objects[i].category);
    assert.deepEqual([(x-w/2)*160, (y-h/2)*90, (x+w/2)*160, (y+h/2)*90].map(Math.round),
      objects[i].bbox_xyxy);
  });
  assert.deepEqual(manifest.categories.map(c => [c.name, c.yolo_id]), names.map((n, i) => [n, i]));
});

test("COCO references actual filenames, pack-wide category IDs and pixel areas", async () => {
  const {files} = await extract("coco", {packCases: [...pack].reverse()});
  const data = JSON.parse(files["annotations/instances.json"]);
  const [img] = data.images;
  assert.deepEqual(files["images/" + img.file_name], bytes);
  assert.deepEqual([img.width, img.height], [160, 90]);
  assert.equal(data.licenses.find(l => l.id === img.license).name, sample.license);
  assert.deepEqual(data.categories.map(c => [c.name, c.id]), [["animal", 1], ["badge", 2], ["玩家", 3]]);
  assert.deepEqual(data.annotations.map(a => [a.image_id, a.category_id, a.bbox, a.area, a.iscrowd]),
    [[img.id, 3, [0, 1, 15, 89], 1335, 0], [img.id, 2, [127, 0, 33, 19], 627, 0]]);
  assert.deepEqual(data.annotations.map(a => a.framelab_id), objects.map(o => o.id));
  assert.equal(new Set(data.annotations.map(a => a.id)).size, objects.length);
});

test("native manifest preserves original IDs, attribute evidence, edit targets, rights and frame binding", async () => {
  const {manifest: m, files, filename} = await extract("framelab");
  assert.equal(m.application, "RAZERImageLab");
  assert.equal(filename, "room-razerimagelab.zip");
  assert.deepEqual(Object.keys(files).sort(), ["images/room.png", "manifest.json"]);
  assert.deepEqual(m.image, {width: 160, height: 90, file_name: "images/room.png", sha256: sample.after_sha256});
  assert.deepEqual(m.image_size, [160, 90]);
  assert.equal(m.image_orientation, "exif_display");
  assert.equal(m.coordinate_system, "absolute_pixels_xyxy_half_open");
  assert.equal(m.pack_id, args.packId);
  assert.equal(m.case_id, sample.id);
  assert.equal(m.frame, "after");
  assert.deepEqual(m.objects, objects);
  assert.deepEqual(m.target_ids, ["badge-1"]);
  assert.equal(m.provenance.license, sample.license);
  assert.equal(m.provenance.attribution, sample.attribution);
  assert.equal(m.provenance.annotation_source, "human_local");
  assert.equal(m.provenance.label_revision, "v1");
  assert.equal(m.provenance.before_sha256, sample.before_sha256);
  assert.deepEqual(m.provenance.layout_verification, sample.layout_verification);
  assert.deepEqual(m.provenance.object_repair, sample.object_repair);
  assert.deepEqual(m.provenance.removal, sample.removal);
  assert.deepEqual(m.provenance.generation_origin, sample.generation_origin);
  assert.equal(m.provenance.fidelity_report_id, sample.fidelity_report_id);
  assert.ok(!JSON.stringify(m).includes("candidate-1"));
});

test("a confirmed empty frame exports empty labels; an unknown or candidate-only frame cannot export", async () => {
  const empty = {...sample, objects: [], target_ids: []};
  assert.equal(inspect(empty).status, "empty");
  const {files, manifest} = await extract("yolo", {caseRecord: empty});
  assert.equal(files["labels/room.txt"].length, 0);
  assert.equal(manifest.reference_status, "empty");
  const coco = await extract("coco", {caseRecord: empty});
  assert.deepEqual(JSON.parse(coco.files["annotations/instances.json"]).annotations, []);
  for (const unknown of [
    {...empty, has_object_reference: false},
    {...sample, has_object_reference: undefined},
    {...sample, annotation_source: "vlm_estimate"},
    {...sample, objects: [{...objects[0], source: "model_detection"}], target_ids: []},
    {...sample, annotation_source: "deterministic_pixels", objects: [
      objects[0], {...objects[1], source: "vlm_estimate"},
    ]},
  ]) {
    assert.equal(inspect(unknown).status, "unlabeled");
    assert.deepEqual(classes([other, unknown]), ["animal"]);
    await assert.rejects(build({...args, format: "yolo", caseRecord: unknown}));
  }
});

test("invalid identities, references, geometry and names are rejected before packaging", async () => {
  for (const patch of [
    {id: "../other"}, {id: "a\\b"}, {id: "A:tmp"}, {width: 0}, {height: 1.1},
    {objects: null}, {objects: [objects[0], objects[0]]},
    {objects: [{...objects[0], id: ""}]}, {objects: [{...objects[0], category: "x\ny"}]},
    {objects: [{...objects[0], bbox_xyxy: [0, 0, 161, 90]}]},
    {objects: [{...objects[0], bbox_xyxy: [3, 3, 3, 6]}]},
    {objects: [{...objects[0], bbox_xyxy: [0, 0, 1.2, 6]}]},
    {objects: [{...objects[0], owner_id: "missing"}]}, {target_ids: ["missing"]},
    {target_ids: ["badge-1", "badge-1"]},
  ]) {
    const record = {...sample, target_ids: [], ...patch};
    assert.equal(inspect(record).status, "invalid");
    await assert.rejects(build({...args, caseRecord: record, format: "coco"}));
  }
  const result = await extract("yolo", {caseRecord: {...sample, id: "CON"}});
  assert.ok(result.files["images/frame-CON.png"]);
  assert.ok(result.files["labels/frame-CON.txt"]);
  assert.equal(result.manifest.case_id, "CON");
});

test("checks actual file format, oriented dimensions and SHA-256 before exporting", async () => {
  for (const [format, ext, rotate] of [["WEBP", "webp", 1], ["JPEG", "jpg", 6]]) {
    const raw = makeImage(format, rotate);
    const row = {...sample, objects: [], target_ids: [], width: rotate === 6 ? 90 : 160,
      height: rotate === 6 ? 160 : 90, after_sha256: hash(raw)};
    const {files} = await extract("framelab", {caseRecord: row, image: new Blob([raw])});
    assert.deepEqual(files["images/room." + ext], raw);
  }
  await assert.rejects(build({...args, format: "yolo", caseRecord: {...sample, width: 200}}), /尺寸与标注/);
  await assert.rejects(build({...args, format: "yolo", caseRecord: {...sample, after_sha256: "0".repeat(64)}}), /摘要与样本/);
  await assert.rejects(build({...args, format: "yolo", image: new Blob(["<html>"]) }), /PNG、JPEG 或 WebP/);
  await assert.rejects(build({...args, format: "yolo", packCases: []}), /数据包类别表/);
});

test("HUD values export without boxes and accompany existing object formats without becoming classes", async () => {
  const labeled = {...sample, hud_readings: hud};
  const unboxed = {...labeled, has_object_reference: false, objects: [], target_ids: []};
  const file = FrameExport.hudFile(unboxed);
  assert.equal(file.filename, "room-hud.json");
  assert.equal(file.blob.type, "application/json");
  assert.deepEqual(JSON.parse(await file.blob.text()), hud);
  await assert.rejects(build({...args, format: "yolo", caseRecord: unboxed}));
  for (const format of ["yolo", "coco", "framelab"]) {
    const {manifest, files} = await extract(format, {caseRecord: labeled});
    assert.equal(manifest.hud_readings_file, "annotations/hud.json");
    assert.deepEqual(JSON.parse(files[manifest.hud_readings_file]), hud);
    assert.deepEqual(manifest.categories.map(c => c.name), classes(pack));
  }
  for (const invalid of [
    {...hud, case_id: "another"}, {...hud, image_sha256: "0".repeat(64)},
    {...hud, image_size: [90, 160]}, {...hud, fields: [{key: "money", value: 0, status: "not_visible"}]},
  ]) {
    assert.throws(() => FrameExport.hudFile({...sample, hud_readings: invalid}));
  }
});
