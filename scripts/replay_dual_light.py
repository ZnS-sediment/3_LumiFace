#!/usr/bin/env python3
"""Replay an existing run's frozen detections and base decisions in a private copy.

Existing results and gallery originals are not modified. This is a development
regression on previously observed failures, not an independent field benchmark.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiments',type=int,nargs='+',default=[19,18,15])
    parser.add_argument('--output',type=Path,default=ROOT/'work/dual-light-replay.json')
    args=parser.parse_args()
    if args.output.exists():raise ValueError('Choose a new output file')
    source=sqlite3.connect(f'file:{ROOT}/runtime/lumiface.db?mode=ro',uri=True)
    source.row_factory=sqlite3.Row
    with tempfile.TemporaryDirectory(prefix='lumiface-dual-replay-') as temp:
        data=Path(temp)
        with sqlite3.connect(data/'lumiface.db') as dest:source.backup(dest)
        shutil.copytree(ROOT/'runtime/samples',data/'samples')
        os.environ['LUMIFACE_DATA']=str(data)
        os.environ['NO_ALBUMENTATIONS_UPDATE']='1'
        from app.algorithms import dual_light
        from app.algorithms.face_detector import engine
        from app.algorithms.metrics import score_image
        from app.database.session import SessionLocal
        from app.services.dual_light import reference_loader
        from app.services.images import decode
        from app.services.persons import gallery
        engine.load();assert engine.load_auxiliary()
        with SessionLocal() as db:
            templates=gallery(db);load=reference_loader(db,templates)
            load() # gallery construction is outside per-query intervals
            reports=[]
            for eid in args.experiments:
                e=source.execute('select * from experiments where id=?',(eid,)).fetchone()
                config=json.loads(e['config'])
                dataset=source.execute('select * from datasets where id=?',(e['dataset_id'],)).fetchone()
                manifest=json.loads(dataset['manifest']);rows=[]
                for row in source.execute('select item_index,detail from experiment_results where experiment_id=? and method="robust" order by item_index',(eid,)):
                    detail=json.loads(row['detail']);item=manifest['items'][row['item_index']]
                    image=decode((ROOT/'runtime/datasets'/dataset['directory']/item['stored_file']).read_bytes())
                    predictions=copy.deepcopy(detail['predictions'])
                    start=time.perf_counter()
                    dual_light.recheck(image,predictions,templates,config['thresholds']['robust'],load)
                    added=(time.perf_counter()-start)*1000
                    result=score_image(item['faces'],predictions,detail['elapsed_ms']+added,config['localization_protocol'])
                    record=dict(index=row['item_index'],filename=item.get('display_file'),scene=item['scene'],
                                known=detail['known'],unknown=detail['unknown'],
                                before_correct=detail['correct'],after_correct=result['correct'],
                                before_false_accept=detail['false_accept'],after_false_accept=result['false_accept'],
                                added_ms=added,decisions=[p['match'] for p in predictions],
                                image_sha256=hashlib.sha256(image.tobytes()).hexdigest())
                    rows.append(record)
                summary={k:sum(r[k] for r in rows) for k in ['known','unknown','before_correct','after_correct','before_false_accept','after_false_accept']}
                print(eid,summary,flush=True)
                reports.append(dict(experiment_id=eid,summary=summary,rows=rows))
            output=dict(policy=dual_light.parameters(),primary_fingerprint=engine.fingerprint,
                        auxiliary_fingerprint=engine.auxiliary_fingerprint,gallery_size=len(templates),
                        limitation='Frozen historical detections and base decisions plus new live retry; previously observed cases are development regressions.',
                        experiments=reports)
            args.output.parent.mkdir(parents=True,exist_ok=True)
            args.output.write_text(json.dumps(output,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
