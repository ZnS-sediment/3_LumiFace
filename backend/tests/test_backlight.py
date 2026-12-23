import copy

import numpy as np
import pytest
from sqlalchemy import select, func

from app.algorithms import backlight
from app.algorithms.face_recognizer import match
from app.database.session import SessionLocal
from app.models.entities import FaceEncoding
from app.services.backlight import reference_loader
from app.services.persons import gallery
from test_api import enroll
from test_image_tests import submit, detail


def scene():
    image = np.full((100, 100, 3), 235, np.uint8)
    image[25:75, 25:75] = 28
    return image


def fixture():
    normal = [
        dict(id=1, name="甲", embedding=[1.0, 0.0, 0.0]),
        dict(id=2, name="乙", embedding=[0.0, 1.0, 0.0]),
    ]
    corrected = [dict(id=p["id"], name=p["name"], views=[np.array(p["embedding"])]) for p in normal]
    face = dict(bbox=[8, 8, 56, 56], match=match([0, 0, 1], normal, 0.435))
    return normal, corrected, face


def test_consensus_requires_two_rankings_and_keeps_initial_score(model, monkeypatch):
    normal, corrected, face = fixture()
    monkeypatch.setattr(model, "aligned_embeddings", lambda im, faces: [[1, 0, 0]] * len(faces))
    assert backlight.recheck(scene(), [face], normal, 0.435, lambda: corrected)
    m = face["match"]
    assert m["person_id"] == 1 and m["initial_similarity"] == 0 and m["threshold"] == 0.435
    assert m["policy"] == backlight.POLICY
    assert "embedding" not in str(m)


@pytest.mark.parametrize(
    "reason", ["weak", "disagree", "missing", "ambiguous", "unstable", "confirmed"]
)
def test_retry_fails_closed(reason):
    normal, refs, face = fixture()
    a = b = [1, 0, 0]
    if reason == "weak":
        refs[0]["views"] = [np.array([0.3, 0, np.sqrt(0.91)])]
    if reason == "disagree":
        refs[0]["views"], refs[1]["views"] = refs[1]["views"], refs[0]["views"]
    if reason == "missing":
        refs.pop()
    if reason == "ambiguous":
        refs[1]["views"] = [np.array([0.99, 0, 0.14])]
    if reason == "unstable":
        b = [0, 1, 0]
    if reason == "confirmed":
        face["match"] = match([0, 1, 0], normal, 0.435)
    old = copy.deepcopy(face)
    assert not backlight.consensus(face, a, b, normal, 0.435, lambda: refs)
    assert face == old


def test_flat_scene_multiple_faces_and_unrelated_redetection_skip(model, monkeypatch):
    normal, _, face = fixture()

    def never():
        pytest.fail("unnecessary gallery load")

    assert not backlight.recheck(scene(), [face, face], normal, 0.435, never)
    assert not backlight.recheck(scene(), [face], normal[:1], 0.435, never)
    assert not backlight.recheck(np.full_like(scene(), 95), [face], normal, 0.435, never)
    monkeypatch.setattr(model, "detect_faces", lambda im: [{"bbox": [65, 65, 95, 95]}])
    assert not backlight.recheck(scene(), [face], normal, 0.435, never)


def test_derived_vectors_are_cached_and_versioned(client, model, monkeypatch):
    enroll(client)
    enroll(client, value=190, name="乙", capture="second")
    with SessionLocal() as db:
        g = gallery(db)
        load = reference_loader(db, g)
        assert db.scalar(select(func.count(FaceEncoding.sample_id))) == 0
        assert len(load()) == 2 and load() is load()
        assert db.scalar(select(func.count(FaceEncoding.sample_id))) == 2
        original = model.detect_faces
        monkeypatch.setattr(model, "detect_faces", lambda im: pytest.fail("cache miss"))
        assert len(reference_loader(db, g)()) == 2
        monkeypatch.setattr(model, "detect_faces", original)
        monkeypatch.setattr(model, "detection_size", 320)
        assert len(reference_loader(db, g)()) == 2
        assert db.scalar(select(func.count(FaceEncoding.sample_id))) == 4


def test_image_batch_records_retry_but_does_not_use_scene_label(client, model):
    enroll(client)
    r = detail(
        client,
        submit(
            client, [73], [dict(filename="query/0.png", person_id=1, scene="backlight")], ["robust"]
        ),
    )
    assert r["config"]["recognition_parameters"]["robust"]["backlight_retry"] == backlight.POLICY
    assert r["summary"]["robust"]["overall"]["correct"] == 1
    assert "initial_similarity" not in r["image_comparison"][0]["methods"]["robust"]
    assert set(r["comparison"]) == {"arcface", "he_arcface"}


def test_photometric_map_bounded_and_does_not_change_original():
    for im in [scene(), np.zeros((70, 1300, 3), np.uint8)]:
        old = im.copy()
        out = backlight.local_contrast(im)
        assert out.shape == im.shape and out.dtype == im.dtype and np.array_equal(old, im)


@pytest.mark.parametrize(
    "case",
    ["accept", "legacy", "weak", "other", "tie", "multiple", "moved", "first_disagrees"],
)
def test_color_retry_requires_same_face_unanimity_and_independent_threshold(model, monkeypatch, case):
    gallery, refs, face = fixture()
    # The gray view and initial probe agree but neither reaches the threshold.
    weak = [0.35, 0, np.sqrt(1 - 0.35**2)]
    probe = [0, 0.35, weak[2]] if case == "first_disagrees" else weak
    face["match"] = match(probe, gallery, 0.435, multi_view=True)
    old = copy.deepcopy(face)
    color = np.full_like(scene(), 99)
    color_vector = {"weak": weak, "other": [0, 1, 0], "tie": [1, 1, 0]}.get(case, [1, 0, 0])
    calls = []

    def detect(image):
        box = {"bbox": face["bbox"]}
        if image is color:
            calls.append("color")
            if case == "multiple":
                return [box, box]
            if case == "moved":
                return [{"bbox": [65, 65, 95, 95]}]
        return [box]

    monkeypatch.setattr(model, "detect_faces", detect)
    monkeypatch.setattr(
        model, "aligned_embeddings", lambda im, faces: [color_vector if im is color else weak] * len(faces)
    )
    policy = backlight.PREVIOUS_POLICY if case == "legacy" else backlight.POLICY
    accepted = backlight.recheck(
        scene(), [face], gallery, 0.435, lambda: refs, enhanced=color, policy=policy
    )
    assert calls == ([] if case in {"legacy", "first_disagrees"} else ["color"])
    if case == "accept":
        assert accepted and face["match"]["person_id"] == 1
        assert face["match"]["policy"] == backlight.POLICY
        assert face["match"]["initial_similarity"] == pytest.approx(0.35)
        assert face["match"]["normalized_similarity"] == pytest.approx(0.35)
        assert face["match"]["threshold"] == 0.435
        assert face["match"]["diagnostic"] == backlight.COLOR_STEP
    else:
        assert not accepted and face == old
