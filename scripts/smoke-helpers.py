"""Run each bundled helper once on synthetic input and check that it returns a result.

Use it on an exact release candidate on the oldest supported macOS. It uses only
the Python standard library so it runs on a clean macOS without installing anything.
"""
import argparse
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import native_compat  # noqa: E402

SCHEMA = 'batch-auto-straighten.horizon.v2'
HELPERS = ('image-analysis-helper', 'horizon-helper')


def write_synthetic_image(path, width=480, height=320):
    """A bright sky over dark ground, with a slightly tilted horizon and two posts."""
    pixels = bytearray()
    for y in range(height):
        for x in range(width):
            horizon = height / 2 + (x - width / 2) * 0.03
            value = 230 if y < horizon else 40
            if abs(x - 120) < 3 or abs(x - 360) < 3:
                value = 120
            pixels.append(value)
    Path(path).write_bytes(f'P5\n{width} {height}\n255\n'.encode() + bytes(pixels))


def _run(bundle, name, image, output):
    command = [str(bundle / 'bin' / name), '--id', 'smoke', '--image', str(image),
               '--output', str(output)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise SystemExit(f'{name} exited {result.returncode}: {result.stderr.strip()[-1000:]}')
    payload = json.loads(Path(output).read_text())
    kind = payload.get('kind')
    if payload.get('schema') != SCHEMA or payload.get('id') != 'smoke' or kind not in ('horizon', 'none'):
        raise SystemExit(f'{name} returned {kind}: {payload.get("detail")} {payload.get("error", "")}'.strip())
    return f'{name}: {kind}'


def check(bundle):
    bundle = Path(bundle)
    native_compat.check_bundle(bundle)
    lines = []
    with tempfile.TemporaryDirectory() as work:
        image = Path(work) / 'horizon.pgm'
        write_synthetic_image(image)
        for name in HELPERS:
            lines.append(_run(bundle, name, image, Path(work) / f'{name}.json'))
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--bundle', type=Path, help='an extracted BatchAutoStraighten.lrplugin')
    source.add_argument('--zip', type=Path, help='a distribution ZIP to extract first')
    args = parser.parse_args()
    print(f'macOS {platform.mac_ver()[0]} {platform.machine()}')
    with tempfile.TemporaryDirectory() as work:
        bundle = args.bundle
        if args.zip:
            subprocess.run(['ditto', '-x', '-k', str(args.zip), work], check=True)
            bundle = next(Path(work).glob('*.lrplugin'))
        for line in check(bundle):
            print(line)


if __name__ == '__main__':
    main()
