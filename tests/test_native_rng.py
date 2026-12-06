"""The native choice port reproduces frozen NumPy 2.5.3 samples.

Run this file directly to regenerate the fixture from the installed NumPy.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/data/numpy-choice.json'
sys.path.insert(0, str(ROOT / 'scripts'))
from native_compat import MACOS_MINIMUM  # noqa: E402

# default_rng(0).choice(pairs, size, replace=False) call sites: image_geometry
# samples 2048 pairs and image_features 4096. Choice tail-shuffles when
# population > 10000 and size > population // 50, otherwise it runs Floyd's algorithm.
CALL_SITE_POPULATIONS = {
    2048: (2049, 2050, 5000, 9999, 10000, 10001, 10002, 50000,
           102399, 102400, 102401, 1000000, 2096128),
    4096: (4097, 4098, 9999, 10000, 10001, 10002, 100000,
           204799, 204800, 204801, 719400, 2096128),
}
# Paths the call sites cannot reach: 64-bit and full-range 32-bit bounds,
# a zero bound, a full tail shuffle, an empty sample and two-word seeds.
OTHER_CASES = ((0, 2**33 + 5, 8), (0, 2**32, 4), (0, 10, 10), (0, 20000, 20000),
               (0, 5, 0), (12345, 3000, 100), (2**40 + 7, 50000, 4000))


def cases():
    for size, populations in CALL_SITE_POPULATIONS.items():
        yield from ((0, population, size) for population in populations)
    yield from OTHER_CASES


def record(seed, population, size, sample):
    sample = np.asarray(sample, dtype='<i8')
    return {'seed': seed, 'population': population, 'size': size,
            'head': sample[:8].tolist(), 'sha256': hashlib.sha256(sample.tobytes()).hexdigest()}


def numpy_records():
    return [record(seed, population, size,
                   np.random.default_rng(seed).choice(population, size, replace=False))
            for seed, population, size in cases()]


def test_fixture_matches_installed_numpy():
    fixture = json.loads(FIXTURE.read_text())
    assert numpy_records() == fixture['cases'], (
        f'NumPy {np.__version__} samples differ from the {fixture["numpy"]} fixture: '
        'recheck src/native/rng.cpp against its source')


def test_native_choice_matches_numpy_fixture(tmp_path):
    driver = tmp_path / 'native-choice'
    subprocess.run(['xcrun', 'clang++', '-std=c++17', '-O2', '-Wall', '-Wextra',
                    f'-mmacosx-version-min={MACOS_MINIMUM}', '-I', str(ROOT / 'src/native'),
                    str(ROOT / 'src/native/rng.cpp'), str(ROOT / 'tests/native_choice.cpp'),
                    '-o', str(driver)], check=True, capture_output=True, text=True)
    fixture = json.loads(FIXTURE.read_text())['cases']
    request = ''.join(f'{case["seed"]} {case["population"]} {case["size"]}\n' for case in fixture)
    result = subprocess.run([str(driver)], input=request, check=True,
                            capture_output=True, text=True)
    lines = result.stdout.split('\n')[:-1]
    assert len(lines) == len(fixture)
    for case, line in zip(fixture, lines):
        sample = [int(value) for value in line.split()]
        assert record(case['seed'], case['population'], case['size'], sample) == case, case


if __name__ == '__main__':
    FIXTURE.parent.mkdir(exist_ok=True)
    rows = ',\n'.join(json.dumps(case) for case in numpy_records())
    FIXTURE.write_text(f'{{"numpy": "{np.__version__}", "cases": [\n{rows}\n]}}\n')
    print(FIXTURE)
