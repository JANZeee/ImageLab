"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const ui = vm.createContext({});
vm.runInContext(readFileSync(join(__dirname, "../../frontend/point-removal.js"), "utf8"), ui);
vm.runInContext(readFileSync(join(__dirname, "../../frontend/removal.js"), "utf8"), ui);
const PointMask = vm.runInContext("PointRemovalMask", ui);

test("a reversible insertion restores its saved source once and links the resulting case to its history", async () => {
  const c = {id: "insert", restore_target_id: "rider", after_sha256: "edited", label_revision: "v1"};
  const saved = {id: "removed", removal: {}, parent_case_id: c.id, generation_origin: {case_id: "generated"}};
  const calls = [];
  let finish;
  const button = {};
  ui.state = {activeId: c.id, route: "workspace", cases: [c, {id: "generated"}]};
  Object.assign(ui, {
    post: (path, body) => { calls.push({path, body}); return new Promise(resolve => {finish = resolve;}); },
    selectCase: id => {ui.state.activeId = id;}, toast: () => {}, render: () => {}, h: String, icon: () => "",
  });
  const ongoing = ui.restoreInsertion(c, button);
  assert.equal(button.disabled, true);
  await ui.restoreInsertion(c, button);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, "/api/edits/remove");
  assert.deepEqual({...calls[0].body}, {provider: "restore_source", frame: "after", case_id: "insert",
    target_id: "rider", after_sha256: "edited", annotation_revision: "v1"});
  finish({case: saved});
  await ongoing;
  assert.equal(ui.state.activeId, "removed");
  assert.equal(button.disabled, false);
  assert.match(ui.removalSourceLinks(saved), /data-case="insert"/);
  assert.match(ui.removalSourceLinks(saved), /data-case="generated"/);
  assert.equal((ui.removalSourceLinks({...saved, parent_case_id: "generated"}).match(/data-case=/g) || []).length, 1);
});

test("the removal tool submits Gemini and ignores stale provider controls", async () => {
  assert.equal(ui.hasRemovalEditor({openai_removal_available: true, local_inpaint_model: "legacy"}), false);
  assert.equal(ui.hasRemovalEditor({gemini_removal_available: false}), true);
  const form = {dataset: {caseId: "scene", afterSha256: "base"}, elements: {
    frame: {value: "after"}, provider: {value: "openai"}, region: {value: "id:actor"},
    padding_px: {valueAsNumber: 3}
  }};
  let posted;
  ui.postModelEdit = async (node, path, payload) => { posted = {node, path, payload}; return "saved"; };
  assert.equal(await ui.submitRemovalEditor(form), "saved");
  assert.equal(posted.node, form);
  assert.equal(posted.path, "/api/edits/remove");
  assert.deepEqual({...posted.payload}, {frame: "after", provider: "gemini", case_id: "scene",
    after_sha256: "base", annotation_revision: null, padding_px: 3, target_id: "actor"});
  form.elements.instruction = {value: "  Remove the right player, retain the team marker.  "};
  form.elements.context_mode = {value: "local"};
  await ui.submitRemovalEditor(form);
  assert.equal(posted.payload.context_mode, "local");
  assert.equal(posted.payload.instruction, "Remove the right player, retain the team marker.");
  form.dataset = {caseId: "saved-edit", beforeSha256: "input", reuseDraw: "true", featherPx: "2"};
  form.elements.frame.value = "before";
  form.elements.context_mode.value = "full";
  form.elements.region.value = "point";
  form.elements.match_boundary = {checked: false};
  form.pointRemoval = {payload: () => ({mask_image: "refined mask"})};
  await ui.submitRemovalEditor(form);
  assert.equal(posted.payload.reuse_draw, true);
  assert.equal(posted.payload.before_sha256, "input");
  assert.equal(posted.payload.mask_image, "refined mask");
  assert.equal(posted.payload.feather_px, 2);
  assert.equal(posted.payload.boundary_color_mode, "model");
});

