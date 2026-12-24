"""Reconstruct aligned method decisions from the saved run, never the live gallery."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import Experiment, ExperimentResult


def _control_decision(row: dict, threshold: float | None, expected: str) -> dict:
    decisions = row.get("decisions") or []
    decision = decisions[0] if len(decisions) == 1 else {}
    score = decision.get("score")
    candidate = decision.get("candidate_id")
    confirmed = row.get("confirmed_names")
    # Older image batches kept the winning score and ID but not the display name.
    # A below-threshold candidate must never be presented as a confirmed identity.
    if row.get("correct"):
        outcome = "correct"
    elif row.get("false_accept"):
        outcome = "false_accept"
    elif row.get("unknown"):
        outcome = "unknown_no_face" if decision.get("detected") is False else "unknown_rejected"
    elif not row.get("known"):
        outcome = "unclassified"
    elif (
        row.get("face_count", 0) > 1 and row.get("localization_protocol") == "single_face_presence"
    ):
        outcome = "multiple_faces"
    elif decision.get("detected") is False:
        outcome = (
            "no_face"
            if row.get("localization_protocol") == "image_identity_presence"
            else "unclassified"
        )
    elif confirmed is not None:
        outcome = "wrong_identity" if confirmed else "rejected"
    elif score is not None and threshold is not None:
        outcome = "wrong_identity" if score >= threshold else "rejected"
    else:
        outcome = "unclassified"
    name = None
    if confirmed:
        name = "、".join(confirmed)
    elif outcome == "correct":
        name = expected
    elif outcome in ("wrong_identity", "false_accept") and candidate is not None:
        name = f"ID {candidate}"
    return {"outcome": outcome, "predicted_name": name, "similarity": score}


def image_comparison(db: Session, record: Experiment) -> list[dict]:
    """One row per uploaded image, regardless of method count or results pagination."""
    config = record.config
    if (
        record.status != "completed"
        or config.get("kind") != "image_batch"
        or not config.get("comparison")
    ):
        return []
    detail = ExperimentResult.detail
    query = (
        select(
            ExperimentResult.id,
            ExperimentResult.item_index,
            ExperimentResult.scene,
            ExperimentResult.method,
            detail["filename"].as_string(),
            detail["expected_name"].as_string(),
            detail["predicted_name"].as_string(),
            detail["outcome"].as_string(),
            detail["similarity"].as_float(),
            detail["unknown"].as_integer(),
            detail["comparison"],
            detail["predictions"][0]["match"]["initial_similarity"].as_float(),
            detail["predictions"][0]["match"]["policy"].as_string(),
            detail["predictions"][0]["match"]["threshold"].as_float(),
            detail["predictions"][0]["match"]["primary_normalized_similarity"].as_float(),
            detail["predictions"][0]["match"]["auxiliary_normalized_similarity"].as_float(),
        )
        .where(ExperimentResult.experiment_id == record.id)
        .order_by(ExperimentResult.item_index)
    )
    images = {}
    for (
        result_id,
        index,
        scene,
        method,
        filename,
        expected,
        predicted,
        outcome,
        score,
        unknown,
        controls,
        initial_similarity,
        review_policy,
        review_threshold,
        primary_score,
        auxiliary_score,
    ) in db.execute(query):
        image = images.setdefault(
            index,
            {
                "item_index": index,
                "scene": scene,
                "filename": filename,
                "expected_name": expected,
                "methods": {},
            },
        )
        if unknown and outcome in ("no_face", "multiple_faces"):
            # No confirmed stranger is not a false acceptance, even on a detection miss.
            outcome = "unknown_no_face" if outcome == "no_face" else "unknown_rejected"
        image["methods"][method] = {
            "result_id": result_id,
            "outcome": outcome or "unclassified",
            "predicted_name": predicted,
            "similarity": score,
        }
        if initial_similarity is not None:
            image["methods"][method]["initial_similarity"] = initial_similarity
            if review_policy:
                image["methods"][method]["review_policy"] = review_policy
                image["methods"][method]["review_threshold"] = review_threshold
                if primary_score is not None:
                    image["methods"][method]["primary_score"] = primary_score
                    image["methods"][method]["auxiliary_score"] = auxiliary_score
        # Controls were saved only with the first chosen method.
        for key, row in (controls or {}).items():
            if key in config["comparison"]:
                image["methods"][key] = _control_decision(
                    row, config["comparison"][key].get("threshold"), expected
                )
    return list(images.values())
