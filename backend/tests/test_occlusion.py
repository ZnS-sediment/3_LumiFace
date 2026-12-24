import copy
from types import SimpleNamespace

import numpy as np
import pytest
from sqlalchemy import func, select

from app.algorithms import occlusion
from app.algorithms.face_detector import FaceEngine
from app.algorithms.face_recognizer import match
from app.database.session import SessionLocal
from app.models.entities import FaceEncoding, FaceSample
from app.services.occlusion import reference_loader
from app.services.persons import gallery, delete_people
from test_api import enroll, photo
from test_image_tests import detail, submit


def fixtures():
    g = [dict(id=1, name='甲', embedding=[1, 0, 0]),
         dict(id=2, name='乙', embedding=[0, 1, 0])]
    first = match([.30, 0, np.sqrt(.91)], g, .435, multi_view=True)
    return g, first


@pytest.mark.parametrize('case', ['accept', 'weak_full', 'weak_region', 'ambiguous', 'disagree', 'confirmed', 'single', 'strict'])
def test_two_spaces_must_agree_and_pass_their_own_thresholds(case):
    g, first = fixtures()
    probe = [1, 0, 0]
    threshold = .435
    if case == 'weak_full':
        first = match([.19, 0, np.sqrt(1-.19**2)], g, threshold)
    elif case == 'weak_region':
        probe = [.4, 0, np.sqrt(.84)]
    elif case == 'ambiguous':
        g[1]['embedding'] = [1, .01, 0]
    elif case == 'disagree':
        probe = [0, 1, 0]
    elif case == 'confirmed':
        first = match([1, 0, 0], g, threshold)
    elif case == 'single':
        g = g[:1]
    elif case == 'strict':
        probe = [.8, 0, .6]
        threshold = .99
    saved = copy.deepcopy(first)
    result = occlusion.decision(first, probe, g, threshold)
    assert first == saved
    if case == 'accept':
        assert result['person_id'] == 1
        assert result['threshold'] == occlusion.REGION_THRESHOLD
        assert result['initial_similarity'] == pytest.approx(.3)
        assert result['initial_threshold'] == .435
        assert result['policy'] == occlusion.POLICY
    else:
        assert result is None


def test_symmetric_exclusion_preserves_eyes_and_does_not_modify_original():
    image = np.arange(112*112*3, dtype=np.uint8).reshape(112,112,3)
    saved = image.copy()
    masked = occlusion.upper_face(image)
    assert np.array_equal(image, saved)
    assert np.array_equal(masked[:64], image[:64])
    assert np.all(masked[64:] == 127)
    with pytest.raises(ValueError):
        occlusion.upper_face(image[:80])


def test_region_encoder_really_uses_model_features(model, monkeypatch):
    from insightface.utils.face_align import arcface_dst
    calls = []
    def extract(crops):
        calls.extend(crops)
        return [[3.,4.,0.] for _ in crops]
    monkeypatch.setattr(model, '_app', SimpleNamespace(models={'recognition': SimpleNamespace(get_feat=extract)}))
    face = dict(keypoints=arcface_dst.tolist())
    output = FaceEngine.regional_embeddings(model, np.full((112,112,3),55,np.uint8), [face])
    assert output[0] == pytest.approx([.6,.8,0])
    assert len(calls)==1 and np.all(calls[0][64:]==127)
    assert np.all(calls[0][:64]==55)
    assert FaceEngine.regional_embeddings(model, np.zeros((112,112,3),np.uint8), []) == []


def test_references_cached_by_model_and_deleted_with_person(client, model, monkeypatch):
    enroll(client)
    enroll(client, value=190, name='乙', capture='second')
    with SessionLocal() as db:
        g = gallery(db)
        samples = [copy.deepcopy(s.embedding) for s in db.scalars(select(FaceSample))]
        load = reference_loader(db,g)
        assert len(load())==2 and load() is load()
        assert db.scalar(select(func.count(FaceEncoding.sample_id)))==2
        monkeypatch.setattr(model, 'regional_embeddings', lambda *args: pytest.fail('cache miss'))
        assert len(reference_loader(db,g)())==2
        assert [s.embedding for s in db.scalars(select(FaceSample))]==samples
        delete_people(db,[1,2])
        assert db.scalar(select(func.count(FaceEncoding.sample_id)))==0


