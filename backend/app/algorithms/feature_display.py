"""Visual diagnostics derived from the actual matching vectors, without raw exports."""

import hashlib
import math

import numpy as np

from app.algorithms.face_recognizer import REFERENCE_WEIGHT, unit
from app.core.config import RECOGNITION_BACKBONE
from app.services.images import data_url

POLICY = "deep-feature-display-v1"
NETWORKS = {"glintr100": "ResNet100 / ArcFace", "w600k_r50": "ResNet50 / ArcFace"}
SOURCES = {
    "multiview-v1": "原图与多视图深度特征融合",
    "face_local_mirror": "原图、局部增强与镜像深度特征融合",
    "original_enhanced_fusion": "原图与增强图深度特征融合",
    "enhanced_detection": "增强图中的人脸深度特征",
}


def _heatmap(vector: np.ndarray, limit: float, columns: int) -> str:
    """Signed per-coordinate color encoding; this is not a spatial activation map."""
    scaled = np.clip(vector / limit, -1, 1)
    # OpenCV BGR colors: negative orange, zero pale gray, positive blue.
    zero = np.array([246, 244, 240], dtype=np.float32)
    negative = np.array([62, 132, 217], dtype=np.float32)
    positive = np.array([190, 106, 36], dtype=np.float32)
    endpoint = np.where(scaled[:, None] >= 0, positive, negative)
    colors = np.rint(zero + np.abs(scaled[:, None]) * (endpoint - zero)).astype(np.uint8)
    rows = math.ceil(len(vector) / columns)
    pixels = np.full((rows * columns, 3), 255, dtype=np.uint8)
    pixels[:len(vector)] = colors
    return data_url(pixels.reshape(rows, columns, 3))


def build_feature_display(faces: list[dict], primary_matches: list[dict], gallery: list[dict],
                          *, weights_fingerprint: str | None, providers: list[str],
                          multi_view: bool = False) -> dict:
    """Use main-branch vectors already computed for matching; run no extra inference.

    Retry decisions can use a different representation. This view explicitly
    describes the main branch and keeps its scores separate from the final vote.
    """
    if len(faces) != len(primary_matches):
        raise ValueError("Feature display face and match counts differ")
    templates = {person["id"]: person for person in gallery}
    result = []
    for index, (face, decision) in enumerate(zip(faces, primary_matches, strict=True)):
        probe = unit(face["embedding"])
        ranked = decision["candidates"]
        candidate = templates.get(ranked[0]["person_id"]) if ranked else None
        template = unit(candidate["embedding"]) if candidate else None
        if template is not None and len(template) != len(probe):
            raise ValueError("Feature display vector dimensions differ")
        limit = max(float(np.max(np.abs(probe))),
                    float(np.max(np.abs(template))) if template is not None else 0.0, 1e-8)
        columns = min(32, max(1, math.ceil(math.sqrt(len(probe) * 2))))
        row = {
            "face_index": index,
            "dimensions": len(probe),
            "columns": columns,
            "rows": math.ceil(len(probe) / columns),
            "normalization": "L2",
            "vector_norm": float(np.linalg.norm(probe)),
            "vector_signature": hashlib.sha256(probe.astype('<f4').tobytes()).hexdigest()[:16],
            "source": SOURCES.get(face.get("feature_source"), "人脸图像经识别网络自动提取"),
            "color_limit": limit,
            "query_map": _heatmap(probe, limit, columns),
            "candidate": None,
        }
        if candidate is not None:
            cosine = float(np.clip(probe @ template, -1, 1))
            references = candidate.get("references", [])
            closest = (max(float(np.clip(probe @ unit(v), -1, 1)) for v in references)
                       if references else None)
            row["candidate"] = {
                "person_id": candidate["id"],
                "name": candidate["name"],
                "template_map": _heatmap(template, limit, columns),
                "template_cosine": cosine,
                "closest_reference_cosine": closest,
                "main_branch_score": ranked[0]["similarity"],
                "reference_weight": REFERENCE_WEIGHT if multi_view and closest is not None else 0.0,
                "main_branch_confirmed": decision["confirmed"],
            }
        result.append(row)
    return {
        "policy": POLICY,
        "network": NETWORKS[RECOGNITION_BACKBONE],
        "backbone": RECOGNITION_BACKBONE,
        "detector": "SCRFD",
        "input_size": [112, 112],
        "runtime": "ONNX Runtime",
        "providers": providers,
        "weights_fingerprint": weights_fingerprint,
        "weight_source": "预训练权重",
        "landmark_role": "自动预测五点用于几何对齐，身份匹配使用深度特征",
        "map_semantics": "每格对应特征向量的一维；颜色表示数值正负与大小，不对应脸部位置",
        "faces": result,
    }
