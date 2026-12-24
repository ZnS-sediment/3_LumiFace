import copy
import json

import numpy as np
import pytest
from sqlalchemy import func, select

from app.algorithms import dual_light
from app.algorithms.face_recognizer import match
from app.database.session import SessionLocal
from app.models.entities import FaceEncoding
from app.services.dual_light import reference_loader
from app.services.persons import gallery, delete_people
from test_api import enroll
from test_image_tests import detail, submit


def fixtures():
    g=[dict(id=1,name='A',embedding=[1,0,0]),dict(id=2,name='B',embedding=[0,1,0])]
    first=match([0,0,1],g,.435)
    v=[.4,0,np.sqrt(.84)]
    w=[.5,0,np.sqrt(.75)]
    return g,first,{'primary':[v,v],'auxiliary':[w,w]}


@pytest.mark.parametrize('case',['accept','weak_primary','weak_auxiliary','different','ambiguous','unstable','strict','confirmed','missing','single'])
def test_both_learned_spaces_must_pass_independently(case):
    g,first,vectors=fixtures()
    refs={'primary':copy.deepcopy(g),'auxiliary':copy.deepcopy(g)}
    threshold=.435
    if case in ('weak_primary','weak_auxiliary'):
        vectors[case.removeprefix('weak_')]=[[.34,0,np.sqrt(1-.34**2)]]*2
    if case=='different':vectors['auxiliary']=[[0,1,0]]*2
    if case=='ambiguous':refs['auxiliary'][1]['embedding']=[1,.001,0]
    if case=='unstable':vectors['primary'][1]=[0,1,0]
    if case=='strict':threshold=.9
    if case=='confirmed':first=match([1,0,0],g,.435)
    if case=='missing':refs.pop('primary')
    if case=='single':refs['primary']=refs['primary'][:1]
    saved=copy.deepcopy(first)
    result=dual_light.consensus(first,vectors,refs,threshold)
    assert first==saved
    if case=='accept':
        assert result['person_id']==1 and result['policy']==dual_light.POLICY
        assert result['similarity']==pytest.approx(.4)
        assert result['primary_normalized_similarity']==pytest.approx(.4)
        assert result['auxiliary_normalized_similarity']==pytest.approx(.5)
        assert result['threshold']==.35 and result['initial_threshold']==.435
        assert 'embedding' not in json.dumps(result)
    else:assert result is None


def test_missing_optional_model_does_not_load_references_or_promote_candidates(model):
    g,first,_=fixtures()
    face=dict(match=first,bbox=[8,8,56,56])
    def never():pytest.fail('unexpected reference load')
    assert not dual_light.recheck(np.full((64,64,3),25,np.uint8),[face],g,.435,never)
    assert face['match']==first


def test_retry_uses_two_alignments_and_keeps_identity_spaces_separate(model,monkeypatch):
    g,first,vectors=fixtures()
    face=dict(match=first,bbox=[8,8,56,56],keypoints=[[1,2]]*5)
    monkeypatch.setattr(model,'load_auxiliary',lambda:True)
    monkeypatch.setattr(model,'detect_faces',lambda im:[dict(bbox=face['bbox'],keypoints=face['keypoints'])])
    monkeypatch.setattr(model,'aligned_embeddings',lambda im,faces:vectors['primary'])
    monkeypatch.setattr(model,'auxiliary_embeddings',lambda im,faces:vectors['auxiliary'])
    assert dual_light.recheck(np.full((64,64,3),25,np.uint8),[face],g,.435,lambda:{'primary':g,'auxiliary':g})
    assert face['match']['confirmed'] and face['match']['person_id']==1


def test_auxiliary_cache_is_independent_and_deleted_with_people(client,model,monkeypatch):
    enroll(client)
    enroll(client,value=190,name='B',capture='second')
    monkeypatch.setattr(model,'load_auxiliary',lambda:True)
    monkeypatch.setattr(model,'auxiliary_fingerprint','unit-test-auxiliary')
    monkeypatch.setattr(model,'auxiliary_embeddings',lambda im,faces:[[1,0,0]]*len(faces))
    with SessionLocal() as db:
        g=gallery(db);load=reference_loader(db,g)
        refs=load()
        assert set(refs)=={'primary','auxiliary'}
        assert len(refs['primary'])==len(refs['auxiliary'])==2
        assert load() is refs
        assert db.scalar(select(func.count(FaceEncoding.sample_id)))==4
        monkeypatch.setattr(model,'auxiliary_embeddings',lambda *a:pytest.fail('cache miss'))
        assert len(reference_loader(db,g)()['auxiliary'])==2
        delete_people(db,[1,2])
        assert db.scalar(select(func.count(FaceEncoding.sample_id)))==0


def test_new_experiment_freezes_optional_model_availability(client,model):
    enroll(client)
    result=detail(client,submit(client,[71],methods=['robust']))
    assert result['status']=='completed',result['error']
    parameters=result['config']['recognition_parameters']['robust']['dual_light']
    assert parameters['available'] is False
    assert parameters['policy']==dual_light.POLICY
    assert parameters['normalized_threshold']==.35
