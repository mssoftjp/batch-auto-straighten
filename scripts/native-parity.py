"""Compare the native probe with the Python reference, stage by stage.

Development only; neither this script nor the probe ships. The reference runs
with the minimal OpenCV build that the probe links, on a synthetic JPEG corpus
generated here and on generated segment sets that bypass the line detector.
The images and the fixed segment cases must reach every branch in BRANCHES
by themselves, so coverage never depends on the number of fuzz cases.

Stage values are JSON. Arrays and floats travel as typed little-endian bytes,
so exact stages compare bits, not decimal text.
"""
import argparse
import contextlib
import dataclasses
import hashlib
import inspect
import json
from pathlib import Path
import subprocess
import sys
import time
import types

ROOT = Path(__file__).resolve().parents[1]
MINIMAL_CV = ROOT / '.local/opencv-minimal/install/python'
PROBE = ROOT / '.local/native/bin/image-analysis-probe'
HELPER = ROOT / '.local/native/bin/image-analysis-helper'
OUTPUT = ROOT / '.local/native-parity'

sys.path[:0] = [str(MINIMAL_CV), str(ROOT / 'src')]
import cv2  # noqa: E402
import numpy as np  # noqa: E402
from batch_auto_straighten import (  # noqa: E402
    image_analysis, image_analysis_helper, image_features, image_geometry)

MODEL = image_analysis.load_model(image_analysis_helper.MODEL)
# Lightroom's threshold for leaving a photo as it is: HorizonMath.IMAGE_ANALYSIS_DEADBAND_DEG.
DEADBAND_DEG = 0.05

# Pipeline order. None compares every value exactly; a number is the absolute
# tolerance for floating-point values in that stage.
STAGES = {
    'decode': None,
    'resize': None,
    'segments': None,
    'geometry_sample': None,
    'features_sample': None,
    'geometry': 1e-10,
    'families': 1e-10,
    'distributions': None,
    'features': 1e-10,
    'prediction': 1e-10,
    'payload': 1e-10,
    # The shipping helper's output file, against the same reference payload.
    'helper': 1e-10,
}

# Reference call sites of default_rng(0).choice(pairs, size, replace=False).
SAMPLE_SIZES = {'geometry': 2048, 'features': 4096}
SEGMENT_CAPS = {'geometry': 2048, 'features': 1200}
REGIMES = ('early-return', 'no-sample', 'floyd-small', 'tail-shuffle', 'floyd-large')
REASONS = ('insufficient_vertical_segments', 'no_admissible_vanishing_point',
           'degenerate_spatial_support', 'insufficient_or_implausible_geometry',
           'supported_geometry')
BRANCHES = ('resize:none', 'resize:scaled', 'segments:none', 'segments:few',
            *(f'{site}:cap' for site in SAMPLE_SIZES),
            *(f'{site}:{regime}' for site in SAMPLE_SIZES for regime in REGIMES),
            *(f'reason:{reason}' for reason in REASONS),
            *(f'families:{count}' for count in range(5)),
            # Family pairs in analysis_features: too close, too steep, or a horizon candidate.
            'pair:under-15-apart', 'pair:steeper-than-15', 'pair:candidate',
            'bucket:h-empty', 'bucket:v-empty',
            'angle:positive', 'angle:negative', 'angle:beyond-15',
            'angle:near-deadband-positive', 'angle:near-deadband-negative',
            'conflicting:true', 'conflicting:false',
            'kind:horizon', 'kind:none', 'kind:error')

# Random line families: (count, angle in degrees from horizontal, angle jitter,
# length range in pixels).
VERTICAL, HORIZONTAL = 90, 0


def synthesize(height, width, seed, families, quality=92, color=False):
    """Return deterministic JPEG bytes: a lit gradient, dark lines and sensor noise."""
    rng = np.random.default_rng(seed)
    image = np.tile(np.linspace(150, 215, width), (height, 1))
    image += np.linspace(-10, 10, height)[:, None]
    image = image.astype(np.uint8)
    for count, angle, jitter, (shortest, longest) in families:
        for _ in range(count):
            theta = np.radians(angle + rng.uniform(-jitter, jitter))
            centre = rng.uniform((0, 0), (width, height))
            half = rng.uniform(shortest, longest) / 2 * np.array([np.cos(theta), np.sin(theta)])
            # Four fractional bits keep endpoints off the pixel grid.
            a, b = (np.round((centre + sign * half) * 16).astype(int) for sign in (-1, 1))
            cv2.line(image, tuple(map(int, a)), tuple(map(int, b)), int(rng.integers(20, 90)),
                     int(rng.integers(1, 4)), cv2.LINE_AA, 4)
    return jpeg(image, rng, quality, color)


def jpeg(image, rng, quality, color):
    """Add sensor noise and encode; color JPEGs tint the channels, as a camera would."""
    noisy = image + rng.normal(0, 3, image.shape)
    if color:
        noisy = noisy[..., None] * np.array([0.82, 0.95, 1.08]) + rng.normal(0, 2, (*image.shape, 3))
    ok, data = cv2.imencode('.jpg', np.clip(noisy, 0, 255).astype(np.uint8),
                            [cv2.IMWRITE_JPEG_QUALITY, quality])
    assert ok
    return data.tobytes()


