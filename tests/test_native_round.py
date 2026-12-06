"""round1 in src/native/numpy.hpp is Python's round(x, 1), where a shortcut is not.

Family separations in analysis_features are rounded this way and lie between 15
and 90 degrees. Random segments almost never land on a value that tells the two
apart, so the parity fuzzer cannot pin this down; these values do.
"""
import math
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from native_compat import MACOS_MINIMUM  # noqa: E402

DRIVER = r'''
#include <cstdio>
#include <cstdlib>
#include "numpy.hpp"
int main() {
    char line[64];
    while (std::fgets(line, sizeof line, stdin)) std::printf("%a\n", round1(std::strtod(line, nullptr)));
}
'''


def _halfway_values():
    """Every x.x5 from 15 to 90 and its neighbouring doubles."""
    for k in range(150, 900):
        x = k / 10 + 0.05
        yield from (math.nextafter(x, 0), x, math.nextafter(x, math.inf))


def test_round1_matches_python_round_where_rounding_x_times_ten_differs(tmp_path):
    values = list(_halfway_values())
    # nearbyint(x * 10) / 10, the obvious port, rounds the product, not x itself.
    differing = [x for x in values if round(x * 10) / 10 != round(x, 1)]
    assert len(differing) > 200
    source, driver = tmp_path / 'round1.cpp', tmp_path / 'round1'
    source.write_text(DRIVER)
    subprocess.run(['xcrun', 'clang++', '-std=c++17', '-O3', '-ffp-contract=off',
                    f'-mmacosx-version-min={MACOS_MINIMUM}', '-I', str(ROOT / 'src/native'),
                    str(source), '-o', str(driver)], check=True, capture_output=True, text=True)
    result = subprocess.run([str(driver)], input=''.join(f'{x.hex()}\n' for x in values),
                            check=True, capture_output=True, text=True)
    native = [float.fromhex(line) for line in result.stdout.split()]
    assert len(native) == len(values)
    wrong = [(x, n) for x, n in zip(values, native) if n.hex() != round(x, 1).hex()]
    assert not wrong, wrong[:5]