@pytest.mark.parametrize('target', [None, 1, 2])
def test_live_api_recheck_respects_verification_target_and_hides_features(client, model, monkeypatch, target):
    from app.api import routes
    enroll(client)
    enroll(client,value=190,name='乙',capture='second')
    g, first = fixtures()
    face = {**model.infer(np.full((64,64,3),71,np.uint8))[0], 'embedding': [.3,0,np.sqrt(.91)]}
    monkeypatch.setattr(routes,'recognition_faces',lambda *a,**kw:[face])
    monkeypatch.setattr(model,'aligned_embeddings',lambda image,faces:[face['embedding'] for _ in faces])
    url = '/api/recognition/identify' if target is None else '/api/recognition/verify'
    response = client.post(url,data={} if target is None else {'person_id':target},
                           files={'file':('query.png',photo(71),'image/png')})
    assert response.status_code==200,response.text
    result=response.json()['data']
    assert result['confirmed'] == (target!=2)
    if target!=2:
        assert result['person_id']==1 and result['threshold']==occlusion.REGION_THRESHOLD
        assert result['face_matches'][0]['initial_similarity']==pytest.approx(.3)
        assert occlusion.STEP in result['steps']
    assert 'embedding' not in response.text


def test_new_experiment_freezes_policy_and_hat_scene(client, model):
    enroll(client)
    result=detail(client,submit(client,[71],[dict(filename='query/0.png',person_id=1,scene='hat')],['robust']))
    assert result['status']=='completed',result['error']
    assert result['config']['recognition_parameters']['robust']['occlusion_retry']==occlusion.POLICY
    assert result['summary']['robust']['scenes']['hat']['known']==1


def test_missing_reference_identity_keeps_rejection(model, monkeypatch):
    monkeypatch.setattr(model,'aligned_embeddings',lambda image,faces:[[.3,0,np.sqrt(.91)] for _ in faces])
    g,first=fixtures()
    predictions=[dict(match=copy.deepcopy(first))]
    assert not occlusion.recheck(np.zeros((112,112,3),np.uint8),predictions,g,.435,lambda:g[:1])
    assert predictions[0]['match']==first

def test_original_vote_rescues_without_loading_regional_gallery(model, monkeypatch):
    g, first = fixtures()
    face = dict(match=first)
    monkeypatch.setattr(model, 'aligned_embeddings', lambda image, faces: [[1., 0., 0.] for _ in faces])
    def never():
        pytest.fail('unnecessary regional features')
    assert occlusion.recheck(np.zeros((112,112,3),np.uint8), [face], g, .435, never)
    assert face['match']['policy'] == occlusion.ORIGINAL_POLICY
    assert face['match']['threshold'] == .435
    assert face['match']['initial_similarity'] == pytest.approx(.3)


def test_corrupt_reference_does_not_write_partial_cache(client, model):
    from app.core.config import DATA
    from app.core.errors import AppError
    enroll(client)
    enroll(client,value=190,name='乙',capture='second')
    with SessionLocal() as db:
        g=gallery(db)
        samples=list(db.scalars(select(FaceSample).order_by(FaceSample.id)))
        (DATA/'samples'/samples[1].path).write_bytes(photo(191))
        with pytest.raises(AppError, match='校验不一致'):
            reference_loader(db,g)()
        assert db.scalar(select(func.count(FaceEncoding.sample_id)))==0


def test_regional_cache_changes_with_geometry(client, model, monkeypatch):
    enroll(client)
    with SessionLocal() as db:
        g=gallery(db)
        reference_loader(db,g)()
        monkeypatch.setattr(model,'detection_size',320)
        reference_loader(db,g)()
        assert db.scalar(select(func.count(FaceEncoding.sample_id)))==2
