"""The native image-analysis helper keeps the contract Lightroom relies on.

Needs the minimal OpenCV from scripts/build-minimal-opencv.py, which only the
unsigned packaging workflow builds in CI; without it these tests are skipped.
"""
from functools import cache
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
OPENCV = ROOT / '.local/opencv-minimal/install/lib/cmake/opencv5/OpenCVConfig.cmake'
HELPER = ROOT / '.local/native/bin/image-analysis-helper'
sys.path.insert(0, str(ROOT / 'scripts'))
from native_compat import MACOS_MINIMUM, check_bundle  # noqa: E402

pytestmark = pytest.mark.skipif(not OPENCV.is_file(),
                                reason='needs scripts/build-minimal-opencv.py')
LUA_DECODE = '''
_PLUGIN = { path = arg[1] }
LOC = function(value) return value:match("=(.*)$") or value end
local Protocol = dofile(_PLUGIN.path .. "/HelperProtocol.lua")
local payload, err = Protocol.decode(arg[2], arg[3], "imageAnalysis")
if not payload then io.stderr:write(tostring(err), "\\n") os.exit(1) end
print(payload.kind, payload.residual_degrees)
'''


@cache
def _helper():
    subprocess.run([sys.executable, str(ROOT / 'scripts/build-image-analysis-helper.py')],
                   check=True, capture_output=True, text=True, cwd=ROOT)
    return HELPER


def _scene(path, tilt=None):
    """A color JPEG of lines tilted by tilt degrees, or a blank one."""
    image = np.full((900, 1200, 3), (200, 190, 180), np.uint8)
    if tilt is not None:
        t = np.radians(tilt)
        for k, x in enumerate(np.linspace(150, 1050, 10)):
            dx, dy, y = np.sin(t) * 300, np.cos(t) * 300, 450 + (k % 3 - 1) * 120
            cv2.line(image, (int(x - dx), int(y - dy)), (int(x + dx), int(y + dy)),
                     (40, 50, 60), 3, cv2.LINE_AA)
        for k, y in enumerate(np.linspace(120, 780, 8)):
            dx, dy, x = np.cos(t) * 350, -np.sin(t) * 350, 300 + (k % 2) * 600
            cv2.line(image, (int(x - dx), int(y - dy)), (int(x + dx), int(y + dy)),
                     (60, 70, 80), 3, cv2.LINE_AA)
    path.write_bytes(cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes())
    return path


def _run(image, output, photo_id='42', **kwargs):
    return subprocess.run([str(_helper()), '--id', photo_id, '--image', str(image),
                           '--output', str(output)], capture_output=True, text=True,
                          timeout=30, **kwargs)


def _lua_accepts(output, photo_id='42'):
    script = output.with_name('decode.lua')
    script.write_text(LUA_DECODE)
    # CI provides Lua 5.1 as lua; development machines usually have LuaJIT.
    lua = shutil.which('luajit') or shutil.which('lua')
    result = subprocess.run([lua, str(script), str(ROOT / 'src/lightroom'), str(output), photo_id],
                            capture_output=True, text=True)
    script.unlink()
    assert result.returncode == 0, result.stderr
    return result.stdout.split('\t')[0]


def test_helper_is_self_contained_and_loads_on_the_minimum_macos():
    check_bundle(_helper().parent)
    libraries = subprocess.run(['otool', '-L', str(_helper())], check=True,
                               capture_output=True, text=True).stdout
    assert 'AppKit' not in libraries and 'python' not in libraries.lower()
    assert f'minos {MACOS_MINIMUM}' in ' '.join(subprocess.run(
        ['otool', '-l', str(_helper())], check=True, capture_output=True, text=True).stdout.split())
    assert b'/Users/' not in _helper().read_bytes()


def test_the_build_places_the_helper_in_a_plugin_bundle(tmp_path):
    bundle = tmp_path / 'Plugin.lrplugin'
    subprocess.run([sys.executable, str(ROOT / 'scripts/build-image-analysis-helper.py'), str(bundle)],
                   check=True, capture_output=True, cwd=ROOT)
    placed = bundle / 'bin/image-analysis-helper'
    assert placed.read_bytes() == _helper().read_bytes()
    assert os.access(placed, os.X_OK)


