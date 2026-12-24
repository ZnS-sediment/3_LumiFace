"""Versioned, lazy reference features for the complementary illumination verifier."""

import hashlib
from collections.abc import Callable
from functools import lru_cache

import numpy as np
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.algorithms.backlight import local_contrast
from app.algorithms.dual_light import POLICY
from app.algorithms.face_detector import engine
from app.algorithms.face_recognizer import unit
from app.algorithms.recognition import recover_faces
from app.core.config import DATA
from app.core.errors import AppError
from app.models.entities import FaceEncoding, FaceSample
from app.services.backlight import reference_loader as primary_loader
from app.services.images import decode, digest


def reference_loader(db: Session, gallery: list[dict]) -> Callable[[], dict[str, list[dict]]]:
    primary = primary_loader(db, gallery)

    @lru_cache(maxsize=1)
    def load() -> dict[str, list[dict]]:
        if not gallery or not engine.load_auxiliary():
            return {}
        fingerprint = hashlib.sha256(
            f"{POLICY}:{engine.auxiliary_fingerprint}:{engine.detection_size}".encode()).hexdigest()
        people = {p["id"]: {"id": p["id"], "name": p["name"], "references": []} for p in gallery}
        query = (select(FaceSample, FaceEncoding.embedding)
                 .outerjoin(FaceEncoding, (FaceEncoding.sample_id == FaceSample.id)
                            & (FaceEncoding.model_fingerprint == fingerprint))
                 .where(FaceSample.person_id.in_(people)).order_by(FaceSample.id))
        pending = []
        for sample, vector in db.execute(query):
            if vector is None:
                path = DATA / "samples" / sample.path
                if not path.is_file():
                    return {}
                image = decode(path.read_bytes())
                if digest(image) != sample.digest:
                    raise AppError("注册照片校验不一致，无法生成双模型复核特征", 409)
                faces = engine.detect_faces(image) or recover_faces(image)
                if len(faces) != 1:
                    return {}
                vector = engine.auxiliary_embeddings(local_contrast(image), faces)[0]
                pending.append(dict(sample_id=sample.id, model_fingerprint=fingerprint, embedding=vector))
            people[sample.person_id]["references"].append(unit(vector).tolist())
        if any(not p["references"] for p in people.values()):
            return {}
        primary_views = primary()
        if {p["id"] for p in primary_views} != set(people):
            return {}
        if pending:
            db.execute(insert(FaceEncoding).on_conflict_do_nothing(), pending)
            db.commit()
        return {
            "primary": [{"id": p["id"], "name": p["name"], "references": [v.tolist() for v in p["views"]],
                         "embedding": unit(np.mean(p["views"], axis=0)).tolist()} for p in primary_views],
            "auxiliary": [{**p, "embedding": unit(np.mean(p["references"], axis=0)).tolist()} for p in people.values()],
        }
    return load
