"""Lazy, versioned reference features. The base gallery and raw baselines stay intact."""

import hashlib
from functools import lru_cache

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.algorithms.backlight import PREVIOUS_POLICY, local_contrast
from app.algorithms.face_detector import engine
from app.algorithms.face_recognizer import unit
from app.algorithms.recognition import recover_faces
from app.core.config import DATA
from app.core.errors import AppError
from app.models.entities import FaceEncoding, FaceSample
from app.services.images import decode, digest


# The decision changed in v2; the stored contrast embeddings did not.
REFERENCE_VERSION = PREVIOUS_POLICY


def reference_loader(db: Session, gallery: list[dict]):
    """Delay the cost until the first eligible retry; reuse vectors across runs."""

    @lru_cache(maxsize=1)
    def load() -> list[dict]:
        fingerprint = hashlib.sha256(
            f"{REFERENCE_VERSION}:{engine.fingerprint}:{engine.detection_size}".encode()
        ).hexdigest()
        people = {p["id"]: {"id": p["id"], "name": p["name"], "views": []} for p in gallery}
        query = (
            select(FaceSample, FaceEncoding.embedding)
            .outerjoin(
                FaceEncoding,
                (FaceEncoding.sample_id == FaceSample.id)
                & (FaceEncoding.model_fingerprint == fingerprint),
            )
            .where(FaceSample.person_id.in_(people))
            .order_by(FaceSample.id)
        )
        pending = []
        for sample, vector in db.execute(query):
            if vector is None:
                path = DATA / "samples" / sample.path
                if not path.is_file():
                    return []
                image = decode(path.read_bytes())
                if digest(image) != sample.digest:
                    raise AppError("注册照片校验不一致，无法生成逆光特征", 409)
                faces = engine.detect_faces(image) or recover_faces(image)
                if len(faces) != 1:
                    return []
                vector = engine.aligned_embeddings(local_contrast(image), faces)[0]
                pending.append(
                    dict(sample_id=sample.id, model_fingerprint=fingerprint, embedding=vector)
                )
            people[sample.person_id]["views"].append(unit(vector))
        if any(not p["views"] for p in people.values()):
            return []
        if pending:
            db.execute(insert(FaceEncoding).on_conflict_do_nothing(), pending)
            db.commit()
        return list(people.values())

    return load
