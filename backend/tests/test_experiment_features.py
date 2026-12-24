import copy
import json

import pytest

from app.algorithms.face_detector import engine
from app.core.config import DATA
from app.database.session import SessionLocal
from app.models.entities import Dataset, Experiment, ExperimentResult, Person
from test_api import enroll, photo
from test_image_tests import detail, submit


def make_run(client):
    enroll(client)
    run=detail(client,submit(client,[71],methods=['original']))
    assert run['status']=='completed',run['error']
    row=client.get(f"/api/experiment/{run['id']}/results").json()['data'][0]
    return run,row


def drop_evidence(row_id):
    with SessionLocal() as db:
        row=db.get(ExperimentResult,row_id)
        values=copy.deepcopy(row.detail)
        values.pop('deep_features',None)
        values.pop('feature_captured_at',None)
        row.detail=values
        db.commit()


def test_each_new_result_saves_real_feature_evidence_and_paged_list_stays_small(client,model,monkeypatch):
    run,row=make_run(client)
    assert row['feature_extraction']['origin']=='captured'
    assert row['feature_extraction']['dimensions']==[3]
    assert 'deep_features' not in row
    with SessionLocal() as db:
        saved=copy.deepcopy(db.get(ExperimentResult,row['id']).detail['deep_features'])
    monkeypatch.setattr(engine,'infer',lambda *args:pytest.fail('saved feature evidence must not rerun model'))
    monkeypatch.setattr(engine,'load',lambda:pytest.fail('saved features must work without current model'))
    response=client.get(f"/api/experiment/{run['id']}/features/{row['id']}")
    assert response.status_code==200,response.text
    result=response.json()['data']
    assert result['origin']=='captured'
    assert result['deep_features']==saved
    assert result['deep_features']['faces'][0]['dimensions']==3
    assert result['faces'][0]['aligned_crop'].startswith('data:image/png;')
    assert result['captured_at']
    assert 'embedding' not in response.text


def test_historical_missing_evidence_is_explicitly_recomputed_without_rewriting_results(client,model):
    run,row=make_run(client)
    drop_evidence(row['id'])
    with SessionLocal() as db:
        before_summary=copy.deepcopy(db.get(Experiment,run['id']).summary)
        before_detail=copy.deepcopy(db.get(ExperimentResult,row['id']).detail)
    response=client.get(f"/api/experiment/{run['id']}/features/{row['id']}")
    assert response.status_code==200,response.text
    value=response.json()['data']
    assert value['origin']=='recomputed' and value['gallery_matches']
    assert value['deep_features']['faces'][0]['dimensions']==3
    assert value['deep_features']['faces'][0]['candidate']['name']=='测试人员'
    with SessionLocal() as db:
        assert db.get(Experiment,run['id']).summary==before_summary
        assert db.get(ExperimentResult,row['id']).detail==before_detail


def test_changed_gallery_does_not_substitute_a_new_template_for_historical_one(client,model):
    run,row=make_run(client)
    drop_evidence(row['id'])
    with SessionLocal() as db:
        db.get(Person,1).name='更名后'
        db.commit()
    response=client.get(f"/api/experiment/{run['id']}/features/{row['id']}")
    assert response.status_code==200,response.text
    result=response.json()['data']
    assert result['gallery_matches'] is False
    assert result['deep_features']['faces'][0]['candidate'] is None
    assert result['deep_features']['faces'][0]['query_map']


def test_model_mismatch_cannot_be_passed_off_as_historical_feature_evidence(client,model):
    run,row=make_run(client)
    drop_evidence(row['id'])
    with SessionLocal() as db:
        record=db.get(Experiment,run['id'])
        config=copy.deepcopy(record.config)
        config['environment']['model']['fingerprint']='a-different-model'
        record.config=config
        db.commit()
    response=client.get(f"/api/experiment/{run['id']}/features/{row['id']}")
    assert response.status_code==409
    assert '模型与历史实验不一致' in response.json()['message']


def test_saved_features_survive_gallery_changes_without_relabeling_original_template(client,model):
    run,row=make_run(client)
    with SessionLocal() as db:
        db.get(Person,1).name='新名字'
        db.commit()
    response=client.get(f"/api/experiment/{run['id']}/features/{row['id']}")
    assert response.status_code==200,response.text
    assert response.json()['data']['deep_features']['faces'][0]['candidate']['name']=='测试人员'


def test_feature_route_checks_experiment_ownership_and_source_digest(client,model):
    run,row=make_run(client)
    assert client.get(f"/api/experiment/{run['id']+1}/features/{row['id']}").status_code==404
    assert client.get(f"/api/experiment/{run['id']}/features/999999").status_code==404
    with SessionLocal() as db:
        record=db.get(Experiment,run['id'])
        dataset=db.get(Dataset,record.dataset_id)
        item=dataset.manifest['items'][0]
        (DATA/'datasets'/dataset.directory/item['stored_file']).write_bytes(photo(72))
    response=client.get(f"/api/experiment/{run['id']}/features/{row['id']}")
    assert response.status_code==409
    assert '源图校验不一致' in response.json()['message']


def test_no_face_result_does_not_claim_feature_extraction(client,model):
    enroll(client)
    run=detail(client,submit(client,[0],methods=['original']))
    row=client.get(f"/api/experiment/{run['id']}/results").json()['data'][0]
    assert row['feature_extraction']['available'] is False
    assert row['feature_extraction']['dimensions']==[]
    assert row['feature_extraction']['face_count']==0
