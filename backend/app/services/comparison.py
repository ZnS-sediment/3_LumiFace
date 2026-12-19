"""Local query-side controls. Neither model inference nor matching sees labels."""

import time
import cv2
from app.algorithms.face_detector import engine
from app.algorithms.face_recognizer import match
from app.algorithms.metrics import aggregate, score_image

BASELINES = {
    "arcface": {
        "label": "原图 ArcFace",
        "source": "https://arxiv.org/abs/1801.07698",
    },
    "he_arcface": {
        "label": "全局直方图均衡化 + ArcFace",
        "source": "https://docs.opencv.org/4.x/d5/daf/tutorial_py_histogram_equalization.html",
    },
}


def predictions(faces, templates, threshold, *, multi_view=False):
    return [
        {k: v for k, v in face.items() if k != "embedding"}
        | {"match": match(face["embedding"], templates, threshold, multi_view=multi_view)}
        for face in faces
    ]


def controls(image, raw_faces, raw_ms, templates, config, truth):
    rows = {}
    for key, spec in config["comparison"].items():
        start = time.perf_counter()
        if key == "arcface":
            faces = raw_faces
        elif key == "he_arcface":
            ycc = cv2.cvtColor(image, cv2.COLOR_BGR2YCrCb)
            ycc[:, :, 0] = cv2.equalizeHist(ycc[:, :, 0])
            corrected = cv2.cvtColor(ycc, cv2.COLOR_YCrCb2BGR)
            detected = engine.detect_faces(corrected)
            vectors = engine.aligned_embeddings(corrected, detected)
            faces = [{**f, "embedding": v} for f, v in zip(detected, vectors, strict=True)]
        else:
            raise ValueError(f"Unknown baseline: {key}")
        matches = predictions(faces, templates, spec["threshold"])
        elapsed = (time.perf_counter() - start) * 1000 + (raw_ms if key == "arcface" else 0)
        row = score_image(truth, matches, elapsed, config["localization_protocol"])
        if config.get("kind") == "image_batch":
            # Preserve actual confirmations, not just the closest candidate.
            row["face_count"] = len(matches)
            row["confirmed_names"] = list(dict.fromkeys(
                face["match"]["name"] for face in matches if face["match"]["confirmed"]
            ))
        # Keep per-subject scores and decisions for calibration without duplicating face crops.
        del row["predictions"]
        rows[key] = row
    return rows


def summarize(rows, scenes):
    return {
        "overall": aggregate([r for _, r in rows]),
        "scenes": {s: aggregate([r for scene, r in rows if scene == s]) for s in scenes},
    }


def differences(stats, references):
    def delta(value, base):
        return None if value is None or base is None else value - base

    def compare(a, b):
        return {k: delta(a[k], b[k]) for k in ("confirmation_rate", "unknown_far", "mean_ms")}

    return {
        key: {
            "overall": compare(stats["overall"], ref["overall"]),
            "scenes": {s: compare(row, ref["scenes"][s]) for s, row in stats["scenes"].items()},
        }
        for key, ref in references.items()
    }