def scene_segments(height, width, rng, roll=0.0, q=0.0, verticals=0, horizons=(), clutter=0,
                   length=(0.06, 0.2)):
    """Segments in pixels for a rolled perspective scene.

    Verticals meet at the vanishing point (p, 1, q), atan(p) = roll, in units of
    the long side from the centre with y down; q = 0 makes them parallel. Each
    horizon entry (x, y, count) aims count segments at a point that the roll
    rotates with the image. Clutter points anywhere.
    """
    side = max(height, width)
    bounds = np.array([width, height]) / 2 / side
    r = np.radians(roll)
    rotate = np.array([[np.cos(r), np.sin(r)], [-np.sin(r), np.cos(r)]])
    segments = []

    def add(count, direction):
        while count:
            mid = rng.uniform(-0.92 * bounds, 0.92 * bounds)
            d = direction(mid)
            half = rng.uniform(*length) / 2 * d / np.hypot(*d)
            ends = np.r_[mid - half, mid + half]
            if np.all(np.abs(ends.reshape(2, 2)) < 0.98 * bounds):
                segments.append(ends)
                count -= 1

    p = np.tan(r)
    if q:
        add(verticals, lambda mid: np.array([p / q, 1 / q]) - mid)
    else:
        add(verticals, lambda mid: np.array([p, 1.0]))
    for x, y, count in horizons:
        add(count, lambda mid, point=rotate @ np.array([x, y]): point - mid)
    add(clutter, lambda mid: rng.normal(size=2))
    segments = np.array(segments).reshape(-1, 4)
    return segments * side + np.array([width, height, width, height]) / 2


def render(height, width, seed, scene, quality=92, color=False):
    """JPEG bytes of a scene_segments scene drawn as dark anti-aliased lines."""
    rng = np.random.default_rng(seed)
    image = np.tile(np.linspace(150, 215, width), (height, 1))
    image += np.linspace(-10, 10, height)[:, None]
    image = image.astype(np.uint8)
    for x1, y1, x2, y2 in scene_segments(height, width, rng, **scene):
        a, b = np.round(np.array([[x1, y1], [x2, y2]]) * 16).astype(int)
        cv2.line(image, tuple(map(int, a)), tuple(map(int, b)), int(rng.integers(20, 70)), 2,
                 cv2.LINE_AA, 4)
    return jpeg(image, rng, quality, color)


def with_orientation(data, orientation):
    """Insert an EXIF APP1 segment holding only the orientation tag after SOI."""
    tiff = (b'MM\x00\x2a\x00\x00\x00\x08\x00\x01' + b'\x01\x12\x00\x03\x00\x00\x00\x01'
            + orientation.to_bytes(2, 'big') + b'\x00\x00' + b'\x00\x00\x00\x00')
    app1 = b'Exif\x00\x00' + tiff
    return data[:2] + b'\xff\xe1' + (len(app1) + 2).to_bytes(2, 'big') + app1 + data[2:]


def no_admissible_vanishing_point(height, width, seed):
    """Parallel segments tilted 17 degrees: no candidate within 15 degrees."""
    return render(height, width, seed, dict(roll=17, verticals=14, horizons=((-3, 0, 10),)))


def degenerate_spatial_support(height, width, seed):
    """A parallelogram with edges 4 and 17.5 degrees from vertical, plus parallels to the
    steeper edge: the only inliers lie on one line."""
    rng = np.random.default_rng(seed)
    image = np.tile(np.linspace(150, 215, width), (height, 1)).astype(np.uint8)
    cx, top, bottom, half = width / 2, height * 0.32, height * 0.68, height * 0.18
    left, right = (np.tan(np.radians(degrees)) * half for degrees in (4, 17.5))
    corners = np.array([[cx - 60 + left, top], [cx + 20 + right, top],
                        [cx + 20 - right, bottom], [cx - 60 - left, bottom]])
    cv2.fillPoly(image, [np.round(corners * 16).astype(np.int32)], 60, cv2.LINE_AA, 4)
    for k in range(6):
        x, dx = cx + 40 + 25 * k, right * 0.8
        a, b = np.round(np.array([[x + dx, height / 2 - half * 0.8],
                                  [x - dx, height / 2 + half * 0.8]]) * 16).astype(int)
        cv2.line(image, tuple(map(int, a)), tuple(map(int, b)), 50, 2, cv2.LINE_AA, 4)
    return jpeg(image, rng, 92, False)


def level_scene(seed, roll, **scene):
    return render(1200, 1600, seed, dict(roll=roll, verticals=40, **scene))


