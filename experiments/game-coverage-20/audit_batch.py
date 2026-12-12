"""Read every workbench export back and compile a batch delivery."""
import argparse
import html
import json
import re
import sys
from collections import Counter
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZIP_STORED, ZipFile

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from game_edit import perception
from game_edit.catalog import digest
from game_edit.perception_pages import valid_box
from game_edit.workflow import publish_path, write_json

STAGES = ("generated", "edited")
MAPS = {"depth":"depth.npy", "semantic":"semantic.png", "instances":"instances.png"}


def load(path):
    return json.loads(path.read_bytes())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def normalized(text):
    return re.sub(r"\s+", "", str(text)).casefold().replace(",", "").replace("–", "-")


def same_value(left, right):
    if left is None or right is None:
        return False
    a,b=normalized(left),normalized(right)
    units=("km/h","mph","meters","metres","m","gold","coins","fps","kt","cr")
    return bool(a and b) and (a==b or any(a==b+unit or b==a+unit for unit in units))


def matched_labels(visual,labels):
    if visual.get("status")!="visible":
        return []
    l,t,r,b=visual["bbox_xyxy"]
    area=(r-l)*(b-t)
    matches=[]
    for label in labels:
        if not label.get("bbox_xyxy") or not same_value(visual["text"],label["raw_text"]):
            continue
        x,y,right,bottom=label["bbox_xyxy"]
        intersection=max(0,min(r,right)-max(l,x))*max(0,min(b,bottom)-max(t,y))
        if intersection >= .35 * min(area,(right-x)*(bottom-y)):
            matches.append(label)
    return matches


