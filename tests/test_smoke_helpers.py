"""The release smoke check runs each bundled helper once on synthetic input."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _smoke():
    spec = importlib.util.spec_from_file_location('smoke_helpers', ROOT / 'scripts/smoke-helpers.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fake_bundle(tmp_path, analysis_body):
    bundle = tmp_path / 'BatchAutoStraighten.lrplugin'
    (bundle / 'bin').mkdir(parents=True)
    ok = ('#!/bin/sh\nwhile [ "$1" != --output ]; do shift; done\n'
          'printf \'{"schema":"batch-auto-straighten.horizon.v2","id":"smoke","kind":"none"}\' > "$2"\n')
    for name, body in (('horizon-helper', ok), ('image-analysis-helper', analysis_body or ok)):
        path = bundle / 'bin' / name
        path.write_text(body)
        path.chmod(0o755)
    return bundle


def test_synthetic_image_is_a_readable_grayscale_picture(tmp_path):
    import cv2
    path = tmp_path / 'horizon.pgm'
    _smoke().write_synthetic_image(path)
    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    assert image is not None and image.shape == (320, 480)
    assert image[10, 240] > 200 and image[310, 240] < 60


def test_passes_when_every_helper_returns_a_result(tmp_path):
    lines = _smoke().check(_fake_bundle(tmp_path, None))
    assert any(line.startswith('image-analysis-helper: none') for line in lines)
    assert any(line.startswith('horizon-helper: none') for line in lines)


def test_reports_the_stderr_of_a_helper_that_cannot_start(tmp_path):
    failing = '#!/bin/sh\necho "Symbol not found: _dup3" >&2\nexit 255\n'
    with pytest.raises(SystemExit) as error:
        _smoke().check(_fake_bundle(tmp_path, failing))
    assert 'image-analysis-helper exited 255' in str(error.value)
    assert 'Symbol not found: _dup3' in str(error.value)


def test_rejects_an_error_result(tmp_path):
    error_body = ('#!/bin/sh\nwhile [ "$1" != --output ]; do shift; done\n'
                  'printf \'{"schema":"batch-auto-straighten.horizon.v2","id":"smoke","kind":"error",'
                  '"detail":"image_analysis_failed"}\' > "$2"\n')
    with pytest.raises(SystemExit) as error:
        _smoke().check(_fake_bundle(tmp_path, error_body))
    assert 'image-analysis-helper returned error: image_analysis_failed' in str(error.value)


def test_verification_workflow_only_reads_a_published_candidate():
    workflow = (ROOT / '.github/workflows/verify-release.yml').read_text()
    assert 'workflow_dispatch:' in workflow and 'push:' not in workflow
    assert 'pull_request' not in workflow
    assert 'runs-on: macos-26' in workflow
    assert 'contents: read' in workflow and ': write' not in workflow
    assert 'gh release download' in workflow
    assert 'python3 scripts/smoke-helpers.py --zip' in workflow
    for build_step in ('pip install', 'build-minimal-opencv', 'package-plugin', 'pytest'):
        assert build_step not in workflow
    assert 'actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1' in workflow