test("the preview expands disjoint mask pixels up to the image boundary", () => {
  const width = 8, height = 5;
  const pixels = [[0, 0], [1, 0], [2, 1], [7, 4]];
  const mask = new Uint8Array(width * height);
  for (const [x, y] of pixels) mask[y * width + x] = 1;
  let painted;
  const canvas = {width, height, getContext: () => ({
    createImageData: () => ({data: new Uint8ClampedArray(mask.length * 4)}),
    putImageData: image => { painted = image.data; },
  })};
  for (const padding of [0, 1, 2, 8, 32]) {
    ui.paintRemovalMask(canvas, mask, padding);
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        const included = pixels.some(([a, b]) => Math.max(Math.abs(a - x), Math.abs(b - y)) <= padding);
        assert.equal(painted[(y * width + x) * 4 + 3] > 0, included);
      }
    }
  }
});

test("a saved selection includes distant owned objects and their descendants", () => {
  const objects = [
    {id: "badge", owner_id: "hud", bbox_xyxy: [85, 10, 96, 12]},
    {id: "hud", owner_id: "player-1", bbox_xyxy: [80, 16, 96, 22]},
    {id: "player-1", bbox_xyxy: [10, 30, 30, 75]},
    {id: "player-2", bbox_xyxy: [45, 32, 65, 75]},
  ];
  assert.deepEqual(ui.removalOwnedBoxes(objects, "player-1"), objects.slice(0, 3).map(o => o.bbox_xyxy));
});

test("clicks map the rendered image rectangle to source pixels after scaling and scrolling", () => {
  const image = {getBoundingClientRect: () => ({left: 22, top: -57, width: 300, height: 150})};
  const at = (clientX, clientY) => Array.from(ui.removalPixelAt({clientX, clientY}, image, 1200, 600));
  assert.deepEqual(at(22, -57), [0, 0]);
  assert.deepEqual(at(126.4, 42), [417, 396]);
  assert.deepEqual(at(322, 93), [1199, 599]);
});

test("source-pixel strokes undo cleanly across shadow toggles and cannot alter the model mask", () => {
  const subject = Uint8Array.from([1,1,0,0,0,0,0,0]);
  const shadow = Uint8Array.from([0,1,1,0,0,0,0,0]);
  const mask = new PointMask(4, 2, subject, shadow);
  assert.deepEqual([...mask.pixels], [1,1,2,0,0,0,0,0]);
  mask.startStroke("erase", 1, [1,0]);
  mask.startStroke("add", 1, [0,1]);
  mask.extendStroke([3,1]);
  assert.deepEqual([...mask.pixels], [1,0,2,0,1,1,1,1]);
  assert.equal(mask.count, 6);
  mask.includeShadow = false;
  mask.rebuild();
  assert.deepEqual([...mask.pixels], [1,0,0,0,1,1,1,1]);
  assert.equal(mask.count, 5);
  mask.strokes.pop();
  mask.rebuild();
  assert.deepEqual([...mask.pixels], [1,0,0,0,0,0,0,0]);
  mask.strokes.length = 0;
  mask.includeShadow = true;
  mask.rebuild();
  assert.deepEqual([...mask.pixels], [1,1,2,0,0,0,0,0]);
  assert.deepEqual([...subject], [1,1,0,0,0,0,0,0]);
});

test("partial brush repaints match full overlays including person, shadow and padding", () => {
  const width = 25, height = 19;
  const subject = new Uint8Array(width*height), shadow = new Uint8Array(width*height);
  subject[9*width+14] = 1;
  shadow[11*width+1] = 1;
  const canvas = () => {
    const pixels = new Uint8ClampedArray(width*height*4);
    return {width, height, pixels, getContext: () => ({
      createImageData: (w,h) => ({width:w, height:h, data:new Uint8ClampedArray(w*h*4)}),
      putImageData: (image, left, top) => {
        for (let i = 0; i < image.height; i++) pixels.set(
          image.data.subarray(i*image.width*4, (i+1)*image.width*4), ((top+i)*width+left)*4);
      }
    })};
  };
  for (const padding of [0, 1, 4, 32]) {
    const incremental = canvas(), full = canvas(), mask = new PointMask(width, height, subject, shadow);
    ui.paintRemovalMask(incremental, mask.pixels, padding, true);
    const pixel = (p,x,y) => Array.from(p.slice((y*width+x)*4, (y*width+x+1)*4));
    assert.notDeepEqual(pixel(incremental.pixels,14,9), pixel(incremental.pixels,1,11));
    if (padding) assert.equal(pixel(incremental.pixels,15,9)[0], 224);
    for (const [tool, size, p] of [["add",3,[12,7]], ["erase",3,[0,10]], ["add",5,[24,18]]]) {
      const dirty = mask.startStroke(tool, size, p);
      ui.paintRemovalMask(incremental, mask.pixels, padding, true, dirty);
      ui.paintRemovalMask(full, mask.pixels, padding, true);
      assert.deepEqual(incremental.pixels, full.pixels);
    }
  }
});

