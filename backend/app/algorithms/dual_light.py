"""Complementary learned encoders verify illumination-normalized rejected faces."""

from collections.abc import Callable

import numpy as np

from app.algorithms.backlight import local_contrast
from app.algorithms.face_detector import engine
from app.algorithms.face_recognizer import match, unit
from app.algorithms.light_analysis import analyze
from app.algorithms.metrics import iou
from app.core.config import DEFAULT_THRESHOLD

POLICY = "dual-light-consensus-v1"
THRESHOLD = 0.35
MIN_MARGIN = 0.10
MIN_ALIGNMENT_AGREEMENT = 0.90
STEP = "光照侧脸复核：ResNet100 与 ResNet50 独立提取特征，双模型一致确认"


def parameters() -> dict:
    return {"policy": POLICY, "normalized_threshold": THRESHOLD, "minimum_margin": MIN_MARGIN,
            "alignment_agreement": MIN_ALIGNMENT_AGREEMENT, "normalization": "backlight-local-contrast-v1",
            "encoders": ["glintr100", "w600k_r50"]}


def consensus(first: dict, vectors: dict[str, list], references: dict[str, list[dict]],
              threshold: float) -> dict | None:
    """Both encoders must independently pass in their own normalized feature space."""
    if first["confirmed"] or threshold > DEFAULT_THRESHOLD:
        return None
    required = THRESHOLD
    votes = {}
    for name in ("primary", "auxiliary"):
        pair, gallery = vectors.get(name, []), references.get(name, [])
        if len(pair) != 2 or len(gallery) < 2:
            return None
        a, b = unit(pair[0]), unit(pair[1])
        if float(a @ b) < MIN_ALIGNMENT_AGREEMENT:
            return None
        vote = match(unit(a + b), gallery, required, multi_view=True)
        ranked = vote["candidates"]
        if (not vote["confirmed"] or len(ranked) < 2
                or ranked[0]["similarity"] - ranked[1]["similarity"] < MIN_MARGIN):
            return None
        votes[name] = vote
    if votes["primary"]["person_id"] != votes["auxiliary"]["person_id"]:
        return None
    # Report the weaker of the two scores, never cherry-pick the larger result.
    result = min(votes.values(), key=lambda v: v["similarity"]).copy()
    result.update(policy=POLICY, initial_similarity=first["similarity"], initial_threshold=first["threshold"],
                  primary_normalized_similarity=votes["primary"]["similarity"],
                  auxiliary_normalized_similarity=votes["auxiliary"]["similarity"],
                  diagnostic="光照侧脸复核确认（双模型一致）")
    return result


def recheck(image: np.ndarray, predictions: list[dict], gallery: list[dict], threshold: float,
            load_references: Callable[[], dict[str, list[dict]]]) -> bool:
    if len(predictions) != 1 or len(gallery) < 2 or threshold > DEFAULT_THRESHOLD:
        return False
    face = predictions[0]
    if face["match"]["confirmed"]:
        return False
    # Image statistics only, never filenames, scenario labels or expected identities.
    if analyze(image)["scene"] not in {"low_light", "backlight", "overexposed", "uneven"}:
        return False
    if not engine.load_auxiliary():
        return False
    corrected = local_contrast(image)
    detected = engine.detect_faces(corrected)
    if len(detected) != 1 or iou(face["bbox"], detected[0]["bbox"]) < 0.5:
        return False
    references = load_references()
    expected = {p["id"] for p in gallery}
    if any({p["id"] for p in references.get(name, [])} != expected for name in ("primary", "auxiliary")):
        return False
    alignments = [face, detected[0]]
    vectors = {"primary": engine.aligned_embeddings(corrected, alignments),
               "auxiliary": engine.auxiliary_embeddings(corrected, alignments)}
    result = consensus(face["match"], vectors, references, threshold)
    if result is None:
        return False
    face["match"] = result
    return True