# name: a function returning the file's bytes.
CORPUS = {
    'blank': lambda: synthesize(900, 1200, 1, ()),
    'sparse': lambda: synthesize(1000, 1500, 2, ((2, VERTICAL, 4, (300, 500)),)),
    'light': lambda: synthesize(1100, 1400, 3, ((12, VERTICAL, 10, (200, 400)),
                                                (14, HORIZONTAL, 25, (200, 400)))),
    'boundary-1600': lambda: synthesize(1200, 1600, 4, ((25, VERTICAL, 12, (200, 420)),
                                                        (30, HORIZONTAL, 25, (150, 400)))),
    'scaled-tail': lambda: synthesize(1800, 2400, 5, ((80, VERTICAL, 12, (250, 600)),
                                                      (100, HORIZONTAL, 30, (250, 600)))),
    'dense-vertical': lambda: synthesize(2400, 3200, 6, ((2000, VERTICAL, 10, (90, 150)),
                                                         (60, HORIZONTAL, 25, (300, 700)))),
    'dense-horizontal': lambda: synthesize(1600, 1200, 7, ((950, HORIZONTAL, 30, (70, 120)),
                                                           (18, VERTICAL, 10, (200, 500)))),
    'half-even': lambda: synthesize(3200, 2401, 8, ((260, VERTICAL, 15, (200, 500)),
                                                    (450, HORIZONTAL, 40, (150, 500)))),
    # Lightroom sends color JPEGs, which IMREAD_GRAYSCALE decodes on another path.
    **{f'color-q{quality}': (lambda quality=quality: synthesize(
        1100, 1400, 3, ((12, VERTICAL, 10, (200, 400)), (14, HORIZONTAL, 25, (200, 400))),
        quality, color=True)) for quality in (55, 80, 97)},
    # EXIF orientation 6: imread turns the decoded image a quarter turn.
    'exif-rotated': lambda: with_orientation(synthesize(
        900, 1300, 9, ((30, VERTICAL, 2, (150, 300)), (30, HORIZONTAL, 3, (200, 400)))), 6),
    'persp-two': lambda: render(1200, 1600, 10, dict(
        roll=1.5, q=-0.25, verticals=40, horizons=((-1.6, 0.05, 30), (2.4, 0.05, 30)), clutter=10),
        color=True),
    'persp-three': lambda: render(1600, 1200, 11, dict(
        roll=-2.0, q=0.2, verticals=40, horizons=((-1.2, 0, 25), (1.8, 0, 25), (6, 0, 25)),
        clutter=10), quality=85, color=True),
    'persp-four': lambda: render(1200, 1800, 12, dict(
        roll=0.5, q=-0.15, verticals=50, horizons=((-3, 0, 20), (-1, 0, 20), (1.5, 0, 20),
                                                    (4, 0, 20)), clutter=15)),
    'no-admissible': lambda: no_admissible_vanishing_point(1000, 1400, 13),
    'degenerate': lambda: degenerate_spatial_support(1000, 1400, 21),
    'no-horizontals': lambda: level_scene(24, 2, q=-0.1),
    'tilted-12': lambda: level_scene(25, 12, horizons=((-2, 0, 20), (3, 0, 20))),
    'deadband-plus': lambda: level_scene(26, 0.05, horizons=((-2, 0, 20), (3, 0, 20))),
    'deadband-minus': lambda: level_scene(27, -0.05, horizons=((-2, 0, 20), (3, 0, 20))),
    'empty': lambda: b'',
    'corrupt': lambda: b'\xff\xd8\xff\xe0' + b'\x00 not a JPEG' * 64,
}


def generate_corpus(directory):
    directory.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, data in CORPUS.items():
        path = directory / f'{name}.jpg'
        path.write_bytes(data())
        paths.append(path)
    return paths


FUZZ_SHAPES = ((1200, 1600), (1600, 1200), (900, 1200), (1000, 1000), (1067, 1600))


def fuzz_scene(rng, height, width, roll=None):
    """A random rolled perspective scene, its parameters drawn from rng."""
    families = rng.integers(0, 5)
    return scene_segments(height, width, rng, roll=rng.uniform(-16, 16) if roll is None else roll,
                          q=rng.choice([0, rng.uniform(-0.6, 0.6)]),
                          verticals=int(rng.integers(0, 40)),
                          horizons=[(rng.choice([-1, 1]) * rng.uniform(0.8, 6), rng.uniform(-0.25, 0.25),
                                     int(rng.integers(6, 20))) for _ in range(families)],
                          clutter=int(rng.integers(0, 15)))


def tilted(rng, height, width, count, degrees, around=(0, 0), spread=(0.3, 0.3), length=(0.05, 0.1)):
    """count segments at degrees from vertical, centred near around (long-side units)."""
    side = max(height, width)
    t = np.radians(degrees)
    mid = np.asarray(around) + rng.uniform(-1, 1, (count, 2)) * spread
    half = rng.uniform(*length, (count, 1)) / 2 * np.c_[np.sin(t), np.cos(t)]
    return np.c_[mid - half, mid + half] * side + np.array([width, height, width, height]) / 2