test("replacing a source or clicking again discards delayed proposals before enabling confirmation", async () => {
  const requests = [], errors = [], reload = {hidden: true};
  const env = vm.createContext({
    dialog: {open: true}, $: () => reload, formError: message => errors.push(message),
    removalSourcePayload: () => ({frame:"before", before_sha256:"original"}),
    post: (path, body) => new Promise(resolve => requests.push({path, body, resolve})),
  });
  vm.runInContext(readFileSync(join(__dirname, "../../frontend/point-removal.js"), "utf8"), env);
  vm.runInContext("readRemovalPixels = async () => Uint8Array.from([0,1,0,0])", env);
  const editor = vm.runInContext("Object.create(PointRemovalEditor.prototype)", env);
  editor.version = 0;
  editor.getPicture = () => ({naturalWidth:2, naturalHeight:2});
  editor.paint = () => {};
  const padding = {value:0};
  editor.form = {isConnected:true, elements:{padding_px:padding}};
  const reply = (index, id) => {
    const request = requests[index];
    assert.equal(request.path, "/api/edits/remove/propose");
    request.resolve({proposal: {point_xy:request.body.point_xy, proposal_id:id, source_sha256:"original",
      subject_mask:"data:image/png;base64,mocked", shadow_status:"none", recommended_padding_px:5}});
  };
  const first = editor.propose([1,0]);
  editor.reset(); // A new frame or upload.
  reply(0, "old-frame"); await first;
  assert.equal(editor.mask, null);
  const slow = editor.propose([0,0]), latest = editor.propose([1,0]);
  reply(2, "latest"); await latest;
  assert.equal(editor.proposal.proposal_id, "latest");
  assert.equal(padding.value, 5);
  assert.equal(editor.mask.includeShadow, false);
  reply(1, "old-click"); await slow;
  assert.equal(editor.proposal.proposal_id, "latest");
  editor.userPadding = padding.value = 2;
  const replacement = editor.propose([1,0]);
  assert.equal(editor.mask, null);
  reply(3, "fresh"); await replacement;
  assert.equal(padding.value, 2);
  assert.ok(errors.every(message => message === ""));
});

test("a failed Gemini preview can be brushed and submitted as a manual mask", async () => {
  const errors = [];
  const env = vm.createContext({
    state: {config: {point_removal_available: true}}, dialog: {open: true},
    formError: msg => errors.push(msg), removalSourcePayload: () => ({frame: "before"}),
    post: async () => { throw new Error("segmentation unavailable"); },
  });
  vm.runInContext(readFileSync(join(__dirname, "../../frontend/point-removal.js"), "utf8"), env);
  const editor = vm.runInContext("Object.create(PointRemovalEditor.prototype)", env);
  const bounds = {left: 0, top: 0, width: 32, height: 24};
  editor.version = 0;
  editor.form = {isConnected: true, elements: {brush_size: {value: 1}}};
  editor.getPicture = () => ({naturalWidth: 32, naturalHeight: 24, getBoundingClientRect: () => bounds});
  editor.overlay = {setPointerCapture() {}};
  editor.updateStroke = editor.paint = () => {};
  await editor.propose([2, 3]);
  assert.deepEqual(errors, ["", "segmentation unavailable"]);
  assert.equal(editor.tool, "add");
  editor.pointerDown({clientX: 2, clientY: 3, pointerId: 1});
  assert.equal(editor.mask.count, 1);
  editor.mask.png = () => "data:image/png;base64,manual";
  assert.deepEqual({...editor.payload()}, {mask_image: "data:image/png;base64,manual"});
});