def read_exports(folder, stage, expected, unchanged):
    case = load(folder / f"{stage}-case.json")
    frame = (folder / f"{stage}.png").read_bytes()
    sha = digest(frame)
    stem = f"{stage}-"
    result = {"case_id":case["id"], "image_sha256":sha, "expected":expected, "unchanged":unchanged,
              "case_review":case.get("semantic_review", {}).get("status"),
              "generation_or_edit_model":(case.get("generation") or {}).get("model") or case.get("source"),
              "parent_case_id": case.get("parent_case_id"), "has_rgb":True}
    bundle = folder / f"{stage}.zip"
    if not bundle.exists():
        result["readback"] = "missing"
        return result
    with ZipFile(bundle) as outer:
        manifest = json.loads(outer.read("manifest.json"))
        w,h = manifest["image_size"]
        require(manifest["case_id"] == case["id"] and manifest["image_sha256"] == case["after_sha256"] == sha,
                "The outer ZIP is bound to the wrong case or image.")
        require(outer.read("image.png") == frame, "Outer ZIP RGB differs from downloaded RGB.")
        with Image.open(BytesIO(frame)) as image:
            require(image.size == (w,h), "Outer manifest size differs from RGB.")
            thumb=image.copy()
            thumb.thumbnail((540,344))
            thumb.convert("RGB").save(folder / (stem+"thumbnail.jpg"),quality=88)
        ocr = json.loads(outer.read("ocr.json"))
        players = json.loads(outer.read("players.json"))
        if hud_report := ocr.get("hud"):
            require((hud_report.get("case_id"),hud_report.get("image_sha256"),hud_report.get("image_size")) ==
                    (case["id"],sha,[w,h]), "OCR HUD result identity or dimensions differ from RGB.")
        if players.get("objects") or players.get("coverage"):
            require((players["case_id"], players["image_sha256"]) == (case["id"], sha), "Player result identity mismatch.")
        for name, rows in (("OCR",ocr.get("words",[])),("HUD",ocr.get("verified_hud_numbers",[])),
                           ("Player",players.get("objects",[]))):
            require(all(valid_box(row.get("bbox_xyxy"),w,h) for row in rows),f"An exported {name} box is outside the image.")
        words=[row["text"] for row in ocr.get("words",[])]
        hud=[{k:row.get(k) for k in ("key","label","raw_text","value","owner","visible_owner","bbox_xyxy")}
             for row in ocr.get("verified_hud_numbers",[])]
        observed=[{k:row.get(k) for k in ("key","label","raw_text","value","owner","bbox_xyxy")}
                  for row in (ocr.get("hud") or {}).get("fields",[]) if row.get("status")=="observed"]
        require(all(r["bbox_xyxy"] is None or valid_box(r["bbox_xyxy"],w,h) for r in observed),
                "An observed HUD location is outside its RGB.")
        supported=[row for row in players.get("objects",[]) if row.get("status")=="supported"]
        yolo="yolo/labels/image.txt"
        require((yolo in outer.namelist()) == manifest["yolo_available"], "YOLO presence differs from manifest.")
        if yolo in outer.namelist():
            require(outer.read("yolo/classes.txt").decode().splitlines() == ["player"],"Unexpected YOLO classes.")
            yolo_rows=outer.read(yolo).decode().splitlines()
            require(len(yolo_rows)==len(supported)==manifest["yolo_player_count"],"YOLO count mismatch.")
            for line,row in zip(yolo_rows,supported,strict=True):
                label,*values=line.split()
                l,t,r,b=row["bbox_xyxy"]
                expected_values=((l+r)/(2*w),(t+b)/(2*h),(r-l)/w,(b-t)/h)
                require(label=="0" and len(values)==4 and np.allclose([float(x) for x in values],expected_values,rtol=0,atol=1e-8),
                        "YOLO values differ from supported player box.")
        values=[r["raw_text"] for r in hud+observed if r.get("raw_text")]
        def appears(value):
            if value is None:
                return None
            target=normalized(value)
            return any(same_value(value,v) for v in values+words) or any(
                target==normalized(" ".join(words[i:i+n])) for n in (2,3,4) for i in range(len(words)-n+1))
        result.update(annotation_status=manifest["status"], annotation_errors=manifest["errors"], image_size=[w,h],
                      ocr_words=words, unresolved_ocr=len(ocr.get("unresolved_words",[])), verified_hud=hud, observed_hud=observed,
                      expected_seen_in_labels=appears(expected), unchanged_seen_in_labels=appears(unchanged),
                      player_coverage=players.get("coverage"), supported_players=supported, yolo_available=yolo in outer.namelist(),
                      annotation_zip_sha256=digest(bundle.read_bytes()), perception_status=manifest["perception_status"])
        visual_path=folder/"visual-read.json"
        if visual_path.is_file():
            receipt=load(visual_path)
            position=STAGES.index(stage)
            require(receipt["image_sha256s"][position]==sha,"Visual reading was not made on this RGB.")
            visual=receipt.get("reads",{}).get(stage)
            if visual:
                labels=[{**r,"kind":"verified_hud"} for r in hud]+[{**r,"kind":"observed_hud"} for r in observed]
                labels += [{"raw_text":r["text"],"bbox_xyxy":r["bbox_xyxy"],"kind":"ocr"} for r in ocr.get("words",[])]
                result.update(visual_read=visual, expected_visible=(same_value(expected,visual["text"])
                              if visual["status"]=="visible" else None), matching_labels=matched_labels(visual,labels))
        if "perception.zip" not in outer.namelist():
            result["readback"] = "perception_missing"
            return result
        with ZipFile(BytesIO(outer.read("perception.zip"))) as dense:
            dm=json.loads(dense.read("manifest.json"))
            require(dm["case_id"] == case["id"] and dm["after_sha256"]==sha,"Perception ZIP binding differs from RGB.")
            with TemporaryDirectory() as temporary:
                perception.import_frame(dense,dm,Path(temporary))
            labels=json.loads(dense.read("labels.json"))
            result.update(readback="passed", perception_errors=dm["errors"], page_plan=dm.get("page_plan"),
                          semantic_classes=[r["name"] for r in labels["semantic_classes"].values()],
                          instance_classes=[r["category"] for r in labels["instances"]], modalities={})
            for key,name in MAPS.items():
                info=dict(dm.get("modalities",{}).get(key,{}))
                if name in dense.namelist():
                    info["file"]=name
                    raw=dense.read(name)
                    if key=="depth":
                        values=np.load(BytesIO(raw),allow_pickle=False)
                        info["finite_pixels"]=int(np.isfinite(values).sum())
                    else:
                        with Image.open(BytesIO(raw)) as mask:
                            info["nonzero_pixels"]=int(np.count_nonzero(np.asarray(mask)))
                    info.setdefault("status","available")
                    with Image.open(BytesIO(dense.read(key+"-preview.png"))) as preview:
                        preview.thumbnail((365,210))
                        preview.convert("RGB").save(folder/(stem+key+".jpg"),quality=85)
                else:
                    info.setdefault("status","missing")
                result["modalities"][key]=info
    return result


