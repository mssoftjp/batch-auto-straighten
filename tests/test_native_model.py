"""The native model header carries the bundled model exactly and rejects what load_model rejects."""
import copy
import importlib.util
import json
import math
from pathlib import Path
import re
import subprocess
import sys

import pytest
from batch_auto_straighten.image_analysis import load_model

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/generate-native-model.py'
MODEL = ROOT / 'src/batch_auto_straighten/models/image-analysis-v1.json'
spec = importlib.util.spec_from_file_location('generate_native_model', SCRIPT)
generator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generator)


def test_header_holds_the_exact_model_and_configuration(tmp_path):
    header = tmp_path / 'model.hpp'
    subprocess.run([sys.executable, '-I', str(SCRIPT), str(header)], check=True)
    text = header.read_text()
    model = json.loads(MODEL.read_text())
    pairs = re.findall(r'\{"(\w+)", (-?0x[0-9a-f.]+p[+-]\d+)\}', text)
    assert pairs == [(name, float(model['coefficients'][name]).hex()) for name in model['feature_names']]
    assert float.fromhex(re.search(r'intercept = (\S+);', text)[1]) == model['intercept']
    block = text.split('namespace config {')[1].split('}')[0]
    config = dict(re.findall(r'constexpr (?:int64_t|double) (\w+) = (\S+);', block))
    assert {name: (int(value) if '0x' not in value else float.fromhex(value))
            for name, value in config.items()} == model['geometry_config']
    assert 'orientation_caps_deg[] = {10, 20, 30};' in text


def _mutations():
    yield 'schema', lambda m: m.update(schema='other')
    yield 'feature_version', lambda m: m.update(feature_version='other')
    yield 'feature_sha', lambda m: m.update(feature_implementation_sha256='0' * 64)
    yield 'geometry_sha', lambda m: m.update(geometry_implementation_sha256='0' * 64)
    yield 'config', lambda m: m['geometry_config'].update(residual_deg=0.6)
    yield 'cap_value', lambda m: m.update(orientation_caps_deg=[10, 15])
    yield 'cap_repeat', lambda m: m.update(orientation_caps_deg=[10, 10])
    yield 'cap_empty', lambda m: m.update(orientation_caps_deg=[])
    yield 'name_missing', lambda m: m['feature_names'].pop()
    yield 'name_repeat', lambda m: m['feature_names'].append(m['feature_names'][0])
    yield 'coefficient_nan', lambda m: m['coefficients'].update(v10_mode=math.nan)
    yield 'intercept_inf', lambda m: m.update(intercept=math.inf)
    yield 'intercept_text', lambda m: m.update(intercept='0.1')


@pytest.mark.parametrize('mutate', [m for _, m in _mutations()], ids=[n for n, _ in _mutations()])
def test_generator_rejects_what_load_model_rejects(tmp_path, mutate):
    model = copy.deepcopy(json.loads(MODEL.read_text()))
    mutate(model)
    path = tmp_path / 'model.json'
    path.write_text(json.dumps(model))
    with pytest.raises(ValueError) as reference:
        load_model(path)
    with pytest.raises(ValueError) as generated:
        generator.check(model)
    assert str(generated.value) == str(reference.value)


def test_generator_accepts_the_bundled_model():
    generator.check(json.loads(MODEL.read_text()))
    load_model(MODEL)
