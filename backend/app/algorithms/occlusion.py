"""Upper-face ArcFace consensus for rejected queries; never fills hidden pixels."""

from collections.abc import Callable

import numpy as np

from app.algorithms.face_detector import engine
from app.algorithms.face_recognizer import match, unit

POLICY = "upper-face-consensus-v1"
ORIGINAL_POLICY = "original-feature-consensus-v1"
MIN_FULL_SIMILARITY = 0.20
MIN_FULL_MARGIN = 0.02
REGION_THRESHOLD = 0.50
MIN_REGION_MARGIN = 0.10
STEP = "遮挡复核：原图或上半脸深度特征与初次候选一致后确认"


def upper_face(crop: np.ndarray) -> np.ndarray:
    """Apply the same fixed exclusion to both reference and query aligned crops."""
    if crop.shape != (112, 112, 3) or crop.dtype != np.uint8:
        raise ValueError("Upper-face input must be a uint8 112x112 BGR crop")
    result = crop.copy()
    result[64:] = 127
    return result


def decision(first: dict, vector: list | np.ndarray, references: list[dict], threshold: float) -> dict | None:
    """An unambiguous full-face candidate must also win in the regional space."""
    candidates = first["candidates"]
    if first["confirmed"] or len(candidates) < 2 or len(references) < 2:
        return None
    if (candidates[0]["similarity"] < MIN_FULL_SIMILARITY
            or candidates[0]["similarity"] - candidates[1]["similarity"] < MIN_FULL_MARGIN):
        return None
    second = match(vector, references, max(REGION_THRESHOLD, threshold), multi_view=True)
    ranked = second["candidates"]
    if (not second["confirmed"] or len(ranked) < 2
            or ranked[0]["person_id"] != candidates[0]["person_id"]
            or ranked[0]["similarity"] - ranked[1]["similarity"] < MIN_REGION_MARGIN):
        return None
    second.update(
        policy=POLICY,
        initial_similarity=first["similarity"],
        initial_threshold=first["threshold"],
        regional_similarity=second["similarity"],
        diagnostic="遮挡复核确认（全脸与上半脸候选一致）",
    )
    return second


def recheck(image: np.ndarray, predictions: list[dict], gallery: list[dict], threshold: float,
            load_references: Callable[[], list[dict]]) -> bool:
    """Run only on rejected faces and without reading scene or identity labels."""
    if len(gallery) < 2:
        return False
    eligible = []
    for face in predictions:
        first = face["match"]
        ranked = first["candidates"]
        if (not first["confirmed"] and len(ranked) >= 2
                and ranked[0]["similarity"] >= MIN_FULL_SIMILARITY
                and ranked[0]["similarity"] - ranked[1]["similarity"] >= MIN_FULL_MARGIN):
            eligible.append(face)
    if not eligible:
        return False
    changed = False
    raw_vectors = engine.aligned_embeddings(image, eligible)
    if len(raw_vectors) != len(eligible):
        raise ValueError("Invalid original feature count")
    remaining = []
    for face, vector in zip(eligible, raw_vectors, strict=True):
        first = face["match"]
        raw = match(vector, gallery, threshold, multi_view=True)
        ranked = raw["candidates"]
        if (raw["confirmed"] and len(ranked) >= 2
                and ranked[0]["person_id"] == first["candidates"][0]["person_id"]
                and ranked[0]["similarity"] - ranked[1]["similarity"] >= MIN_REGION_MARGIN):
            raw.update(policy=ORIGINAL_POLICY, initial_similarity=first["similarity"],
                       initial_threshold=first["threshold"], diagnostic="原图深度特征复核确认（候选一致）")
            face["match"] = raw
            changed = True
        else:
            remaining.append(face)
    eligible = remaining
    if not eligible:
        return changed
    references = load_references()
    if {p["id"] for p in references} != {p["id"] for p in gallery}:
        return changed
    vectors = engine.regional_embeddings(image, eligible)
    if len(vectors) != len(eligible):
        raise ValueError("Invalid regional feature count")
    for face, vector in zip(eligible, vectors, strict=True):
        result = decision(face["match"], unit(vector), references, threshold)
        if result is not None:
            face["match"] = result
            changed = True
    return changed