def gallery(folder, report):
    rows=[]
    for row in report["games"]:
        cards=[]
        game=row["id"]
        for stage in STAGES:
            item=row["frames"][stage]
            rel=f"games/{game}/{stage}"
            previews = [(key,f"{rel}-{key}.jpg") for key in MAPS if (folder/f"{rel}-{key}.jpg").is_file()]
            picture=f'<a href="{rel}.png"><img src="{rel}-thumbnail.jpg" alt="{stage} RGB" loading="lazy"></a>' if (folder/f"{rel}-thumbnail.jpg").is_file() else ""
            if not picture and (folder/f"{rel}.png").is_file():
                picture=f'<a href="{rel}.png"><img src="{rel}.png" alt="{stage} RGB" loading="lazy"></a>'
            maps="".join(f'<figure><a href="{link}"><img src="{link}" alt="{kind}" loading="lazy"></a><figcaption>{kind}</figcaption></figure>' for kind,link in previews)
            fields=" · ".join(f"{x['key']} = {x['raw_text']}" for x in item.get("verified_hud",[]))
            words=" · ".join(item.get("ocr_words",[]))
            visual=item.get("visual_read",{})
            finding=(f"Target {item.get('expected','')} · visual reading {visual.get('text') or visual.get('status') or 'unavailable'}"
                     f" · {len(item.get('matching_labels',[]))} localized label matches · export {item['readback']}")
            downloadable=f'<a href="{rel}.zip">Frame export</a>' if (folder/f"{rel}.zip").is_file() else ""
            cards.append(f'<div><h3>{stage.title()}</h3>{picture}<div class="maps">{maps}</div><p>{html.escape(finding)}</p>{downloadable}'
                         f'<details><summary>HUD and OCR</summary><p>{html.escape(fields)}</p><p>{html.escape(words)}</p></details></div>')
        detail=html.escape(row["generation_prompt"]+"\n\n"+row["edit_prompt"])
        rows.append(f'<section><h2>{html.escape(row["game"])}</h2><div class="pair">{"".join(cards)}</div>'
                    f'<details><summary>Paired prompts</summary><pre>{detail}</pre></details></section>')
    s=report["summary"]
    top=f'{s["planned"]} games · {s["generated"]} generated · {s["edited"]} edited · {s["passed"]} validated exports'
    (folder/"index.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>Game Coverage</title><style>'
        'body{background:#101518;color:#e8eef1;font:16px system-ui;margin:32px auto;max-width:1260px;padding:0 20px}'
        'a{color:#90e8ff}section{border-top:1px solid #434f56;padding:10px 0 24px}.pair,.maps{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}'
        '.maps{grid-template-columns:repeat(3,minmax(0,1fr));margin-top:10px}img{width:100%;border-radius:6px}figure{margin:0}pre{white-space:pre-wrap}'
        '@media(max-width:650px){.pair{grid-template-columns:1fr}}</style>'
        f'<h1>20-game Harness run</h1><p>{top}</p><p><a href="audit.json">Audit JSON</a> · <a href="dataset.zip">Batch ZIP</a></p>'
        +"".join(rows),encoding="utf-8")


def contact_sheet(folder, records):
    width,height,columns=264,184,4
    rows=(len(records)+columns-1)//columns
    sheet=Image.new("RGB",(width*columns,height*rows+50),"#11191e")
    draw=ImageDraw.Draw(sheet)
    draw.text((14,12),"Gameplay generation and HUD edits",font=ImageFont.load_default(size=19),fill="white")
    title=ImageFont.load_default(size=13)
    detail=ImageFont.load_default(size=11)
    for index,row in enumerate(records):
        x=index%columns*width+8
        y=index//columns*height+52
        draw.text((x,y),row["game"],font=title,fill="white")
        for offset,stage in enumerate(STAGES):
            at=x+offset*128
            record=row["frames"][stage]
            path=folder/"games"/row["id"]/(stage+".png")
            draw.text((at,y+24),stage.title(),font=detail,fill="#a2bbc9")
            if path.is_file():
                with Image.open(path) as image:
                    image.thumbnail((122,91))
                    sheet.paste(image.convert("RGB"),(at,y+43))
            if visual:=record.get("visual_read"):
                value=visual.get("text") or visual["status"]
                draw.text((at,y+137),value[:24],font=detail,fill="#ace3c2" if record.get("expected_visible") else "#ffd499")
        draw.line((x,y+169,x+247,y+169),fill="#34454d")
    sheet.save(folder/"overview.jpg",quality=91)


