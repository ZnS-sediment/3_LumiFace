import base64
import copy
import json

import cv2
import numpy as np
import pytest

from app.algorithms.feature_display import build_feature_display
from app.algorithms.face_recognizer import match, unit
from test_api import enroll, photo


def display(vector, gallery=None, *, multi_view=False):
    gallery = gallery or []
    faces = [dict(embedding=vector, keypoints=[[1,2]]*5)]
    return build_feature_display(faces, [match(vector, gallery, .435, multi_view=multi_view)],
                                 gallery, weights_fingerprint='known-weight-hash',
                                 providers=['CPUExecutionProvider'], multi_view=multi_view)


def decode(url):
    return cv2.imdecode(np.frombuffer(base64.b64decode(url.split(',')[1]), np.uint8), 1)


def test_diagnostics_use_real_vector_dimensions_and_values_not_landmark_coordinates():
    vector=np.linspace(-1,1,512,dtype=np.float32)
    saved=vector.copy()
    first=display(vector)
    second=display(-vector)
    a,b=first['faces'][0],second['faces'][0]
    assert (a['dimensions'],a['rows'],a['columns'])==(512,16,32)
    assert a['vector_norm']==pytest.approx(1)
    assert a['vector_signature']!=b['vector_signature']
    assert a['query_map']!=b['query_map']
    assert decode(a['query_map']).shape==(16,32,3)
    assert np.array_equal(vector,saved)
    assert 'embedding' not in json.dumps(first)
    # Dimensions are obtained from the actual vector, not a fixed UI label.
    assert display([1,0,0])['faces'][0]['dimensions']==3


@pytest.mark.parametrize('multi_view',[False,True])
def test_template_graph_and_reported_score_follow_actual_primary_matching(multi_view):
    gallery=[dict(id=1,name='A',embedding=unit([1,1,0]).tolist(),references=[[1,0,0],[0,1,0]])]
    before=copy.deepcopy(gallery)
    result=display([1,0,0],gallery,multi_view=multi_view)
    row=result['faces'][0]
    candidate=row['candidate']
    assert candidate['name']=='A'
    assert candidate['template_cosine']==pytest.approx(1/np.sqrt(2))
    assert candidate['closest_reference_cosine']==pytest.approx(1)
    expected=(.6/np.sqrt(2)+.4) if multi_view else 1/np.sqrt(2)
    assert candidate['main_branch_score']==pytest.approx(expected)
    assert candidate['reference_weight']==(.4 if multi_view else 0)
    assert decode(candidate['template_map']).shape==decode(row['query_map']).shape
    assert gallery==before


def test_empty_gallery_has_query_graph_but_no_fabricated_template():
    row=display([1,0,0])['faces'][0]
    assert row['candidate'] is None
    assert row['query_map'].startswith('data:image/png;base64,')


def test_each_face_keeps_its_own_vector():
    faces=[dict(embedding=[1,0,0]),dict(embedding=[0,1,0])]
    result=build_feature_display(faces,[match(f['embedding'],[],.435) for f in faces],[],
                                 weights_fingerprint=None,providers=[])
    a,b=result['faces']
    assert (a['face_index'],b['face_index'])==(0,1)
    assert a['query_map']!=b['query_map']
    with pytest.raises(ValueError):
        build_feature_display(faces,[],[],weights_fingerprint=None,providers=[])


def test_live_response_reports_primary_features_without_persisting_raw_values(client,model):
    enroll(client)
    response=client.post('/api/recognition/identify',
                         data={'options':'{"method":"original"}'},
                         files={'file':('query.png',photo(71),'image/png')})
    assert response.status_code==200,response.text
    result=response.json()['data']
    features=result['deep_features']
    assert features['weights_fingerprint']==model.fingerprint
    assert features['runtime']=='ONNX Runtime'
    row=features['faces'][0]
    assert row['dimensions']==3
    assert row['candidate']['main_branch_score']==result['similarity']
    assert 'embedding' not in response.text
    records=client.get('/api/recognition/records').json()['data']
    assert 'deep_features' not in records[0]
