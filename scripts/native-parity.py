"""Compare the native probe with the Python reference, stage by stage.

Development only; neither this script nor the probe ships. The reference runs
with the minimal OpenCV build that the probe links, on a synthetic JPEG corpus
generated here, and the corpus must reach every branch in BRANCHES.

Stage values are JSON. Arrays and floats travel as typed little-endian bytes,
so exact stages compare bits, not decimal text.
"""
import argparse
import dataclasses
import hashlib
import inspect
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
MINIMAL_CV = ROOT / '.local/opencv-minimal/install/python'
PROBE = ROOT / '.local/native/bin/image-analysis-probe'
HELPER = ROOT / '.local/native/bin/image-analysis-helper'
OUTPUT = ROOT / '.local/native-parity'
MODEL_PATH = ROOT / 'src/batch_auto_straighten/models/image-analysis-v1.json'

sys.path[:0] = [str(MINIMAL_CV), str(ROOT / 'src')]
import cv2  # noqa: E402
import numpy as np  # noqa: E402
from batch_auto_straighten import (  # noqa: E402
    image_analysis, image_analysis_helper, image_features, image_geometry)

MODEL = image_analysis.load_model(MODEL_PATH)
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
BRANCHES = ('resize:none', 'resize:scaled', 'segments:none', 'segments:few',
            *(f'{site}:cap' for site in SAMPLE_SIZES),
            *(f'{site}:{regime}' for site in SAMPLE_SIZES for regime in REGIMES))

# name: (height, width, seed, line families). A family is
# (count, angle in degrees from horizontal, angle jitter, length range in pixels).
VERTICAL, HORIZONTAL = 90, 0
CORPUS = {
    'blank': (900, 1200, 1, ()),
    'sparse': (1000, 1500, 2, ((2, VERTICAL, 4, (300, 500)),)),
    'light': (1100, 1400, 3, ((12, VERTICAL, 10, (200, 400)),
                              (14, HORIZONTAL, 25, (200, 400)))),
    'boundary-1600': (1200, 1600, 4, ((25, VERTICAL, 12, (200, 420)),
                                      (30, HORIZONTAL, 25, (150, 400)))),
    'scaled-tail': (1800, 2400, 5, ((80, VERTICAL, 12, (250, 600)),
                                    (100, HORIZONTAL, 30, (250, 600)))),
    'dense-vertical': (2400, 3200, 6, ((2000, VERTICAL, 10, (90, 150)),
                                       (60, HORIZONTAL, 25, (300, 700)))),
    'dense-horizontal': (1600, 1200, 7, ((950, HORIZONTAL, 30, (70, 120)),
                                         (18, VERTICAL, 10, (200, 500)))),
    'half-even': (3200, 2401, 8, ((260, VERTICAL, 15, (200, 500)),
                                  (450, HORIZONTAL, 40, (150, 500)))),
}


def synthesize(height, width, seed, families):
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
    noisy = image + rng.normal(0, 3, image.shape)
    ok, data = cv2.imencode('.jpg', np.clip(noisy, 0, 255).astype(np.uint8),
                            [cv2.IMWRITE_JPEG_QUALITY, 92])
    assert ok
    return data.tobytes()


def generate_corpus(directory):
    directory.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, (height, width, seed, families) in CORPUS.items():
        path = directory / f'{name}.jpg'
        path.write_bytes(synthesize(height, width, seed, families))
        paths.append(path)
    return paths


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


def analysis_stages(name, path, image, lines, shape, bundle):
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
        'payload': image_analysis_helper.analyze(name, path, bundle),
    }


def reference(path, bundle):
    record = {'image': path.name}
    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        record['decode'] = {'error': f'Cannot read image: {path}'}
        record['payload'] = image_analysis_helper.analyze(path.name, path, bundle)
        return record
    work, lines = image_geometry.detect_segments(image)
    record.update(decode=image_stage(image), resize=image_stage(work), segments=encode(lines))
    record.update(analysis_stages(path.name, path, image, lines, work.shape, bundle))
    return record


def make_bundle(directory):
    """The files image_analysis_helper.analyze loads, for the reference's own runtime."""
    (directory / 'python').mkdir(parents=True, exist_ok=True)
    (directory / 'models').mkdir(exist_ok=True)
    (directory / 'python/runtime.json').write_text(json.dumps(
        {'opencv_version': cv2.__version__, 'numpy_version': np.__version__}))
    shutil.copyfile(MODEL_PATH, directory / 'models/image-analysis-v1.json')
    return directory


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
    hit = set()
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
    args = parser.parse_args()
    if not Path(cv2.__file__).resolve().is_relative_to(MINIMAL_CV.resolve()):
        raise SystemExit('Run scripts/build-minimal-opencv.py first')
    if not (args.probe.is_file() and args.helper.is_file()):
        raise SystemExit('Run scripts/build-native-probe.py first')
    paths = generate_corpus(args.output / 'corpus')
    bundle = make_bundle(args.output / 'bundle')
    expected = [reference(path, bundle) for path in paths]
    actual = run_probe(args.probe, paths)
    (args.output / 'helper').mkdir(exist_ok=True)
    for path, record in zip(paths, expected):
        record['helper'] = record['payload']
        if path.name in actual:
            actual[path.name]['helper'] = run_helper(args.helper, path, args.output / 'helper')
    for name, records in (('reference', expected), ('probe', list(actual.values()))):
        with open(args.output / f'{name}.jsonl', 'w') as stream:
            stream.writelines(json.dumps(record) + '\n' for record in records)

    print(f'reference: {Path(cv2.__file__).parent.relative_to(ROOT)} (OpenCV {cv2.__version__}),'
          f' NumPy {np.__version__}')
    print(f'{"image":<22} {"decoded":>9} {"work":>9} {"segs":>6}  '
          f'{"vert":>5} {"pairs":>8} {"geometry":<12}  {"horiz":>5} {"pairs":>8} {"features":<12}'
          f'  outcome')
    failures, reached, worst, flips = [], {}, {stage: [0.0] for stage in STAGES}, []
    for record in expected:
        print(summary_row(record))
        for branch in branches(record):
            reached.setdefault(branch, []).append(record['image'])
        failures += compare(record['image'], record, actual.get(record['image']), worst, flips)
    print('\nlargest float difference per stage (tolerance):')
    for stage, tolerance in STAGES.items():
        print(f'  {stage:<22} {worst[stage][0]:.3g} ({"exact" if tolerance is None else tolerance})')
    print(f'vanishing points compared after a sign flip: {len(flips)}')
    print('\nbranches:')
    for branch in BRANCHES:
        print(f'  {branch:<22} {", ".join(reached.get(branch, [])) or "NOT REACHED"}')
    failures += [f'corpus never reaches {branch}' for branch in BRANCHES if branch not in reached]
    if failures:
        print('\nfailures:', *failures, sep='\n  ')
        raise SystemExit(1)
    print(f'\n{len(expected)} images match the reference in every stage: {", ".join(STAGES)}')


if __name__ == '__main__':
    main()
