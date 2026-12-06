"""Run each bundled helper on a synthetic tilted scene and check its result.

Use it on an exact release candidate on the oldest supported macOS. It uses only
the Python standard library so it runs on a clean macOS without installing anything.
"""
import argparse
import json
import math
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import native_compat  # noqa: E402

SCHEMA = 'batch-auto-straighten.horizon.v2'
MODEL_ID = 'image-analysis-v1'
# The scene leans this far counterclockwise; the analysis should undo about that much.
TILT_DEGREES = 2.0
CORRECTION_RANGE = (1.5, 2.5)
PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'


def _draw_line(pixels, width, height, a, b, value, thickness=3.0):
    """Darken pixels near segment a-b, with partial coverage at the edges."""
    (x0, y0), (x1, y1) = a, b
    dx, dy = x1 - x0, y1 - y0
    length_squared = dx * dx + dy * dy
    reach = thickness / 2 + 1
    for y in range(max(0, int(min(y0, y1) - reach)), min(height, int(max(y0, y1) + reach) + 1)):
        for x in range(max(0, int(min(x0, x1) - reach)), min(width, int(max(x0, x1) + reach) + 1)):
            t = max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / length_squared))
            distance = math.hypot(x - (x0 + t * dx), y - (y0 + t * dy))
            coverage = max(0.0, min(1.0, thickness / 2 + 0.5 - distance))
            if coverage:
                shade = round(pixels[y * width + x] + (value - pixels[y * width + x]) * coverage)
                pixels[y * width + x] = min(pixels[y * width + x], shade)


def write_synthetic_image(path, tilt=TILT_DEGREES, width=1200, height=900):
    """A light PGM with ten verticals across the width and eight horizontals, all
    rotated counterclockwise by tilt degrees."""
    pixels = bytearray([190]) * (width * height)
    t = math.radians(tilt)
    for k in range(10):
        x, y = 150 + 100 * k, 450 + (k % 3 - 1) * 120
        dx, dy = math.sin(t) * 300, math.cos(t) * 300
        _draw_line(pixels, width, height, (x - dx, y - dy), (x + dx, y + dy), 50)
    for k in range(8):
        x, y = 300 + (k % 2) * 600, 120 + k * 660 / 7
        dx, dy = math.cos(t) * 350, -math.sin(t) * 350
        _draw_line(pixels, width, height, (x - dx, y - dy), (x + dx, y + dy), 70)
    Path(path).write_bytes(f'P5\n{width} {height}\n255\n'.encode() + bytes(pixels))


def _execute(bundle, name, *arguments):
    command = [str(bundle / 'bin' / name), *map(str, arguments)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise SystemExit(f'{name} exited {result.returncode}: {result.stderr.strip()[-1000:]}')


def _payload(bundle, name, image, output):
    _execute(bundle, name, '--id', 'smoke', '--image', image, '--output', output)
    payload = json.loads(Path(output).read_text())
    if payload.get('schema') != SCHEMA or payload.get('id') != 'smoke':
        raise SystemExit(f'{name} wrote a payload for another schema or photo')
    return payload


def _failure(name, payload):
    return f'{name} returned {payload.get("kind")}: {payload.get("detail")} {payload.get("error", "")}'.strip()


def check_analysis(payload):
    """The line for an image-analysis payload of the synthetic scene, or SystemExit."""
    if payload.get('kind') != 'horizon':
        raise SystemExit(_failure('image-analysis-helper', payload))
    correction = payload.get('correction_degrees')
    low, high = CORRECTION_RANGE
    if (payload.get('model_id') != MODEL_ID or not isinstance(correction, (int, float))
            or not low <= correction <= high):
        raise SystemExit(f'image-analysis-helper returned {correction!r} degrees from '
                         f'{payload.get("model_id")}; expected {low} to {high} from {MODEL_ID}')
    return f'image-analysis-helper: horizon, {correction:.3f} degrees'


def check(bundle):
    bundle = Path(bundle)
    native_compat.check_bundle(bundle)
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        image = work / 'scene.pgm'
        write_synthetic_image(image)
        lines = [check_analysis(_payload(bundle, 'image-analysis-helper', image, work / 'analysis.json'))]
        camera = _payload(bundle, 'horizon-helper', image, work / 'camera.json')
        if camera.get('kind') not in ('horizon', 'none'):
            raise SystemExit(_failure('horizon-helper', camera))
        lines.append(f'horizon-helper: {camera["kind"]}')
        # The review dialog's crop preview, which draws with CoreGraphics.
        preview = work / 'preview.png'
        _execute(bundle, 'horizon-helper', '--id', 'preview', '--image', image, '--output', preview,
                 '--preview-degrees', TILT_DEGREES)
        if not preview.is_file() or not preview.read_bytes().startswith(PNG_SIGNATURE):
            raise SystemExit('horizon-helper --preview-degrees wrote no PNG')
        lines.append(f'horizon-helper --preview-degrees: {preview.stat().st_size}-byte PNG')
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--plugin', type=Path, help='an extracted BatchAutoStraighten.lrplugin')
    source.add_argument('--zip', type=Path, help='a distribution ZIP to extract first')
    args = parser.parse_args()
    print(f'macOS {platform.mac_ver()[0]} {platform.machine()}')
    with tempfile.TemporaryDirectory() as work:
        plugin = args.plugin
        if args.zip:
            subprocess.run(['ditto', '-x', '-k', str(args.zip), work], check=True)
            plugin = next(Path(work).glob('*.lrplugin'))
        for line in check(plugin):
            print(line)


if __name__ == '__main__':
    main()