def fuzz_case(kind, rng, height, width):
    """Segments in pixels that stress one part of the estimators."""
    if kind == 'scene':
        return fuzz_scene(rng, height, width)
    if kind == 'jittered':
        lines = fuzz_scene(rng, height, width)
        return lines + rng.normal(0, rng.uniform(0, 2), lines.shape)
    if kind == 'near-deadband':
        return fuzz_scene(rng, height, width, roll=rng.choice([-1, 1]) * rng.uniform(0.02, 0.09))
    if kind == 'duplicates':
        lines = fuzz_scene(rng, height, width)
        return np.r_[lines, lines[rng.integers(0, len(lines), len(lines) // 2)]] if len(lines) else lines
    if kind == 'tied-angles':
        # Directions scaled by powers of two give equal angles and unequal weights.
        side = max(height, width)
        base = rng.normal(size=(int(rng.integers(2, 6)), 2)) * [1, 0.15]
        base = np.r_[base, rng.normal(size=(int(rng.integers(1, 4)), 2)) * [0.15, 1]]
        lines = []
        for _ in range(int(rng.integers(20, 60))):
            d = base[rng.integers(len(base))]
            d = d / np.max(np.abs(d)) * side * 0.02 * 2.0 ** rng.integers(0, 4)
            mid = rng.uniform(-0.3, 0.3, 2) * side + [width / 2, height / 2]
            lines.append(np.r_[mid - d / 2, mid + d / 2])
        return np.r_[np.array(lines), fuzz_scene(rng, height, width)]
    if kind == 'collinear':
        # Verticals on one or two lines: a nearly singular design.
        t, x0 = np.tan(np.radians(rng.uniform(-10, 10))), rng.uniform(-0.3, 0.3)
        y = rng.uniform(-0.45, 0.45, (int(rng.integers(6, 14)), 1)) + [0, 0.04]
        x = x0 + t * y + rng.choice([0, 1e-12, 1e-6]) * rng.normal(size=y.shape)
        lines = np.c_[x[:, :1], y[:, :1], x[:, 1:], y[:, 1:]] * max(height, width)
        return lines + np.array([width, height, width, height]) / 2
    if kind == 'degenerate':
        # One admissible vertical among parallel ones tilted beyond 15 degrees, all
        # close enough in c that no pair is admissible.
        return np.r_[tilted(rng, height, width, 1, rng.uniform(-12, 12), spread=(0.02, 0.1)),
                     tilted(rng, height, width, int(rng.integers(5, 12)),
                            rng.choice([-1, 1]) * rng.uniform(16, 19.5), spread=(0.02, 0.1))]
    if kind == 'steep':
        # A vertical estimate near the 15-degree limit, with horizontals pulling past it.
        roll = rng.choice([-1, 1]) * rng.uniform(12, 15)
        return np.r_[tilted(rng, height, width, int(rng.integers(10, 30)), roll),
                     tilted(rng, height, width, int(rng.integers(5, 30)),
                            90 + rng.uniform(-30, 30), length=(0.1, 0.3))]
    if kind == 'bimodal':
        # Equal weights at two horizontal angles: the mode's argmax sees near ties.
        a = rng.uniform(0.5, 4)
        lines = [tilted(rng, height, width, 8, 90 + sign * a, length=(0.1, 0.1)) for sign in (-1, 1)]
        return np.r_[lines[0], lines[1], tilted(rng, height, width, 12, rng.uniform(-3, 3))]
    if kind == 'non-finite':
        lines = fuzz_scene(rng, height, width)
        if len(lines):
            lines[rng.integers(len(lines)), rng.integers(4)] = rng.choice([np.nan, np.inf, -np.inf])
        return lines
    raise ValueError(kind)


FUZZ_KINDS = ('scene', 'jittered', 'near-deadband', 'duplicates', 'tied-angles', 'collinear',
              'degenerate', 'steep', 'bimodal', 'non-finite')
# Segment cases for branches no corpus image reaches, each drawn from its own
# seed: name: (kind, seed, height, width).
FIXED_CASES = {
    # A predicted angle of -26.7 degrees, which predict_image rejects.
    'collinear-beyond-15': ('collinear', 2, 1200, 1600),
}


def fixed_cases():
    for name, (kind, seed, height, width) in FIXED_CASES.items():
        lines = fuzz_case(kind, np.random.default_rng(seed), height, width)
        yield name, height, width, np.asarray(lines, float).reshape(-1, 4)


def fuzz_cases(count, seed=0):
    """(name, height, width, segments) for count deterministic cases, cycling through FUZZ_KINDS."""
    rng = np.random.default_rng(seed)
    for k in range(count):
        height, width = FUZZ_SHAPES[k % len(FUZZ_SHAPES)]
        kind = FUZZ_KINDS[k % len(FUZZ_KINDS)]
        yield f'{kind}-{k}', height, width, np.asarray(fuzz_case(kind, rng, height, width), float).reshape(-1, 4)


def write_cases(cases, path):
    """The probe's --segments input: float.hex() reads back exactly."""
    with open(path, 'w') as stream:
        for name, height, width, lines in cases:
            stream.write(f'{name} {height} {width} {len(lines)}\n')
            stream.writelines(' '.join(float(v).hex() for v in line) + '\n' for line in lines)


def encode(value):
    """Typed little-endian array, or None for a stage value the code never reached."""
    if value is None:
        return None
    array = np.asarray(value)
    array = array.astype(array.dtype.newbyteorder('<'), copy=False)
    return {'dtype': array.dtype.str, 'shape': list(array.shape), 'hex': array.tobytes().hex()}


def decode(field):
    data = np.frombuffer(bytes.fromhex(field['hex']), dtype=np.dtype(field['dtype']))
    return data.reshape(field['shape'])


class _Captured(Exception):
    pass


def capture(function, args, probes):
    """Run a reference function, recording probe(locals) when each marked line is reached.

    Each marker must occur once in the function's source. The function stops as
    soon as every marker has been reached; markers after an early return stay absent.
    """
    source, first = inspect.getsourcelines(function)
    at = {}
    for marker, probe in probes.items():
        hits = [first + i for i, line in enumerate(source) if marker in line]
        if len(hits) != 1:
            raise RuntimeError(f'{function.__name__}: marker must occur once: {marker}')
        at[hits[0]] = (marker, probe)
    seen = {}

    def local(frame, event, arg):
        if event == 'line' and frame.f_lineno in at and at[frame.f_lineno][0] not in seen:
            marker, probe = at[frame.f_lineno]
            seen[marker] = probe(frame.f_locals)
            if len(seen) == len(at):
                raise _Captured
        return local

    code = function.__code__
    sys.settrace(lambda frame, event, arg: local if frame.f_code is code else None)
    try:
        function(*args)
    except _Captured:
        pass
    finally:
        sys.settrace(None)
    record = {}
    for values in seen.values():
        record.update(values)
    return record


def sample_stage(record, size):
    """Shape a captured pair sample; pairs stay null when the reference returned early."""
    pairs = record.get('pairs')
    return {'candidates': record['candidates'], 'segments': encode(record['segments']),
            'length': encode(record['length']),
            'pairs': pairs,
            'chosen': encode(record['chosen']) if pairs is not None and pairs > size else None,
            'ii': encode(record.get('ii')), 'jj': encode(record.get('jj'))}


def geometry_sample(lines, shape):
    record = capture(image_geometry.estimate_segments, (lines, shape), {
        'indices = np.argsort(-length,kind="stable")': lambda f: {'candidates': len(f['lines'])},
        'n = len(lines)': lambda f: {'segments': f['lines'], 'length': f['length']},
        'if len(ii)>CONFIG["max_pairs"]:': lambda f: {'pairs': len(f['ii'])},
        'q = (t[ii]-t[jj])/(c[ii]-c[jj])': lambda f: {
            'chosen': f.get('chosen'), 'ii': f['ii'], 'jj': f['jj']},
    })
    return sample_stage(record, SAMPLE_SIZES['geometry'])


def features_sample(image):
    record = capture(image_features.horizontal_families, (image,), {
        "idx=np.argsort(-length,kind='stable')[:1200]": lambda f: {'candidates': len(f['segments'])},
        'n=len(segments)': lambda f: {'segments': f['segments'], 'length': f['length']},
        'if len(ii)>4096:': lambda f: {'pairs': len(f['ii'])},
        # idx holds the drawn sample only when the line above drew one.
        'vp=np.cross(lines[ii],lines[jj])': lambda f: {
            'chosen': f['idx'], 'ii': f['ii'], 'jj': f['jj']},
    })
    return sample_stage(record, SAMPLE_SIZES['features'])


def geometry_stage(estimate):
    record = dataclasses.asdict(estimate)
    for key in ('angle_deg', 'diagnostic_angle_deg', 'inverse_vp_distance', 'support', 'x_span'):
        record[key] = None if record[key] is None else encode(float(record[key]))
    return record


def families_stage(families):
    return [{'vp': encode(f['vp']), 'weight': encode(f['weight']), 'n': f['n'],
             'span': encode(f['span'])} for f in families]


def align_signs(expected, actual, flips):
    """Flip each native vanishing point to the reference's sign, which LAPACK chooses."""
    if not (isinstance(expected, list) and isinstance(actual, list)):
        return actual
    aligned = []
    for e, a in zip(expected, actual):
        a = dict(a)
        if isinstance(a.get('vp'), dict) and np.dot(decode(e['vp']), decode(a['vp'])) < 0:
            a['vp'] = encode(-decode(a['vp']))
            flips.append(a)
        aligned.append(a)
    return aligned + actual[len(expected):]


def image_stage(image):
    return {'height': image.shape[0], 'width': image.shape[1],
            'sha256': hashlib.sha256(np.ascontiguousarray(image).tobytes()).hexdigest()}


def floats(mapping):
    return None if mapping is None else {key: encode(value) for key, value in mapping.items()}


def prediction_stage(path):
    result = image_analysis.predict_image(MODEL, path)
    angle = result['diagnostic_angle_deg']
    return {'status': result['status'], 'angle': None if angle is None else encode(angle),
            'conflicting_weak_geometry': image_analysis_helper.conflicting_weak_geometry(result)}


def stage(function, *args):
    """A stage value, or the error the reference raised, as the probe prints it."""
    try:
        return function(*args)
    except Exception as error:  # noqa: BLE001 - every failure is a comparable outcome
        return {'error': str(error)}


def analysis_stages(name, path, image, lines, shape):
    """Every stage after segment detection, as the reference computes it from path."""
    return {
        'geometry_sample': stage(geometry_sample, lines, shape),
        'features_sample': stage(features_sample, image),
        'geometry': stage(lambda: geometry_stage(image_geometry.estimate_segments(lines, shape))),
        'families': stage(lambda: families_stage(image_features.horizontal_families(image))),
        'distributions': stage(lambda: floats(image_features.line_distributions(image))),
        'features': stage(lambda: floats(image_features.analysis_features(
            path, MODEL['orientation_caps_deg'])[0])),
        'prediction': stage(prediction_stage, path),
        'payload': image_analysis_helper.analyze(name, path),
    }


def reference(path):
    record = {'image': path.name}
    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        record['decode'] = {'error': f'Cannot read image: {path}'}
        record['payload'] = image_analysis_helper.analyze(path.name, path)
        return record
    work, lines = image_geometry.detect_segments(image)
    record.update(decode=image_stage(image), resize=image_stage(work), segments=encode(lines))
    record.update(analysis_stages(path.name, path, image, lines, work.shape))
    return record


@contextlib.contextmanager
def substituted(lines, shape):
    """Make image_features take lines as the detection of every image it reads."""
    work = np.zeros(shape, np.uint8)
    saved = image_features.detect_segments, image_features.cv2
    image_features.detect_segments = lambda image: (work, lines)
    image_features.cv2 = types.SimpleNamespace(imread=lambda *args: work,
                                               IMREAD_GRAYSCALE=cv2.IMREAD_GRAYSCALE)
    try:
        yield work
    finally:
        image_features.detect_segments, image_features.cv2 = saved


def fuzz_reference(name, height, width, lines):
    with substituted(lines, (height, width)) as work:
        return {'case': name, **analysis_stages(name, Path(name), work, lines, (height, width))}


def run_probe_cases(probe, path):
    result = subprocess.run([str(probe), '--segments', str(path)], capture_output=True, text=True)
    if result.returncode:
        raise SystemExit(f'{probe} exited with {result.returncode}: {result.stderr.strip()}')
    return {record['case']: record for record in map(json.loads, result.stdout.splitlines())}


def run_helper(helper, path, directory):
    """The payload the helper writes for path, as Lightroom would run it."""
    output = directory / f'{path.name}.json'
    result = subprocess.run([str(helper), '--id', path.name, '--image', str(path),
                             '--output', str(output)], capture_output=True, text=True, timeout=60)
    if result.returncode:
        return {'error': f'exit status {result.returncode}: {result.stderr.strip()}'}
    return json.loads(output.read_text())


def comparable(record):
    """Drop timings, which differ by nature, and add Lightroom's deadband side."""
    record = dict(record)
    for stage in ('payload', 'helper'):
        if isinstance(record.get(stage), dict):
            record[stage] = {key: value for key, value in record[stage].items()
                             if key not in ('timing', 'elapsed_seconds')}
    prediction = record.get('prediction')
    if isinstance(prediction, dict) and isinstance(prediction.get('angle'), dict):
        angle = float(decode(prediction['angle']))
        side = 'inside' if abs(angle) < DEADBAND_DEG else 'positive' if angle > 0 else 'negative'
        record['prediction'] = dict(prediction, deadband=side)
    return record


def run_probe(probe, paths):
    result = subprocess.run([str(probe), *map(str, paths)], capture_output=True, text=True)
    if result.returncode:
        raise SystemExit(f'{probe} exited with {result.returncode}: {result.stderr.strip()}')
    records = [json.loads(line) for line in result.stdout.splitlines()]
    return {Path(record['image']).name: record for record in records}


def differences(where, expected, actual, tolerance, worst=None):
    """Yield one description per differing value; worst[0] tracks the largest float difference."""
    worst = [0.0] if worst is None else worst
    if isinstance(expected, dict) and 'hex' in expected:
        if not (isinstance(actual, dict) and 'hex' in actual):
            yield f'{where}: expected an array, got {type(actual).__name__}'
            return
        if (expected['dtype'], expected['shape']) != (actual['dtype'], actual['shape']):
            yield (f'{where}: {expected["dtype"]}{expected["shape"]} != '
                   f'{actual["dtype"]}{actual["shape"]}')
            return
        a, b = decode(expected).ravel(), decode(actual).ravel()
        if a.dtype.kind == 'f' and a.size:
            gap = np.abs(a - b)
            worst[0] = max(worst[0], float(np.max(np.where(np.isnan(a) & np.isnan(b), 0, gap))))
        if tolerance is None or a.dtype.kind != 'f':
            differ = a.view(f'u{a.itemsize}') != b.view(f'u{b.itemsize}')
        else:
            differ = ~((np.abs(a - b) <= tolerance) | (np.isnan(a) & np.isnan(b)))
        if differ.any():
            i = int(np.flatnonzero(differ)[0])
            yield (f'{where}: {int(differ.sum())} of {a.size} differ; '
                   f'first at flat index {i}: {a[i]!r} != {b[i]!r}')
    elif isinstance(expected, list):
        if not isinstance(actual, list) or len(expected) != len(actual):
            yield f'{where}: {len(expected)} items != {actual if actual is None else len(actual)}'
            return
        for i, (e, a) in enumerate(zip(expected, actual)):
            yield from differences(f'{where}[{i}]', e, a, tolerance, worst)
    elif isinstance(expected, dict):
        if not isinstance(actual, dict) or expected.keys() != actual.keys():
            yield f'{where}: keys {sorted(expected)} != {sorted(actual or {})}'
            return
        for key in expected:
            yield from differences(f'{where}.{key}', expected[key], actual[key], tolerance, worst)
    elif isinstance(expected, float):
        if not isinstance(actual, (int, float)) or isinstance(actual, bool):
            yield f'{where}: {expected!r} != {actual!r}'
            return
        worst[0] = max(worst[0], abs(expected - actual))
        if not (abs(expected - actual) <= tolerance if tolerance is not None else expected == actual):
            yield f'{where}: {expected!r} != {actual!r}'
    elif expected != actual or type(expected) is not type(actual):
        yield f'{where}: {expected!r} != {actual!r}'


def regime(pairs, size):
    """Branch of Generator.choice(pairs, size, replace=False) in NumPy 2.5.3."""
    if pairs is None:
        return 'early-return'
    if pairs <= size:
        return 'no-sample'
    if pairs > 10000 and size > pairs // 50:
        return 'tail-shuffle'
    return 'floyd-small' if pairs <= 10000 else 'floyd-large'


def branches(record):
    hit = analysis_branches(record)
    if 'segments' in record:
        hit.add('resize:scaled' if record['resize'] != record['decode'] else 'resize:none')
        segments = record['segments']['shape'][0]
        if segments == 0:
            hit.add('segments:none')
        if segments < 8:
            hit.add('segments:few')
    for site, size in SAMPLE_SIZES.items():
        sample = record.get(f'{site}_sample')
        if sample is None or 'error' in sample:
            continue
        if sample['candidates'] > SEGMENT_CAPS[site]:
            hit.add(f'{site}:cap')
        hit.add(f'{site}:{regime(sample["pairs"], size)}')
    return hit


def angle_of(field):
    return None if field is None else float(decode(field))


def pair_branch(a, b):
    """Which way analysis_features treats a pair of family vanishing points."""
    p, q = np.array(decode(a['vp'])), np.array(decode(b['vp']))
    if np.degrees(np.arccos(np.clip(abs(p @ q), 0, 1))) < 15:
        return 'pair:under-15-apart'
    horizon = np.cross(p, q)
    angle = (np.degrees(np.arctan2(horizon[0], horizon[1])) + 90) % 180 - 90
    return 'pair:steeper-than-15' if abs(angle) > 15 else 'pair:candidate'


def analysis_branches(record):
    hit = set()
    geometry, families = record.get('geometry'), record.get('families')
    features, prediction = record.get('features'), record.get('prediction')
    if isinstance(geometry, dict) and 'reason' in geometry:
        hit.add(f'reason:{geometry["reason"]}')
    if isinstance(families, list):
        hit.add(f'families:{len(families)}')
    if isinstance(features, dict) and 'error' not in features:
        hit.update(pair_branch(a, b) for i, a in enumerate(families) for b in families[i + 1:])
        distributions = record['distributions']
        for axis in 'hv':
            if any(angle_of(distributions[f'{axis}{cap}_support']) == 0
                   for cap in MODEL['orientation_caps_deg']):
                hit.add(f'bucket:{axis}-empty')
    if isinstance(prediction, dict) and prediction.get('angle') is not None:
        angle = angle_of(prediction['angle'])
        sign = 'positive' if angle > 0 else 'negative'
        hit.add(f'angle:{sign}')
        if abs(angle) > 15:
            hit.add('angle:beyond-15')
        if 0.025 <= abs(angle) <= 0.075:
            hit.add(f'angle:near-deadband-{sign}')
        if prediction['status'] == 'prediction':
            hit.add(f'conflicting:{str(prediction["conflicting_weak_geometry"]).lower()}')
    hit.add(f'kind:{record["payload"]["kind"]}')
    return hit


def summary_row(record):
    def size(stage):
        value = record.get(stage)
        return 'error' if value is None or 'error' in value else f'{value["width"]}x{value["height"]}'

    def sample(site):
        stage = record.get(f'{site}_sample')
        if stage is None or 'error' in stage:
            return f'{"-":>5} {"-":>8} {"-":<12}'
        pairs = '-' if stage['pairs'] is None else stage['pairs']
        return f'{stage["candidates"]:>5} {pairs:>8} {regime(stage["pairs"], SAMPLE_SIZES[site]):<12}'
    segments = record['segments']['shape'][0] if 'segments' in record else '-'
    payload = record['payload']
    outcome = payload['kind'] if payload['kind'] != 'none' else payload['detail'][:12]
    return (f'{record["image"]:<22} {size("decode"):>9} {size("resize"):>9} '
            f'{segments:>6}  {sample("geometry")}  {sample("features")}  {outcome}')


def compare(name, expected, actual, worst, flips):
    """Describe every stage where actual differs from the reference record expected."""
    if actual is None:
        return [f'{name}: missing from probe output']
    expected, actual = comparable(expected), comparable(actual)
    failures = [f'{name}: {stage}: not computed by the reference' for stage in STAGES
                if stage in actual and stage not in expected]
    for stage, tolerance in STAGES.items():
        if stage not in expected:
            continue
        if stage not in actual:
            failures.append(f'{name}: {stage}: missing from probe output')
            continue
        value = (align_signs(expected[stage], actual[stage], flips) if stage == 'families'
                 else actual[stage])
        failures += [f'{name}: {difference}' for difference in
                     differences(stage, expected[stage], value, tolerance, worst[stage])]
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe', type=Path, default=PROBE)
    parser.add_argument('--helper', type=Path, default=HELPER)
    parser.add_argument('--output', type=Path, default=OUTPUT,
                        help='Directory for the corpus and both stage dumps')
    parser.add_argument('--fuzz', type=int, default=300, metavar='N',
                        help='Number of generated segment cases (default: %(default)s)')
    args = parser.parse_args()
    if not Path(cv2.__file__).resolve().is_relative_to(MINIMAL_CV.resolve()):
        raise SystemExit('Run scripts/build-minimal-opencv.py first')
    if not (args.probe.is_file() and args.helper.is_file()):
        raise SystemExit('Run scripts/build-image-analysis-helper.py first')
    paths = generate_corpus(args.output / 'corpus')
    expected = [reference(path) for path in paths]
    actual = run_probe(args.probe, paths)
    (args.output / 'helper').mkdir(exist_ok=True)
    for path, record in zip(paths, expected):
        record['helper'] = record['payload']
        if path.name in actual:
            actual[path.name]['helper'] = run_helper(args.helper, path, args.output / 'helper')
    started = time.monotonic()
    cases = [*fixed_cases(), *fuzz_cases(args.fuzz)]
    write_cases(cases, args.output / 'fuzz-cases.txt')
    fuzzed = [fuzz_reference(*case) for case in cases]
    fuzzed_actual = run_probe_cases(args.probe, args.output / 'fuzz-cases.txt')
    fuzz_seconds = time.monotonic() - started
    for name, records in (('reference', expected + fuzzed),
                          ('probe', [*actual.values(), *fuzzed_actual.values()])):
        with open(args.output / f'{name}.jsonl', 'w') as stream:
            stream.writelines(json.dumps(record) + '\n' for record in records)

    print(f'reference: {Path(cv2.__file__).parent.relative_to(ROOT)} (OpenCV {cv2.__version__}),'
          f' NumPy {np.__version__}')
    print(f'{"image":<22} {"decoded":>9} {"work":>9} {"segs":>6}  '
          f'{"vert":>5} {"pairs":>8} {"geometry":<12}  {"horiz":>5} {"pairs":>8} {"features":<12}'
          f'  outcome')
    failures, worst, flips = [], {stage: [0.0] for stage in STAGES}, []
    corpus, fuzz = {}, {}
    for record in expected:
        print(summary_row(record))
        for branch in branches(record):
            corpus.setdefault(branch, []).append(record['image'])
        failures += compare(record['image'], record, actual.get(record['image']), worst, flips)
    for record in fuzzed:
        for branch in branches(record):
            if record['case'] in FIXED_CASES:
                corpus.setdefault(branch, []).append(record['case'])
            else:
                fuzz[branch] = fuzz.get(branch, 0) + 1
        failures += compare(record['case'], record, fuzzed_actual.get(record['case']), worst, flips)
    random = fuzzed[len(FIXED_CASES):]
    kinds = {kind: sum(record['payload']['kind'] == kind for record in random)
             for kind in ('horizon', 'none', 'error')}
    print(f'\n{len(random)} fuzz cases in {fuzz_seconds:.1f} s: ' +
          ', '.join(f'{count} {kind}' for kind, count in kinds.items()))
    print('\nlargest float difference per stage (tolerance):')
    for stage, tolerance in STAGES.items():
        print(f'  {stage:<22} {worst[stage][0]:.3g} ({"exact" if tolerance is None else tolerance})')
    print(f'vanishing points compared after a sign flip: {len(flips)}')
    print('\nbranches (images and fixed segment cases; fuzz cases):')
    for branch in BRANCHES:
        reached = ', '.join(corpus.get(branch, [])) or '-'
        print(f'  {branch:<38} {reached}; {fuzz.get(branch, 0)}'
              f'{"" if branch in corpus else "  NOT REACHED"}')
    failures += [f'no image or fixed segment case reaches {branch}' for branch in BRANCHES
                 if branch not in corpus]
    if failures:
        print('\nfailures:', *failures[:50], sep='\n  ')
        raise SystemExit(1)
    print(f'\n{len(expected)} images, {len(FIXED_CASES)} fixed and {len(random)} fuzz segment cases '
          f'match the reference in every stage: {", ".join(STAGES)}')


if __name__ == '__main__':
    main()
