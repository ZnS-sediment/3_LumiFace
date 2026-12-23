"""Conservative second pass for rejected, strongly backlit single-face queries."""

from collections.abc import Callable

import cv2
import numpy as np

from app.algorithms.face_detector import engine
from app.algorithms.face_recognizer import match, unit
from app.algorithms.light_analysis import analyze
from app.algorithms.metrics import iou

POLICY = "backlight-consensus-v1"
MIN_MARGIN = 0.10
MIN_ALIGNMENT_AGREEMENT = 0.80
STEP = "逆光复核：局部亮度标准化，原始与补偿模板双路核验"


def local_contrast(image: np.ndarray) -> np.ndarray:
    """Remove slow illumination changes, preserving the sign of local detail."""
    h, w = image.shape[:2]
    if max(h, w) > 1024:
        scale = 1024 / max(h, w)
        small = cv2.resize(
            image,
            (max(8, round(w * scale)), max(8, round(h * scale))),
            interpolation=cv2.INTER_AREA,
        )
        return cv2.resize(local_contrast(small), (w, h))
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
    sigma = max(1.0, min(gray.shape) / 40)
    detail = gray - cv2.GaussianBlur(gray, (0, 0), sigma)
    energy = cv2.GaussianBlur(detail * detail, (0, 0), sigma)
    normalized = 128 + 44 * detail / np.sqrt(energy + 1)
    return cv2.cvtColor(np.clip(normalized, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)


def _leader(result: dict) -> int | None:
    ranked = result["candidates"]
    if len(ranked) < 2 or ranked[0]["similarity"] - ranked[1]["similarity"] < MIN_MARGIN:
        return None
    return ranked[0]["person_id"]


def recheck(
    image: np.ndarray,
    predictions: list[dict],
    gallery: list[dict],
    threshold: float,
    load_references: Callable[[], list[dict]],
) -> bool:
    """Only replace a rejection after two aligned views and two rankings agree."""
    if len(predictions) != 1 or len(gallery) < 2:
        return False
    face = predictions[0]
    first = face["match"]
    if first["confirmed"]:
        return False
    h, w = image.shape[:2]
    scale = min(1.0, 512 / max(h, w))
    sample = (
        image
        if scale == 1
        else cv2.resize(
            image,
            (max(8, round(w * scale)), max(8, round(h * scale))),
            interpolation=cv2.INTER_AREA,
        )
    )
    if analyze(sample)["scene"] != "backlight":
        return False
    corrected = local_contrast(image)
    detected = engine.detect_faces(corrected)
    if len(detected) != 1 or iou(face["bbox"], detected[0]["bbox"]) < 0.5:
        return False
    a, b = engine.aligned_embeddings(corrected, [face, detected[0]])
    return consensus(face, a, b, gallery, threshold, load_references)


def consensus(
    face: dict,
    a: list | np.ndarray,
    b: list | np.ndarray,
    gallery: list[dict],
    threshold: float,
    load_references: Callable[[], list[dict]],
) -> bool:
    """Require two stable alignments and an unambiguous winner in both galleries."""
    first = face["match"]
    if first["confirmed"]:
        return False
    a, b = unit(a), unit(b)
    if float(a @ b) < MIN_ALIGNMENT_AGREEMENT:
        return False
    probe = unit(a + b)
    vote = match(probe, gallery, threshold, multi_view=True)
    leader = _leader(vote)
    if leader is None:
        return False

    # Select a reference per person, not a global list of samples: runners-up
    # must be different identities. This is a different score from the first pass.
    candidates = []
    references = load_references()
    if {p["id"] for p in references} != {p["id"] for p in gallery}:
        return False
    for person in references:
        best = max(person["views"], key=lambda v: float(probe @ v))
        candidates.append({"id": person["id"], "name": person["name"], "embedding": best})
    second = match(probe, candidates, threshold)
    if not second["confirmed"] or _leader(second) != leader:
        return False
    second.update(
        {
            "diagnostic": "逆光复核确认（双路候选一致）",
            "policy": POLICY,
            "initial_similarity": first["similarity"],
            "original_gallery_vote": vote["similarity"],
        }
    )
    face["match"] = second
    return True
