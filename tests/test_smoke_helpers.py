"""The release smoke check runs each bundled helper on a synthetic tilted scene."""
import importlib.util
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
OPENCV = ROOT / '.local/opencv-minimal/install/lib/cmake/opencv5/OpenCVConfig.cmake'
SCHEMA = '"schema":"batch-auto-straighten.horizon.v2","id":"smoke"'
HORIZON = '{' + SCHEMA + ',"kind":"horizon","model_id":"image-analysis-v1","correction_degrees":%s}'


def _smoke():
    spec = importlib.util.spec_from_file_location('smoke_helpers', ROOT / 'scripts/smoke-helpers.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _writes(payload):
    return ('#!/bin/sh\nwhile [ "$1" != --output ]; do shift; done\n'
            f"printf '%s' '{payload}' > \"$2\"\n")


CAMERA = ('#!/bin/sh\ncase "$*" in *--preview-degrees*) preview=1;; esac\n'
          'while [ "$1" != --output ]; do shift; done\n'
          'if [ -n "$preview" ]; then printf \'\\211PNG\\r\\n\\032\\nfake\' > "$2"; '
          'else printf \'{' + SCHEMA + ',"kind":"none"}\' > "$2"; fi\n')


def _fake_bundle(tmp_path, analysis=_writes(HORIZON % 1.84), camera=CAMERA):
    bundle = tmp_path / 'BatchAutoStraighten.lrplugin'
    (bundle / 'bin').mkdir(parents=True)
    for name, body in (('horizon-helper', camera), ('image-analysis-helper', analysis)):
        path = bundle / 'bin' / name
        path.write_text(body)
        path.chmod(0o755)
    return bundle


def test_synthetic_scene_is_a_tilted_grayscale_picture(tmp_path):
    import cv2
    path = tmp_path / 'scene.pgm'
    _smoke().write_synthetic_image(path)
    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    assert image is not None and image.shape == (900, 1200)
    assert image[5, 5] == 190 and image.min() == 50
    # The first vertical's top end sits left of its bottom end: a counterclockwise lean.
    top, bottom = (int(image[y, 100:200].argmin()) for y in (40, 620))
    assert top < bottom


def test_reference_analysis_of_the_scene_meets_the_smoke_bound(tmp_path):
    from batch_auto_straighten.image_analysis_helper import analyze
    smoke = _smoke()
    path = tmp_path / 'scene.pgm'
    smoke.write_synthetic_image(path)
    assert smoke.check_analysis(analyze('smoke', path)).startswith('image-analysis-helper: horizon')


@pytest.mark.skipif(not OPENCV.is_file(), reason='needs scripts/build-minimal-opencv.py')
def test_the_built_helpers_pass(tmp_path):
    bundle = tmp_path / 'BatchAutoStraighten.lrplugin'
    subprocess.run([sys.executable, str(ROOT / 'scripts/build-image-analysis-helper.py'), str(bundle)],
                   check=True, capture_output=True, cwd=ROOT)
    subprocess.run(['bash', str(ROOT / 'scripts/build-horizon-helper.sh'), str(bundle)],
                   check=True, capture_output=True)
    analysis, camera, preview = _smoke().check(bundle)
    assert analysis.startswith('image-analysis-helper: horizon, ')
    assert camera == 'horizon-helper: none'
    assert preview.startswith('horizon-helper --preview-degrees: ')


def test_passes_when_every_helper_returns_the_expected_result(tmp_path):
    lines = _smoke().check(_fake_bundle(tmp_path))
    assert lines == ['image-analysis-helper: horizon, 1.840 degrees', 'horizon-helper: none',
                     'horizon-helper --preview-degrees: 12-byte PNG']


def test_reports_the_stderr_of_a_helper_that_cannot_start(tmp_path):
    failing = '#!/bin/sh\necho "Symbol not found: _dup3" >&2\nexit 255\n'
    with pytest.raises(SystemExit) as error:
        _smoke().check(_fake_bundle(tmp_path, failing))
    assert 'image-analysis-helper exited 255' in str(error.value)
    assert 'Symbol not found: _dup3' in str(error.value)


@pytest.mark.parametrize('payload,message', [
    ('{' + SCHEMA + ',"kind":"error","detail":"image_analysis_failed"}',
     'image-analysis-helper returned error: image_analysis_failed'),
    ('{' + SCHEMA + ',"kind":"none","detail":"insufficient_image_analysis_evidence"}',
     'image-analysis-helper returned none: insufficient_image_analysis_evidence'),
    (HORIZON % -1.84, 'image-analysis-helper returned -1.84 degrees'),
    (HORIZON % 0.01, 'image-analysis-helper returned 0.01 degrees'),
    (HORIZON.replace('image-analysis-v1', 'image-analysis-v0') % 1.84, 'from image-analysis-v0'),
])
def test_rejects_any_analysis_but_the_expected_correction(tmp_path, payload, message):
    with pytest.raises(SystemExit) as error:
        _smoke().check(_fake_bundle(tmp_path, _writes(payload)))
    assert message in str(error.value)


def test_rejects_a_missing_crop_preview(tmp_path):
    camera = _writes('{' + SCHEMA + ',"kind":"none"}')
    with pytest.raises(SystemExit) as error:
        _smoke().check(_fake_bundle(tmp_path, camera=camera))
    assert 'horizon-helper --preview-degrees wrote no PNG' in str(error.value)


def test_verification_workflow_only_reads_a_published_candidate():
    workflow = (ROOT / '.github/workflows/verify-release.yml').read_text()
    assert 'workflow_dispatch:' in workflow and 'push:' not in workflow
    assert 'pull_request' not in workflow
    assert 'runs-on: macos-26' in workflow
    assert 'contents: read' in workflow and ': write' not in workflow
    # The tag's own scripts check its ZIP.
    assert 'ref: ${{ inputs.tag }}' in workflow
    assert 'gh release download' in workflow
    assert 'codesign --verify --strict' in workflow
    for helper in ('horizon-helper', 'image-analysis-helper'):
        assert helper in workflow
    assert 'python3 scripts/smoke-helpers.py --plugin' in workflow
    for build_step in ('pip install', 'build-minimal-opencv', 'package-plugin', 'pytest'):
        assert build_step not in workflow
    assert 'actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1' in workflow
