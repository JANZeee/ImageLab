"""Targeted follow-up, no new image generation. Keep the initial outputs in initial/."""
from pathlib import Path
import argparse
import json
import shutil
import threading
import time

from run_batch import Batch, Catalog, LabServer, default_dataset, write_json
from game_edit import frame_annotations as fa, annotation_policy, perception


def recheck(out, uid, vehicles, batch):
    folder=out/"games"/uid
    backup=folder/"initial"
    backup.mkdir(exist_ok=True)
    keys=[]
    for stage in ("generated","edited"):
        record=json.loads((folder/(stage+"-case.json")).read_bytes())
        key=record["id"],record["after_sha256"]
        response=fa.status(batch.catalog,*key)
        pending=not (folder/(stage+".zip")).exists()
        if vehicles or pending or response["status"] in ("partial","failed","not_started") or perception.status(batch.catalog,*key)["status"] in ("partial","failed","not_started"):
            for suffix in (".zip","-status.json","-annotation-error.json"):
                path=folder/(stage+suffix)
                if path.exists() and not (backup/path.name).exists():
                    shutil.copyfile(path,backup/path.name)
            keys.append((stage,record))
    if not keys:
        print(uid,"no incomplete stages")
        return
    if vehicles:
        cid,sha=keys[0][1]["id"],keys[0][1]["after_sha256"]
        config=annotation_policy.policy(batch.catalog,batch.catalog.get(cid))
        if config["targets"]!="people_vehicles":
            receipt=fa.apply_policy(batch.catalog,{**config,"targets":"people_vehicles","case_id":cid,"after_sha256":sha})
            assert receipt["queued"]==2
    for stage, record in keys:
        t=time.time()
        batch.annotate({"id":uid},stage,record)
        write_json(backup/(stage+"-recheck.json"),dict(start=t,end=time.time(),mode="include_vehicles" if vehicles else "incomplete_retry"))
        print(uid,stage,'checked',flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument("--vehicles",nargs="*",default=[])
    p.add_argument("--partial",nargs="*",default=[])
    args=p.parse_args()
    out=args.root.resolve()
    ids={r["id"] for r in json.loads((out/"prompts.json").read_bytes())}
    if not set(args.vehicles+args.partial)<=ids:
        p.error("unknown ID")
    c=Catalog(default_dataset(),out/"w")
    with LabServer(0,c) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        b=Batch(out,f"http://127.0.0.1:{server.server_port}",c,retry_missing=True)
        try:
            for uid in args.vehicles+args.partial:
                recheck(out,uid,uid in args.vehicles,b)
        finally:
            server.shutdown()