def audit_batch(folder):
    plan=load(folder/"prompts.json")
    records=[]
    rollup=Counter()
    modalities={key:Counter() for key in MAPS}
    for row in plan:
        source=folder/"games"/row["id"]
        entry={k:row[k] for k in ("id","game","target","generation_prompt","edit_prompt")}
        entry["frames"]={}
        for stage,expected in zip(STAGES,(row["before"],row["after"])):
            try:
                result=read_exports(source,stage,expected,row["unchanged"])
                if stage=="edited":
                    parent=entry["frames"]["generated"]
                    case=load(source/"edited-case.json")
                    require(result["parent_case_id"]==parent.get("case_id") and
                            case["before_sha256"]==parent.get("image_sha256"),"Batch pair has the wrong source.")
            except (OSError, ValueError, BadZipFile, KeyError, TypeError) as error:
                receipt=source/f"{stage}-error.json"
                detail=load(receipt) if receipt.exists() else str(error)
                result={"readback":"failed","error":detail,"has_rgb":(source/f"{stage}.png").is_file()}
            entry["frames"][stage]=result
            rollup[stage]+=bool(result.get("has_rgb"))
            rollup[result["readback"]]+=1
            rollup[f"{stage}_expected_seen"]+=result.get("expected_seen_in_labels") is True
            rollup[f"{stage}_expected_visible"]+=result.get("expected_visible") is True
            rollup[f"{stage}_visual_reading"]+=bool(result.get("visual_read"))
            rollup[f"{stage}_target_label_match"]+=bool(result.get("matching_labels"))
            rollup["annotation_partial"]+=result.get("annotation_status")=="partial"
            rollup["perception_partial"]+=result.get("perception_status")=="partial"
            for key,info in result.get("modalities",{}).items():
                modalities[key][info["status"]]+=1
                if info.get("nonzero_pixels",1)==0:
                    modalities[key]["empty_file"]+=1
        records.append(entry)
    report={"summary":{"planned":len(plan),**{key:rollup[key] for key in
            ("generated","edited","passed","failed","missing","perception_missing","generated_expected_seen",
             "edited_expected_seen","generated_visual_reading","edited_visual_reading","generated_expected_visible",
             "edited_expected_visible","generated_target_label_match","edited_target_label_match",
             "annotation_partial","perception_partial")}},
            "modalities":modalities,"games":records}
    report["summary"]["verified_pairs"]=sum(all(row["frames"][stage]["readback"]=="passed" for stage in STAGES)
                                            for row in records)
    write_json(folder/"audit.json",report)
    gallery(folder,report)
    contact_sheet(folder,records)
    temporary=folder/"dataset.zip.tmp"
    hashes={}
    with ZipFile(temporary,"w",compression=ZIP_STORED,allowZip64=True) as dest:
        for path in ("prompts.json","models.json","audit.json","index.html","overview.jpg"):
            dest.write(folder/path,path)
        for row in records:
            base=Path("games")/row["id"]
            for name in ("visual-read.json",*tuple(f"{stage}-case.json" for stage in STAGES)):
                if (folder/base/name).is_file():
                    dest.write(folder/base/name,(base/name).as_posix())
            for stage,result in row["frames"].items():
                for p in sorted((folder/base).glob(f"{stage}*")):
                    if p.suffix not in (".zip",".png",".jpg") or (p.suffix==".zip" and result["readback"]!="passed"):
                        continue
                    path=(base/p.name).as_posix()
                    dest.write(p,path)
                    if p.suffix==".zip":
                        hashes[path]=result["annotation_zip_sha256"]
    with ZipFile(temporary) as packed:
        require(packed.testzip() is None, "Combined archive CRC check failed.")
        for path,sha in hashes.items():
            require(digest(packed.read(path))==sha, f"Packed export differs from verified frame ZIP: {path}")
    publish_path(temporary,folder/"dataset.zip",replace=True)
    print(json.dumps(report["summary"],ensure_ascii=False))
    print(json.dumps(report["modalities"],ensure_ascii=False))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    audit_batch(parser.parse_args().output.resolve())
