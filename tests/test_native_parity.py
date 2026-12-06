"""The native probe reproduces the Python reference stage by stage.

Needs the minimal OpenCV from scripts/build-minimal-opencv.py, which only the
unsigned packaging workflow builds in CI; without it these tests are skipped.
"""
from functools import cache
from pathlib import Path
import re
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
OPENCV = ROOT / '.local/opencv-minimal/install/lib/cmake/opencv5/OpenCVConfig.cmake'
sys.path.insert(0, str(ROOT / 'scripts'))
from native_compat import MACOS_MINIMUM  # noqa: E402

pytestmark = pytest.mark.skipif(not OPENCV.is_file(),
                                reason='needs scripts/build-minimal-opencv.py')


@cache
def _probe():
    result = subprocess.run([sys.executable, str(ROOT / 'scripts/build-image-analysis-helper.py')],
                            check=True, capture_output=True, text=True, cwd=ROOT)
    return Path(result.stdout.splitlines()[-1])


def _parity(probe, output):
    return subprocess.run([sys.executable, str(ROOT / 'scripts/native-parity.py'),
                           '--probe', str(probe), '--output', str(output)],
                          capture_output=True, text=True, cwd=ROOT)


def test_probe_targets_the_documented_macos_version():
    result = subprocess.run(['otool', '-l', str(_probe())], check=True,
                            capture_output=True, text=True)
    assert re.search(rf'\bminos\s+{re.escape(MACOS_MINIMUM)}\b', result.stdout), result.stdout


def test_probe_matches_reference_on_every_corpus_branch(tmp_path):
    result = _parity(_probe(), tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'NOT REACHED' not in result.stdout


def test_parity_reports_a_differing_stage(tmp_path):
    altered = tmp_path / 'altered-probe'
    altered.write_text(f'#!/bin/sh\n"{_probe()}" "$@" | sed \'s/"candidates": /&1/\'\n')
    altered.chmod(0o755)
    result = _parity(altered, tmp_path)
    assert result.returncode == 1
    assert re.search(r'\.jpg: geometry_sample\.candidates: (\d+) != 1\1\n', result.stdout), result.stdout
