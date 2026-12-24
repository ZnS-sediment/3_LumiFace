#!/usr/bin/env python3
"""Frozen independent-photo regression for the optional dual-model retry.

These are LFW photo pairs and simulated lighting, not real field lighting.
The threshold is fixed before this run; this script never selects parameters.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import tarfile

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'scripts')]
os.environ.setdefault('NO_ALBUMENTATIONS_UPDATE','1')
os.environ.setdefault('OPENBLAS_NUM_THREADS','1')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'work/dual-light-independent.json')
    args=parser.parse_args()
    if args.output.exists():raise ValueError('Choose a new output file')
    import cv2
    import numpy as np
    from app.algorithms import dual_light
    from app.algorithms.backlight import local_contrast
    from app.algorithms.face_detector import engine
    from app.algorithms.face_recognizer import unit,match
    from prepare_lfw_lighting import simulate

    config_path=ROOT/'experiments/configs/dual-light-study.json'
    spec=json.loads(config_path.read_text())
    names=set(spec['known']+spec['unknown']);images={}
    with tarfile.open(ROOT/'datasets/raw/lfw/lfw-funneled.tgz','r|gz') as archive:
        for member in archive:
            parts=member.name.split('/')
            if member.isfile() and len(parts)>2 and parts[-2] in names and parts[-1].endswith(('_0001.jpg','_0003.jpg')):
                images[(parts[-2],int(parts[-1][-8:-4]))]=cv2.imdecode(np.frombuffer(archive.extractfile(member).read(),np.uint8),1)
    engine.load();assert engine.load_auxiliary()
    gallery=[];references={'primary':[],'auxiliary':[]};exclusions=[]
    for name in spec['known']:
        image=images[(name,1)];faces=engine.infer(image)
        if len(faces)!=1:
            exclusions.append(dict(name=name,reason='reference_face_count',count=len(faces)));continue
        pid=len(gallery)+1
        gallery.append(dict(id=pid,name=name,embedding=faces[0]['embedding']))
        corrected=local_contrast(image)
        for key,vectors in [('primary',engine.aligned_embeddings(corrected,faces)),('auxiliary',engine.auxiliary_embeddings(corrected,faces))]:
            references[key].append(dict(id=pid,name=name,embedding=vectors[0]))
    ids={p['name']:p['id'] for p in gallery};rows=[]
    for name in sorted(set(ids)|set(spec['unknown'])):
        source=images.get((name,3 if name in ids else 1))
        if source is None:
            exclusions.append(dict(name=name,reason='missing_query'));continue
        for scene in spec['scenes']:
            image=simulate(source,scene,0)
            faces=engine.infer(image)
            predictions=[{**f,'match':match(f['embedding'],gallery,.435,multi_view=True)} for f in faces]
            before=copy.deepcopy(predictions)
            dual_light.recheck(image,predictions,gallery,.435,lambda:references)
            truth=ids.get(name)
            def score(preds):
                accepted=[p['match']['person_id'] for p in preds if p['match']['confirmed']]
                return dict(correct=truth in accepted if truth is not None else not accepted,accepted=bool(accepted))
            rows.append(dict(name=name,scene=scene,truth=truth,before=score(before),after=score(predictions),
                             retries=[p['match'] for p in predictions if p['match'].get('policy')==dual_light.POLICY],
                             image_sha256=hashlib.sha256(image.tobytes()).hexdigest()))
        print(len(rows),name,flush=True)
    summary={}
    for scene in spec['scenes']:
        group=[r for r in rows if r['scene']==scene];known=[r for r in group if r['truth'] is not None];unknown=[r for r in group if r['truth'] is None]
        summary[scene]=dict(known=len(known),unknown=len(unknown),**{m:dict(correct=sum(r[m]['correct'] for r in known),false_accepts=sum(r[m]['accepted'] for r in unknown)) for m in ['before','after']})
    result=dict(policy=dual_light.parameters(),split_sha256=hashlib.sha256(config_path.read_bytes()).hexdigest(),
                primary_fingerprint=engine.fingerprint,auxiliary_fingerprint=engine.auxiliary_fingerprint,
                summary=summary,exclusions=exclusions,rows=rows,
                limitation='Threshold frozen before this test; LFW pretraining overlap unknown; simulated lighting and limited unknown identities are not a field FAR guarantee.')
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps(summary,indent=2),flush=True)

if __name__=='__main__':main()
