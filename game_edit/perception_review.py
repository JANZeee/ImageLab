"""Check a bounded set of instance proposals against the selected RGB and its crops."""

import json

from PIL import ImageDraw

from . import gemini
from .catalog import digest
from .hud_reader import _image_part
from .model_policy import gemini_key, vision_model
from .workflow import write_json

LIMIT = 8
STATES = ["supported", "contradicted", "uncertain"]
_RULE = """Review object presence at the specified box, judging the actual pixels. The first image
is full-frame context. Each numbered proposal has a crop, with a magenta box identifying its target.
Decide if a distinct object of the proposed class is visibly inside that box. A nearby object,
reflection, texture or avatar one might expect inside a car is insufficient. Use supported only
with visually recognizable features, contradicted for a clearly different object or surface and
uncertain for unreadable or ambiguous pixels. Give a short, concrete visual observation for each.
The rectangles are proposals, not ground truth. Do not judge whether the mask boundary is exact."""
_ROW = {"type":"object", "properties":{"id":{"type":"integer"},
        "status":{"type":"string","enum":STATES}, "evidence":{"type":"string"}},
        "required":["id","status","evidence"]}


def review(frame, objects, sha, folder):
    model = vision_model("recheck")
    result = {"scope":"class_and_presence_in_box", "model":model, "budget":LIMIT, "rows":[]}
    if not objects:
        return {**result, "status":"no_candidates"}
    key = gemini_key()
    if not key:
        return {**result, "status":"unavailable"}
    chosen = sorted(objects, key=lambda o: (-o["area"], o["instance_id"]))[:LIMIT]
    signature = digest(json.dumps([sha, model, _RULE, chosen], sort_keys=True).encode())
    path = folder / ("instance-review-" + signature + ".json")
    if path.is_file():
        return json.loads(path.read_bytes())
    parts = [{"type":"text","text":_RULE}, _image_part(frame.copy(), (768,512))]
    for obj in chosen:
        l,t,r,b = obj["bbox_xyxy"]
        pad = max(14, round(max(r-l,b-t)*.4))
        x,y = max(0,l-pad),max(0,t-pad)
        crop = frame.crop((x,y,min(frame.width,r+pad),min(frame.height,b+pad)))
        ImageDraw.Draw(crop).rectangle((l-x-1,t-y-1,r-x,b-y), outline="#ff00d0", width=1)
        parts.extend([{"type":"text","text":f"ID {obj['instance_id']}, category {obj['category']}."},
                      _image_part(crop, (448,384), magnify=True)])
    blocks = gemini.interact(api_key=key, model=model, parts=parts, response_format={"type":"text",
        "mime_type":"application/json", "schema":{"type":"object", "properties":{
        "rows":{"type":"array","items":_ROW}}, "required":["rows"]}})
    rows = json.loads("".join(b["text"] for b in blocks if b["type"]=="text"))["rows"]
    if (not isinstance(rows,list) or len(rows)!=len(chosen)
            or any(type(r.get("id")) is not int or r.get("status") not in STATES
                   or not isinstance(r.get("evidence"),str) or not r["evidence"].strip() for r in rows)
            or {r["id"] for r in rows}!={o["instance_id"] for o in chosen}):
        raise ValueError("实例复查返回的 ID 或状态无效。")
    result.update(status="reviewed", rows=rows)
    write_json(path,result)
    return result
