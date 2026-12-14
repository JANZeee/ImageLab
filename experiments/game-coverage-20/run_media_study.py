"""Explicitly requested image/video QA study. Draws use the configured API and incur charges."""
import argparse
import base64
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import BytesIO
from pathlib import Path

from PIL import Image
from media_prompts import plan
from run_batch import (Batch, Catalog, LabServer, agent_models, default_dataset,
                       digest, write_bytes, write_json, _render_lock)
from game_edit import annotation_policy, frame_annotations, perception, tasks, video_generation


def sample_clip(src, folder):
    import imageio_ffmpeg as ff
    count, _ = ff.count_frames_and_secs(str(src))
    selected = {0: "first", count//2: "middle", count-1: "last"}
    saved = {}
    with closing(ff.read_frames(str(src),pix_fmt="rgb24")) as frames:
        m = next(frames)
        for i,pixels in enumerate(frames):
            if i in selected:
                name = selected[i]
                img = Image.frombytes("RGB",m["size"],pixels)
                stream = BytesIO()
                img.save(stream,"PNG")
                write_bytes(folder/(name+".png"),stream.getvalue())
                saved[name] = dict(index=i,time_s=i/m["fps"],rgb_sha256=digest(pixels))
    if i+1!=count or len(saved)!=3:
        raise RuntimeError("Sample readback failed")
    write_json(folder/"sample.json",dict(count=count,fps=m["fps"],size=m["size"],samples=saved))


class Study(Batch):
    def log(self, uid, stage, **info):
        event = dict(time=time.time(),uid=uid,stage=stage,**info)
        print(json.dumps(event,ensure_ascii=False),flush=True)
        with (self.folder/(self.mode+"-events.jsonl")).open("a",encoding="utf8") as f:
            f.write(json.dumps(event,ensure_ascii=False)+"\n")

    def clip(self, row):
        uid = row["id"]
        folder = self.folder/"games"/uid
        folder.mkdir(parents=True,exist_ok=True)
        started=time.time()
        self.log(uid,"video-start")
        if not video_generation.config().get("selective_analysis"):
            raise RuntimeError("Workstation does not support deferred analysis")
        tid=self.request("/api/tasks",{"request_id":"selective-"+uid,"title":row["game"]})["task"]["id"]
        task=self.request("/api/videos",{"task_id":tid,"title":row["game"],"prompt":row["generation_prompt"],"seconds":3})["task"]
        while task["video"]["status"]=="running" and time.time()-started<1000:
            time.sleep(4)
            task=tasks.get(self.catalog,tid)
        rec=task["video"]
        write_json(folder/"clip.json",dict(rec,task_id=tid))
        if rec["status"]!="ready":
            self.log(uid,"video-error",status=rec["status"])
            return
        src=self.catalog.runs/"videos"/tid/"clip.mp4"
        assert digest(src.read_bytes())==rec["sha256"]
        self.log(uid,"video-ready",idle=rec["annotations"]["status"],seconds=time.time()-started,task=tid)
        sample_clip(src,folder)
        self.log(uid,"sampled")

    def frame_pair(self,row):
        folder=self.folder/"games"/row["id"]
        src=folder/"middle.png"
        if not src.exists():
            raise FileNotFoundError("No middle frame available.")
        for stage,path in (("generated","/api/screenshots"),("edited","/api/edits/gemini")):
            record=folder/(stage+"-case.json")
            if record.exists():
                case=json.loads(record.read_bytes())
            else:
                if stage=="generated":
                    payload=dict(title=row["game"],source_image="data:image/png;base64,"+base64.b64encode(src.read_bytes()).decode())
                else:
                    payload=dict(case_id=parent["id"],frame="after",instruction=row["edit_prompt"],
                                 request_id="sample-"+row["id"]+"-"+digest(row["edit_prompt"].encode())[:14])
                case=self.request(path,payload)["case"]
                write_json(record,case)
            if stage=="edited":
                assert case["parent_case_id"]==parent["id"] and case["before_sha256"]==parent["after_sha256"]
            image=self.request(case["after_url"],binary=True)
            assert digest(image)==case["after_sha256"]
            if stage=="generated":
                assert Image.open(BytesIO(image)).convert("RGB").tobytes()==Image.open(src).convert("RGB").tobytes()
            write_bytes(folder/(stage+".png"),image)
            parent=case
            yield stage,case

    def draw_reuse(self,row):
        folder=self.folder/"games"/row["id"]
        if row["group_kind"]=="video":
            yield from self.frame_pair(row)
        elif all((folder/(stage+"-case.json")).exists() and (folder/(stage+".png")).exists()
                 for stage in ("generated","edited")):
            for stage in ("generated","edited"):
                yield stage,json.loads((folder/(stage+"-case.json")).read_bytes())
        else:
            yield from self.draw(row)

    def annotate_one(self,row,stage,case):
        folder=self.folder/"games"/row["id"]
        if (folder/(stage+".zip")).exists() and not self.retry_missing:
            return
        before=time.time()
        self.log(row["id"],"label-start",frame=stage)
        self.annotate(row,stage,case)
        self.log(row["id"],"label-end",frame=stage,seconds=time.time()-before,export=(folder/(stage+".zip")).exists())

    def pairs(self, row, pool):
        uid=row["id"]
        self.log(uid,"pair-start")
        started=time.time()
        prev=None
        jobs=[]
        for stage,case in self.draw_reuse(row):
            self.log(uid,stage,cid=case["id"],seconds=time.time()-started)
            if stage=="generated":
                prev=pool.submit(self.annotate_one,row,stage,case)
                jobs.append(prev)
            else:
                def child(stage=stage,case=case):
                    prev.result()
                    self.annotate_one(row,stage,case)
                jobs.append(pool.submit(child))
            started=time.time()
        return jobs


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path)
    p.add_argument("--mode",choices=("plan","images","videos","frames"),default="plan")
    p.add_argument("--only",nargs="+")
    p.add_argument("--workers",type=int,default=4)
    p.add_argument("--labels-workers",type=int,default=4)
    p.add_argument("--retry-missing",action="store_true")
    p.add_argument("--freeze-subset",action="store_true",help="Record only the named scenario(s) in a separate retest.")
    args=p.parse_args()
    out=args.output.resolve()
    out.mkdir(exist_ok=True,parents=True)
    rows=plan()
    if args.freeze_subset:
        if not args.only:
            p.error("--freeze-subset requires --only")
        rows=[r for r in rows if r["id"] in args.only]
    frozen=out/"prompts.json"
    if frozen.exists():
        if rows!=json.loads(frozen.read_bytes()):
            p.error("Prompt plan differs. Choose a fresh output directory.")
    else:
        write_json(frozen,rows)
    if args.mode=="plan":
        return
    if not (out/"start.json").exists():
        write_json(out/"start.json",dict(time=time.time(),models=agent_models()))
    rows=[r for r in rows if (r["group_kind"]=="video")== (args.mode!="images") and
          (not args.only or r['id'] in args.only)]
    if not rows or (args.only and set(args.only)!={r['id'] for r in rows}):
        p.error("Check run mode and game IDs.")
    cat=Catalog(default_dataset(),out/"w")
    with _render_lock(out/(args.mode+".lock")),LabServer(0,cat) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        s=Study(out,f"http://127.0.0.1:{server.server_port}",cat,retry_missing=args.retry_missing)
        s.mode=args.mode
        s.log("all","begin",policy=annotation_policy.defaults(),models=agent_models())
        try:
            with ThreadPoolExecutor(max_workers=args.labels_workers) as labels:
                with ThreadPoolExecutor(max_workers=min(args.workers,2 if args.mode=="videos" else 6)) as pool:
                    work=[(r,pool.submit(s.clip,r) if args.mode=="videos" else pool.submit(s.pairs,r,labels)) for r in rows]
                    for row,job in work:
                        try:
                            for proc in job.result() or []:
                                proc.result()
                        except Exception as e:
                            s.log(row['id'],"error",type=type(e).__name__,code=getattr(e,"code",None))
                            import traceback
                            traceback.print_exc()
        finally:
            server.shutdown()
        s.log("all","complete")


if __name__=="__main__":
    main()
