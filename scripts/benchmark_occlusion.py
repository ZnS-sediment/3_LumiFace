#!/usr/bin/env python3
"""Local, paired-photo synthetic occlusion study. No runtime database is opened.

Calibration and validation identities are disjoint. Inputs are software overlays
on distinct LFW photos, not a benchmark of real masks, hats or sunglasses.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import tarfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
os.environ.setdefault('OMP_NUM_THREADS', '1')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--split', choices=['calibration', 'validation'], required=True)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'work/occlusion-study')
    parser.add_argument('--unknown-count', type=int, default=10)
    parser.add_argument('--demo-dir', type=Path, help='Export local references and labelled synthetic queries for the web UI')
    args = parser.parse_args()
    import cv2
    import numpy as np
    from insightface.utils.face_align import estimate_norm
    from app.algorithms import occlusion
    from app.algorithms.face_detector import engine
    from app.algorithms.face_recognizer import match
    from app.algorithms.enhancement import robust_light
    from app.algorithms.recognition import recognition_faces
    from app.core.config import DEFAULT_THRESHOLD, ALGORITHM_VERSION

    split_manifest = ROOT / 'experiments/configs/occlusion-study.json'
    manifest = json.loads(split_manifest.read_text())
    names = manifest[args.split]['known']
    unknowns = manifest[args.split]['unknown'][:args.unknown_count]
    if set(names) & set(unknowns) or len(unknowns) != args.unknown_count:
        raise ValueError('Invalid identity split')
    selected = set(names + unknowns)
    images = {}
    archive = ROOT / 'datasets/raw/lfw/lfw-funneled.tgz'
    with tarfile.open(archive, 'r|gz') as bundle:
        for member in bundle:
            bits = member.name.split('/')
            if (member.isfile() and len(bits) > 2 and bits[-2] in selected
                    and bits[-1].endswith(('_0001.jpg', '_0003.jpg'))):
                images[(bits[-2], int(bits[-1][-8:-4]))] = cv2.imdecode(
                    np.frombuffer(bundle.extractfile(member).read(), np.uint8), 1)
    engine.load()
    gallery, references, excluded = [], [], []
    for name in names:
        faces = engine.infer(images[(name, 1)])
        if len(faces) != 1:
            excluded.append({'name': name, 'reason': 'reference_face_count', 'count': len(faces)})
            continue
        identity = len(gallery) + 1
        gallery.append(dict(id=identity, name=name, embedding=faces[0]['embedding']))
        references.append(dict(id=identity, name=name,
                               embedding=engine.regional_embeddings(images[(name, 1)], faces)[0]))
    ids = {p['name']: p['id'] for p in gallery}
    if args.demo_dir:
        if args.demo_dir.exists():
            raise ValueError('Choose a fresh demo directory')
        for name in ids:
            folder = args.demo_dir / 'gallery' / name
            folder.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(folder / 'reference.png'), images[(name, 1)])
    args.output_dir.mkdir(parents=True, exist_ok=True)
    target = args.output_dir / (args.split + '.json')
    if target.exists():
        raise ValueError('Choose a fresh output directory; frozen results are never overwritten')
    protocol = dict(split=args.split, model=engine.fingerprint, algorithm=ALGORITHM_VERSION,
                    split_sha256=hashlib.sha256(split_manifest.read_bytes()).hexdigest(),
                    policy=occlusion.POLICY, full_threshold=DEFAULT_THRESHOLD,
                    region_threshold=occlusion.REGION_THRESHOLD, known=sorted(ids), unknown=unknowns,
                    reference_photo=1, known_query_photo=3, unknown_query_photo=1, scenes=['normal', 'mask', 'glasses', 'hat'],
                    exclusions=excluded, real_occlusion=False,
                    limitation='Software overlays on LFW; pretrained model training overlap is not excluded.')
    (args.output_dir / (args.split + '-protocol.json')).write_text(json.dumps(protocol, indent=2))
    rows = []
    for name in sorted(set(ids) | set(unknowns)):
        source = images.get((name, 3 if name in ids else 1))
        if source is None:
            protocol['exclusions'].append(dict(name=name, reason='missing_query'))
            continue
        source_faces = engine.detect_faces(source)
        # These landmarks place synthetic overlays only; query inference below
        # always redetects each actual input, including detection failures.
        if len(source_faces) != 1:
            protocol['exclusions'].append(dict(name=name, reason='overlay_anchor_face_count', count=len(source_faces)))
            continue
        matrix = cv2.invertAffineTransform(estimate_norm(np.array(source_faces[0]['keypoints'], np.float32)))
        for scene in protocol['scenes']:
            image = source.copy()
            if scene != 'normal':
                top,bottom,left,right,color = {
                    'mask': (62,112,0,112,(205,197,164)),
                    'glasses': (42,62,20,92,(25,25,25)),
                    'hat': (0,36,0,112,(25,25,25)),
                }[scene]
                corners = np.float32([[left,top],[right,top],[right,bottom],[left,bottom]])
                polygon = cv2.transform(corners[None], matrix)[0].round().astype(np.int32)
                cv2.fillConvexPoly(image, polygon, color)
            if args.demo_dir:
                folder = args.demo_dir / 'query' / scene / name
                folder.mkdir(parents=True, exist_ok=True)
                cv2.imwrite(str(folder / (scene + '.png')), image)
            start = time.perf_counter()
            raw = engine.infer(image)
            corrected, _ = robust_light(image)
            faces = recognition_faces(image, corrected, original_faces=raw, enhancement_method='robust')
            predictions = [{**f, 'match': match(f['embedding'], gallery, DEFAULT_THRESHOLD, multi_view=True)} for f in faces]
            baseline = copy.deepcopy(predictions)
            occlusion.recheck(image, predictions, gallery, DEFAULT_THRESHOLD, lambda: references)
            truth = ids.get(name)
            def score(items):
                accepted = [p['match']['person_id'] for p in items if p['match']['confirmed']]
                return dict(correct=truth in accepted if truth is not None else not accepted,
                            accepted=bool(accepted), ids=accepted)
            row = dict(name=name, scene=scene, truth=truth, face_count=len(faces),
                       previous=score(baseline), improved=score(predictions),
                       raw_arcface=score([{'match': match(f['embedding'], gallery, DEFAULT_THRESHOLD)} for f in raw]),
                       retries=[p['match'] for p in predictions if p['match'].get('policy') in (occlusion.POLICY, occlusion.ORIGINAL_POLICY)],
                       elapsed_ms=(time.perf_counter()-start)*1000,
                       input_sha256=hashlib.sha256(image.tobytes()).hexdigest())
            rows.append(row)
            print(args.split, len(rows), name, scene, row['previous']['correct'], row['improved']['correct'], flush=True)
    summary = {}
    for scene in protocol['scenes']:
        items = [r for r in rows if r['scene']==scene]
        known = [r for r in items if r['truth'] is not None]
        unknown = [r for r in items if r['truth'] is None]
        summary[scene] = dict(known=len(known), unknown=len(unknown), **{
            m: dict(correct=sum(r[m]['correct'] for r in known),
                    confirmation_rate=sum(r[m]['correct'] for r in known)/len(known) if known else None,
                    false_accepts=sum(r[m]['accepted'] for r in unknown),
                    unknown_far=sum(r[m]['accepted'] for r in unknown)/len(unknown) if unknown else None)
            for m in ('raw_arcface','previous','improved')})
    target.write_text(json.dumps(dict(protocol=protocol, summary=summary, rows=rows), ensure_ascii=False, indent=2))
    print(json.dumps(summary, indent=2), flush=True)

if __name__ == '__main__':
    main()
