"""Decode the original and read each selected video layer independently of generation."""
import argparse
import hashlib
import json
from collections import Counter
from contextlib import closing
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import imageio_ffmpeg as ff
import numpy as np
from PIL import Image


def sha(b):
    return hashlib.sha256(b).hexdigest()


def require(check,msg):
    if not check:
        raise ValueError(msg)


def verify(root, spec):
    uid=spec['uid']
    folder=root/'games'/uid
    clip=json.loads((folder/'clip.json').read_bytes())
    sample=json.loads((folder/'sample.json').read_bytes())
    features=spec['features']
    home=root/'w/videos'/clip["task_id"]
    path=home if len(features)==4 else home/'analysis-v2'/clip['sha256']/'-'.join(features)
    src=home/'clip.mp4'
    preview=path/'preview.mp4'
    bundle=path/'annotations.zip'
    status=json.loads((path/'annotations.json').read_bytes())
    require(status["status"]=="ready" and status['features']==features, 'unfinished or wrong selection')
    require(clip['annotations']['status']=='idle', 'unexpected automatic processing')
    n=sample["count"]
    w,h=sample["size"]
    checks=[]
    texts=Counter()
    tracks=Counter()
    labels_per_frame=[]
    seg_names=Counter()
    bridge={item['index']:name for name,item in sample["samples"].items()}
    with ZipFile(bundle) as z,closing(ff.read_frames(str(src),pix_fmt="rgb24")) as frames:
        meta=next(frames)
        require(sha(z.read('clip.mp4'))==clip["sha256"]==sha(src.read_bytes()),"original clip changed")
        require(sha(z.read('preview.mp4'))==sha(preview.read_bytes()),'preview changed')
        require(ff.count_frames_and_secs(str(preview))[0]==n,'preview frame count mismatch')
        m=json.loads(z.read('manifest.json'))
        require(m["features"]==features and m["video_sha256"]==clip["sha256"],'wrong profile or source')
        require(m["frames"]==n and m["fps"]==meta["fps"] and [m["width"],m["height"]]==[w,h],"incorrect timeline")
        only={'people':'detection','ocr':'ocr_engine','depth':'depth','segmentation':'segmentation'}
        require(all((v in m)==(k in features) for k,v in only.items()),'unexpected manifest feature')
        expect={'manifest.json','clip.mp4','preview.mp4'}
        for i,raw in enumerate(frames):
            prefix=f'frames/{i:04d}/'
            expected=['rgb.png','labels.json']
            row=json.loads(z.read(prefix+'labels.json'))
            require(i==row['index'] and abs(row['time_s']-i/m['fps'])<1e-5,'wrong frame timestamp')
            image=Image.open(BytesIO(z.read(prefix+'rgb.png')))
            require(image.size==(w,h) and image.convert('RGB').tobytes()==raw and sha(raw)==row['rgb_sha256'],'RGB mismatch')
            if i in bridge:
                name=bridge[i]
                require(sample["samples"][name]['rgb_sha256']==sha(raw),'sample mismatch')
                (folder/(name+'-labels.json')).write_text(json.dumps(row,indent=2,ensure_ascii=False),encoding="utf8")
            for feature, fields in [('people',['people','people_review']),('ocr',['ocr','ocr_review','ocr_available']),('segmentation',['instances'])]:
                require(all((f in row)==(feature in features) for f in fields),'unexpected layer in labels.json')
            check=dict(frame=i)
            if 'depth' in features:
                expected.append('depth.npy')
                a=np.load(BytesIO(z.read(prefix+'depth.npy')),allow_pickle=False)
                require(a.shape==(h,w) and a.dtype==np.float32 and np.isfinite(a).all(),'invalid depth')
                check['depth_range']=float(np.ptp(a))
            if 'segmentation' in features:
                expected+=['semantic.png','instances.png']
                for suffix in ('semantic','instances'):
                    mask=np.array(Image.open(BytesIO(z.read(prefix+suffix+'.png'))))
                    require(mask.shape==(h,w),'mask size mismatch')
                    ids=np.flatnonzero(np.bincount(mask.ravel()))
                    actual={int(j) for j in ids if j}
                    check[suffix]=len(actual)
                    if suffix=='semantic':
                        classes=m['segmentation']['classes']
                        require(all(str(j) in classes for j in actual),'semantic id mismatch')
                        seg_names.update([str(classes[str(j)]) for j in actual])
                    else:
                        require(actual<={v['id'] for v in row["instances"]},'instance id mismatch')
            for k in ('people','people_review','ocr','ocr_review'):
                for el in row.get(k,[]):
                    l,t,r,b=el["bbox_xyxy"]
                    require(0<=l<r<=w and 0<=t<b<=h,'invalid box')
            if 'people' in features:
                current=[p['track_id'] for p in row['people']]
                require(len(current)==len(set(current)), 'track conflict')
                tracks.update(current)
                check['people']=len(current)
            if 'ocr' in features:
                words=[o["text"] for o in row['ocr']]
                texts.update(set(words))
                check.update(ocr=len(words),available=row["ocr_available"])
                labels_per_frame.append(words)
            expect.update(prefix+x for x in expected)
            checks.append(check)
        require(len(checks)==n and len(expect)==len(z.namelist()) and expect==set(z.namelist()),'missing or unwanted files')
        if "people" in features:
            require(sum(tracks.values())==m["people"] and len(tracks)==m["tracks"],"incorrect people count")
        if "ocr" in features:
            require(m["ocr"]==sum(len(s) for s in labels_per_frame),"incorrect OCR count")
    stats=dict(uid=uid,initial='idle',features=features,frames=n,bytes=bundle.stat().st_size,verified=True,
        clip=src.relative_to(root).as_posix(),preview=preview.relative_to(root).as_posix(),
        export=bundle.relative_to(root).as_posix(),published=status['updated_at'],
        tracks=dict(tracks),text_frames=dict(texts.most_common(24)),semantic_frames=dict(seg_names.most_common(25)),
        totals={k:status[k] for k in ['people','ocr','ocr_frames','ocr_missing','tracks'] if k in status},
        depth_nonconstant=sum(x.get('depth_range',0)>0 for x in checks) if 'depth' in features else None,
        segmentation_nonempty=sum(x.get('semantic',0)>0 for x in checks) if 'segmentation' in features else None,
        per_frame=checks)
    (folder/'video-check.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding="utf8")
    print(uid,features,len(checks),'verified',stats['totals'],flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("--only",nargs="*")
    args=parser.parse_args()
    for case in json.loads((args.root/'ui-checks.json').read_bytes()):
        if not args.only or case["uid"] in args.only:
            verify(args.root,case)
