"""Wrong-picture comparisons use all saved rows, without changing recognition."""

from sqlalchemy import select

from app.database.session import SessionLocal
from app.models.entities import ExperimentResult
from test_api import enroll
from test_image_tests import detail, submit


def test_aligned_control_decisions_and_unknown_handling(client, model):
    enroll(client)
    labels = [
        {"filename": f"query/{i}.png", "person_id": 1 if i < 3 else None, "scene": "mask"}
        for i in range(5)
    ]
    run = detail(client, submit(client, [70, 180, 0, 75, 185], labels, ["original", "gamma"]))
    images = run["image_comparison"]
    assert run["total"] == 10 and len(images) == 5
    assert all(set(r["methods"]) == {"original", "gamma", "arcface", "he_arcface"} for r in images)
    for key in ["original", "arcface", "he_arcface"]:
        assert [r["methods"][key]["outcome"] for r in images] == [
            "correct",
            "rejected",
            "no_face",
            "false_accept",
            "unknown_rejected",
        ]
        assert images[3]["methods"][key]["predicted_name"] == "测试人员"
        assert images[1]["methods"][key]["similarity"] == 0
    assert images[2]["methods"]["arcface"]["similarity"] is None
    assert images[1]["methods"]["arcface"]["predicted_name"] is None
    assert "image_comparison" not in client.get("/api/experiment").json()["data"][0]
    assert "embedding" not in str(images)


def test_old_run_uses_frozen_scores_not_current_names_or_live_model(client, model):
    enroll(client)
    enroll(client, value=180, name="另一人", capture="second")
    run = detail(client, submit(client, [190, 70]))
    assert run["image_comparison"][0]["methods"]["arcface"]["predicted_name"] == "另一人"
    with SessionLocal() as db:
        row = db.scalar(select(ExperimentResult).where(ExperimentResult.item_index == 0))
        saved = row.detail["comparison"]
        for d in saved.values():
            del d["confirmed_names"], d["face_count"]
        saved["he_arcface"]["decisions"][0]["score"] = 0.44
        saved["arcface"]["decisions"][0]["score"] = 0.45
        db.add(
            ExperimentResult(
                experiment_id=run["id"],
                method="original",
                scene="normal",
                item_index=57,
                detail={**row.detail, "comparison": saved, "filename": "late.png"},
            )
        )
        db.commit()
    fresh = client.get(f"/api/experiment/{run['id']}").json()["data"]
    late = fresh["image_comparison"][-1]
    assert late["filename"] == "late.png" and late["item_index"] == 57
    assert late["methods"]["arcface"]["outcome"] == "wrong_identity"
    assert late["methods"]["arcface"]["predicted_name"] == "ID 2"
    assert late["methods"]["he_arcface"]["outcome"] == "rejected"
    assert late["methods"]["he_arcface"]["predicted_name"] is None
    assert fresh["summary"] == run["summary"]


def test_unknown_missed_detection_is_not_a_false_accept(client, model):
    enroll(client)
    run = detail(client, submit(client, [0], [{"filename": "query/0.png", "person_id": None}]))
    assert all(
        d["outcome"] == "unknown_no_face" for d in run["image_comparison"][0]["methods"].values()
    )
    assert run["comparison"]["arcface"]["overall"]["unknown_far"] == 0
