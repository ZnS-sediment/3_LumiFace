"""Per-result feature evidence: saved inference diagnostics or explicit historical replay."""

import copy
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.algorithms.enhancement import enhance
from app.algorithms.face_detector import engine, public_faces
from app.algorithms.face_recognizer import match
from app.algorithms.feature_display import build_feature_display
from app.algorithms.recognition import recognition_faces, ENHANCED_WEIGHT
from app.core.config import DATA
from app.core.errors import AppError
from app.models.entities import Dataset, Experiment, ExperimentResult
from app.schemas.contracts import EnhanceOptions
from app.services.images import decode, digest


def feature_summary(detail: dict) -> dict:
    saved = detail.get("deep_features")
    if saved is not None:
        faces = saved.get("faces", [])
        return {"origin": "captured", "available": bool(faces), "network": saved["network"],
                "dimensions": sorted({f["dimensions"] for f in faces}), "face_count": len(faces)}
    return {"origin": "not_saved", "available": bool(detail.get("predictions")),
            "dimensions": [], "face_count": len(detail.get("predictions", []))}


def experiment_features(db: Session, experiment_id: int, result_id: int) -> dict:
    record = db.get(Experiment, experiment_id)
    row = db.get(ExperimentResult, result_id)
    if record is None or row is None or row.experiment_id != experiment_id:
        raise AppError("结果不存在", 404)
    dataset = db.get(Dataset, record.dataset_id)
    if dataset is None or not 0 <= row.item_index < len(dataset.manifest["items"]):
        raise AppError("实验源图记录缺失，无法展示特征", 409)
    item = dataset.manifest["items"][row.item_index]
    path = DATA / "datasets" / dataset.directory / item["stored_file"]
    if not path.is_file():
        raise AppError("实验源图缺失，无法生成对齐预览", 409)
    image = decode(path.read_bytes())
    if digest(image) != item["digest"]:
        raise AppError("实验源图校验不一致，无法展示特征", 409)
    options = EnhanceOptions(**row.detail.get("parameters", record.config["parameters"][row.method]))
    processed, _ = enhance(image, options)
    reviewed = any(p.get("match", {}).get("initial_similarity") is not None
                   for p in row.detail.get("predictions", []))
    common = {"experiment_id": record.id, "result_id": row.id, "item_index": row.item_index,
              "filename": row.detail.get("filename", "样本 " + str(row.item_index + 1)),
              "method": row.method, "reviewed": reviewed}
    saved = row.detail.get("deep_features")
    if saved is not None:
        return {**common, "origin": "captured", "gallery_matches": True,
                "captured_at": row.detail.get("feature_captured_at"),
                "deep_features": copy.deepcopy(saved),
                "faces": public_faces(processed, row.detail.get("predictions", []))}
    # Missing historical evidence is never represented as the original output.
    expected = record.config.get("environment", {}).get("model", {}).get("fingerprint")
    engine.load()
    if not expected or expected != engine.fingerprint:
        raise AppError("当前模型与历史实验不一致，无法按原配置补充提取；请使用相同模型或新建测试", 409)
    method = row.method
    policy = record.config.get("recognition_policy", "processed-v1") if method != "original" else "processed-v1"
    if method == "robust" and record.config.get("recognition_parameters", {}).get(method, {}).get("mode") != "multiview-v1":
        raise AppError("历史识别策略不受当前特征展示支持，请新建测试", 409)
    weight = record.config.get("enhanced_feature_weight")
    faces = recognition_faces(image, processed, policy,
                              ENHANCED_WEIGHT if weight is None else weight,
                              enhancement_method=method)
    from app.services.experiments import gallery_digest
    from app.services.persons import gallery

    templates = gallery(db)
    gallery_matches = gallery_digest(templates) == record.config.get("gallery_digest")
    # A changed gallery cannot stand in for the historical candidate templates.
    if not gallery_matches:
        templates = []
    matches = [match(f["embedding"], templates, record.config["thresholds"][method],
                     multi_view=method == "robust") for f in faces]
    display = build_feature_display(faces, matches, templates, weights_fingerprint=engine.fingerprint,
                                    providers=engine.providers, multi_view=method == "robust")
    return {**common, "origin": "recomputed", "gallery_matches": gallery_matches,
            "recomputed_at": datetime.now(timezone.utc).isoformat(),
            "deep_features": display, "faces": public_faces(processed, faces)}
