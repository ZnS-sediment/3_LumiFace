"""Image-only detection retries and alignment for the robust recognition path."""

import cv2
import numpy as np

from app.algorithms.metrics import iou


def locate(detector, corrected: np.ndarray, original_faces: list[dict]) -> list[dict]:
    """Keep original landmarks; map all additional detections back before NMS."""
    h, w = corrected.shape[:2]
    found = list(original_faces)
    # Widen profiles and lengthen vertically foreshortened faces. Mirror the
    # profile view to expose the other orientation to the detector as well.
    for source, sx, sy, flip in (
        ("corrected", 1.0, 1.0, False),
        ("profile_retry", 1.25, 1.0, True),
        ("pitch_retry", 1.0, 1.25, False),
    ):
        view = corrected
        if sx != 1 or sy != 1:
            scale = min(1.0, 1280 / max(w * sx, h * sy))
            view = cv2.resize(
                corrected, (max(8, round(w * sx * scale)), max(8, round(h * sy * scale)))
            )
        if flip:
            view = cv2.flip(view, 1)
        vh, vw = view.shape[:2]
        for face in detector(view):
            box = np.array(face["bbox"], dtype=float).reshape(2, 2)
            points = np.array(face["keypoints"], dtype=float)
            if flip:
                box[:, 0] = vw - box[::-1, 0]
                points[:, 0] = vw - 1 - points[:, 0]
                points = points[[1, 0, 2, 4, 3]]
            ratio = [w / vw, h / vh]
            bbox = (box * ratio).ravel().tolist()
            if any(iou(bbox, other["bbox"]) >= 0.3 for other in found):
                continue
            found.append(
                {
                    **face,
                    "bbox": bbox,
                    "keypoints": (points * ratio).tolist(),
                    "detection_source": source,
                }
            )
    return found


def weighted_crop(image: np.ndarray, landmarks: np.ndarray, *, favor_eyes: bool) -> np.ndarray:
    """Two similarity fits limit drift from uncertain mouth or eye landmarks."""
    from insightface.utils.face_align import arcface_dst

    weights = np.array([3, 3, 2, 1, 1] if favor_eyes else [1, 1, 2, 3, 3])
    src = np.average(landmarks, axis=0, weights=weights)
    dst = np.average(arcface_dst, axis=0, weights=weights)
    x, y = (landmarks - src).T
    u, v = (arcface_dst - dst).T
    denom = max(float(weights @ (x * x + y * y)), 1e-6)
    a = weights @ (x * u + y * v) / denom
    b = weights @ (x * v - y * u) / denom
    linear = np.array([[a, -b], [b, a]])
    matrix = np.column_stack((linear, dst - linear @ src))
    return cv2.warpAffine(image, matrix, (112, 112))
