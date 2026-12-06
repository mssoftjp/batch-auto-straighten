from pathlib import Path

import pytest
from batch_auto_straighten import image_analysis_helper as helper
from batch_auto_straighten import image_analysis as model_api

@pytest.mark.parametrize('result,kind', [
    ({'status': 'prediction', 'ui_angle_deg': 0.0, 'elapsed_seconds': .1}, 'horizon'),
    ({'status': 'prediction', 'ui_angle_deg': -1.25, 'elapsed_seconds': .1}, 'horizon'),
    ({'status': 'abstain'}, 'none'),
])
def test_protocol_keeps_zero_and_abstention_separate(monkeypatch, result, kind):
    monkeypatch.setattr(model_api, 'predict_image', lambda *args: dict(result, geometry={'status':'candidate'}))
    payload = helper.analyze('test', Path('/unused.jpg'))
    assert payload['kind'] == kind
    assert payload['source'] == 'image_analysis'
    assert payload['model_id'] == 'image-analysis-v1'
    if kind == 'horizon':
        assert payload['correction_degrees'] == result['ui_angle_deg']
        assert 'vision_degrees' not in payload


def test_missing_image_fails_without_fallback(tmp_path):
    result = helper.analyze('missing', tmp_path / 'absent.jpg')
    assert result['kind'] == 'error'
    assert result['source'] == 'image_analysis'
    assert 'correction_degrees' not in result


@pytest.mark.parametrize('status,disagreement,blocked', [
    ('abstain', -6.05, True), ('abstain', 6.05, True),
    ('abstain', .36, False), ('abstain', -.02, False),
    ('candidate', -4.8, False),
])
def test_guard_rejects_conflicting_weak_geometry_only(status, disagreement, blocked):
    result={'geometry': {'status': status}, 'features': {'v20_median': disagreement}}
    assert helper.conflicting_weak_geometry(result) is blocked

