"""Geometry, policy and experiment contracts; fixtures do not measure real accuracy."""

import json
import cv2
import numpy as np
import pytest

from app.algorithms.enhancement import enhance
from app.algorithms.face_recognizer import match
from app.algorithms.multiview import locate, weighted_crop
from app.schemas.contracts import EnhanceOptions
from test_api import enroll, photo, dataset_zip
from test_image_tests import detail, submit


def test_stretched_mirror_is_inverted_before_merging():
    corrected = np.zeros((80, 100, 3), np.uint8)
    face = {
        "bbox": [50.0, 15.0, 100.0, 55.0],
        "keypoints": [[59, 25], [89, 25], [74, 32], [64, 45], [84, 45]],
        "confidence": 0.8,
    }

    def detector(view):
        return [face, face] if view.shape[1] == 125 else []

    (recovered,) = locate(detector, corrected, [])
    assert recovered["bbox"] == pytest.approx([20, 15, 60, 55])
    assert recovered["keypoints"][0] == pytest.approx([28, 25])
    assert recovered["keypoints"][3] == pytest.approx([32, 45])
    assert recovered["detection_source"] == "profile_retry"
    assert locate(detector, corrected, [recovered]) == [recovered]


def test_eye_and_mouth_alignment_and_reference_support():
    from insightface.utils.face_align import arcface_dst

    image = np.random.default_rng(12).integers(0, 256, (112, 112, 3), np.uint8)
    for eyes in [True, False]:
        assert np.array_equal(weighted_crop(image, arcface_dst, favor_eyes=eyes), image)
    uncertain = arcface_dst.copy()
    uncertain[3:, 1] += 10
    assert not np.array_equal(
        weighted_crop(image, uncertain, favor_eyes=True),
        weighted_crop(image, uncertain, favor_eyes=False),
    )
    templates = [{"id": 1, "name": "A", "embedding": [1, 1], "references": [[1, 0], [0, 1]]}]
    assert not match([1, 0], templates, 0.8)["confirmed"]
    assert match([1, 0], templates, 0.8, multi_view=True)["confirmed"]
    assert not match([-1, 0], templates, 0.8, multi_view=True)["confirmed"]


@pytest.mark.parametrize(
    "condition", ["backlight", "uneven", "low_light", "overexposed", "colored_light"]
)
def test_robust_light(condition):
    image = np.full((112, 112, 3), 180, np.uint8)
    if condition == "backlight":
        image[28:84, 28:84] = 35
    elif condition == "uneven":
        image[:, :56] = 40
    elif condition == "low_light":
        image[:] = 25
    elif condition == "overexposed":
        image[:] = 225
    else:
        image[:] = [35, 85, 185]
    before = image.copy()
    output, steps = enhance(image, EnhanceOptions(method="robust"))
    assert np.array_equal(image, before)
    assert output.dtype == np.uint8 and output.shape == image.shape
    if condition == "colored_light":
        assert np.ptp(output.mean((0, 1))) < np.ptp(image.mean((0, 1)))
    elif condition == "overexposed":
        assert output.mean() < image.mean()
    elif condition == "low_light":
        assert output.mean() > image.mean()
    else:
        assert "局部照度补偿" in str(steps)


def test_new_scenes_and_controls_run_without_explicit_baseline(client, model):
    enroll(client)
    scenes = [
        "mask",
        "glasses",
        "profile",
        "looking_up",
        "looking_down",
        "colored_light",
        "overexposed",
        "uneven",
        "backlight",
        "low_light",
    ]
    labels = [
        {"filename": f"query/{i}.png", "person_id": 1, "scene": s} for i, s in enumerate(scenes)
    ]
    run = detail(client, submit(client, range(70, 80), labels, methods=["robust"]))
    assert run["status"] == "completed", run["error"]
    assert set(run["comparison"]) == {"arcface", "he_arcface"}
    for name, reference in run["comparison"].items():
        assert reference["overall"]["images"] == len(scenes)
        assert run["config"]["comparison"][name]["source"].startswith("https://")
        assert run["config"]["comparison"][name]["threshold"] == 0.45
        for scene in scenes:
            assert reference["scenes"][scene]["known"] == 1
            delta = run["summary"]["robust"]["vs_baseline"][name]["scenes"][scene]
            assert delta["confirmation_rate"] == 0 and delta["unknown_far"] is None
    rows = client.get(f"/api/experiment/{run['id']}/results").json()["data"]
    assert "embedding" not in json.dumps(rows)
    assert all(set(row["comparison"]) == set(run["comparison"]) for row in rows)
    assert all(row["predictions"][0]["feature_source"] == "multiview-v1" for row in rows)


def test_fixed_dataset_controls_are_real_separate_inferences(client, model, monkeypatch):
    enroll(client)
    did = client.post(
        "/api/dataset/import", files={"file": ("x.zip", dataset_zip(scene="mask"))}
    ).json()["data"]["id"]
    calls = []

    def equalize(channel):
        calls.append(channel.shape)
        return np.full_like(channel, 180)

    monkeypatch.setattr(cv2, "equalizeHist", equalize)
    result = detail(
        client, client.post("/api/experiment/run", json={"dataset_id": did, "methods": ["robust"]})
    )
    assert result["status"] == "completed", result["error"]
    assert calls == [(64, 64)]
    assert result["comparison"]["arcface"]["overall"]["correct"] == 1
    assert result["comparison"]["he_arcface"]["overall"]["correct"] == 0
    assert (
        result["summary"]["robust"]["vs_baseline"]["he_arcface"]["overall"]["confirmation_rate"]
        == 1
    )


@pytest.mark.parametrize("endpoint", ["verify", "identify"])
def test_default_identity_path_uses_multiview(client, model, endpoint):
    enroll(client)
    response = client.post(
        "/api/recognition/" + endpoint,
        data={"person_id": 1},
        files={"file": ("query.png", photo(71), "image/png")},
    )
    result = response.json()["data"]
    assert result["recognition_policy"] == "multiview-v1"
    assert result["confirmed"] and "embedding" not in json.dumps(result)