@pytest.mark.parametrize('tilt', [1.0, -2.0])
def test_tilted_lines_give_a_horizon_correction_lightroom_accepts(tmp_path, tilt):
    output = tmp_path / 'result.json'
    result = _run(_scene(tmp_path / 'scene.jpg', tilt), output)
    assert result.returncode == 0, result.stderr
    payload = json.loads(output.read_text())
    assert payload['schema'] == 'batch-auto-straighten.horizon.v2'
    assert (payload['id'], payload['source'], payload['kind']) == ('42', 'image_analysis', 'horizon')
    assert payload['model_id'] == 'image-analysis-v1'
    assert abs(payload['correction_degrees'] - tilt) < 0.5
    assert payload['timing']['total_seconds'] >= 0
    assert _lua_accepts(output) == 'horizon'


def test_a_blank_image_gives_no_result(tmp_path):
    output = tmp_path / 'result.json'
    result = _run(_scene(tmp_path / 'blank.jpg'), output)
    assert result.returncode == 0, result.stderr
    payload = json.loads(output.read_text())
    assert (payload['kind'], payload['detail']) == ('none', 'insufficient_image_analysis_evidence')
    assert 'correction_degrees' not in payload
    assert _lua_accepts(output) == 'none'


@pytest.mark.parametrize('content', [None, b'', b'\xff\xd8\xff\xe0' + b'\x00 not a JPEG' * 50],
                         ids=['missing', 'empty', 'corrupt'])
def test_an_unreadable_image_is_an_error_payload_with_exit_zero(tmp_path, content):
    image, output = tmp_path / 'photo.jpg', tmp_path / 'result.json'
    if content is not None:
        image.write_bytes(content)
    result = _run(image, output)
    assert result.returncode == 0, result.stderr
    payload = json.loads(output.read_text())
    assert (payload['kind'], payload['detail']) == ('error', 'image_analysis_failed')
    assert payload['error'] == f'Cannot read image: {image}'
    assert 'model_id' not in payload and 'correction_degrees' not in payload
    assert _lua_accepts(output) == 'error'


def test_output_that_resolves_to_the_image_is_refused(tmp_path):
    image = _scene(tmp_path / 'scene.jpg', 1.0)
    original = image.read_bytes()
    link = tmp_path / 'link.json'
    link.symlink_to(image)
    for output in (image, tmp_path / '.' / 'scene.jpg', link):
        result = _run(image, output)
        assert result.returncode != 0
        assert 'must not overwrite' in result.stderr
    assert image.read_bytes() == original
    assert sorted(p.name for p in tmp_path.iterdir()) == ['link.json', 'scene.jpg']


def test_a_symlink_at_the_output_is_replaced_not_followed(tmp_path):
    target = tmp_path / 'elsewhere.txt'
    target.write_text('keep me')
    output = tmp_path / 'result.json'
    output.symlink_to(target)
    result = _run(_scene(tmp_path / 'scene.jpg', 1.0), output)
    assert result.returncode == 0, result.stderr
    assert target.read_text() == 'keep me'
    assert not output.is_symlink()
    assert json.loads(output.read_text())['kind'] == 'horizon'
    assert sorted(p.name for p in tmp_path.iterdir()) == ['elsewhere.txt', 'result.json', 'scene.jpg']


@pytest.mark.parametrize('arguments', [[], ['--id', '1', '--image', 'a.jpg'],
                                       ['--id', '1', '--image', 'a.jpg', '--output', 'b', '--bundle', 'c'],
                                       ['--id', '1', '--id', '2', '--image', 'a.jpg']])
def test_argument_errors_exit_non_zero_without_output(tmp_path, arguments):
    result = subprocess.run([str(_helper()), *arguments], capture_output=True, text=True,
                            cwd=tmp_path, timeout=30)
    assert result.returncode == 2
    assert 'usage:' in result.stderr
    assert list(tmp_path.iterdir()) == []


def test_the_deadline_ends_a_stalled_run_with_sigalrm(tmp_path):
    # Opening a FIFO with no writer blocks, so the 15-second alarm must end the run,
    # even when the parent ignores and blocks SIGALRM.
    fifo, output = tmp_path / 'stalled.jpg', tmp_path / 'result.json'
    os.mkfifo(fifo)

    def ignore_alarm():
        signal.signal(signal.SIGALRM, signal.SIG_IGN)
        signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})

    started = time.monotonic()
    result = _run(fifo, output, preexec_fn=ignore_alarm)
    assert result.returncode == -signal.SIGALRM
    assert 14 <= time.monotonic() - started < 25
    assert not output.exists()
