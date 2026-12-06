"""Bundled native code must load on the oldest supported macOS."""
import importlib.util
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import native_compat  # noqa: E402


def _compile(tmp_path, output, minimum, *extra):
    source = tmp_path / 'main.c'
    source.write_text('int main(void) { return 0; }\n')
    output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(['xcrun', 'clang', f'-mmacosx-version-min={minimum}', '-o', str(output),
                    str(source), *extra], check=True, capture_output=True)
    return output


def test_accepts_supported_minimum_and_ignores_scripts(tmp_path):
    bundle = tmp_path / 'Plugin.lrplugin'
    _compile(tmp_path, bundle / 'bin/tool', native_compat.MACOS_MINIMUM)
    (bundle / 'bin/launcher').write_text('#!/bin/sh\nexec "$0.real" "$@"\n')
    native_compat.check_bundle(bundle)


def test_rejects_code_built_for_a_newer_macos(tmp_path, monkeypatch):
    # Stay within the SDK of an older CI image: lower the floor, not raise the build.
    monkeypatch.setattr(native_compat, 'MACOS_MINIMUM', '15.0')
    bundle = tmp_path / 'Plugin.lrplugin'
    _compile(tmp_path, bundle / 'bin/tool', '15.0')
    _compile(tmp_path, bundle / 'bin/newer-tool', '26.0')
    with pytest.raises(ValueError) as error:
        native_compat.check_bundle(bundle)
    assert 'bin/newer-tool: requires macOS 26.0' in str(error.value)
    assert 'bin/tool' not in str(error.value)


def test_rejects_libraries_outside_the_bundle_and_system(tmp_path):
    bundle = tmp_path / 'Plugin.lrplugin'
    external = tmp_path / 'external/libextra.dylib'
    _compile(tmp_path, external, native_compat.MACOS_MINIMUM, '-dynamiclib',
             f'-Wl,-install_name,{external}')
    _compile(tmp_path, bundle / 'bin/tool', native_compat.MACOS_MINIMUM, str(external))
    with pytest.raises(ValueError) as error:
        native_compat.check_bundle(bundle)
    assert f'bin/tool: loads {external}' in str(error.value)


@pytest.mark.parametrize('prefix', ['@rpath', '@loader_path', '@executable_path'])
def test_rejects_libraries_loaded_relative_to_the_bundle(tmp_path, prefix):
    bundle = tmp_path / 'Plugin.lrplugin'
    library = bundle / 'bin/libextra.dylib'
    _compile(tmp_path, library, native_compat.MACOS_MINIMUM, '-dynamiclib',
             f'-Wl,-install_name,{prefix}/libextra.dylib')
    _compile(tmp_path, bundle / 'bin/tool', native_compat.MACOS_MINIMUM, str(library))
    with pytest.raises(ValueError) as error:
        native_compat.check_bundle(bundle)
    assert f'bin/tool: loads {prefix}/libextra.dylib' in str(error.value)


def test_every_native_build_uses_the_same_minimum():
    script = (ROOT / 'scripts/build-horizon-helper.sh').read_text()
    assert f'-apple-macos{native_compat.MACOS_MINIMUM}"' in script
    spec = importlib.util.spec_from_file_location('opencv_build', ROOT / 'scripts/build-minimal-opencv.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    options = builder.cmake_options(Path('/install'))
    assert options['CMAKE_OSX_DEPLOYMENT_TARGET'] == native_compat.MACOS_MINIMUM
    spec = importlib.util.spec_from_file_location('helper_build', ROOT / 'scripts/build-image-analysis-helper.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    assert builder.cmake_options()['CMAKE_OSX_DEPLOYMENT_TARGET'] == native_compat.MACOS_MINIMUM


def test_packaging_checks_native_compatibility():
    source = (ROOT / 'scripts/package-plugin.py').read_text()
    assert 'native_compat.check_bundle(bundle)' in source


def test_rejects_static_libraries_built_for_a_newer_macos(tmp_path, monkeypatch):
    # The linked helper records the linker's minimum, not that of its object code.
    monkeypatch.setattr(native_compat, 'MACOS_MINIMUM', '15.0')
    libraries = tmp_path / 'lib'
    for name, minimum in (('current', '15.0'), ('newer', '26.0')):
        source = tmp_path / f'{name}.c'
        source.write_text(f'int {name}(void) {{ return 0; }}\n')
        subprocess.run(['xcrun', 'clang', '-c', f'-mmacosx-version-min={minimum}',
                        '-o', str(tmp_path / f'{name}.o'), str(source)], check=True)
        (libraries / '3rdparty').mkdir(parents=True, exist_ok=True)
        subprocess.run(['xcrun', 'libtool', '-static', '-o', str(libraries / '3rdparty' / f'lib{name}.a'),
                        str(tmp_path / f'{name}.o')], check=True, capture_output=True)
    with pytest.raises(ValueError) as error:
        native_compat.check_static_libraries(libraries)
    assert '3rdparty/libnewer.a: built for macOS 26.0' in str(error.value)
    assert 'libcurrent' not in str(error.value)


def test_helper_build_checks_the_opencv_libraries_first():
    source = (ROOT / 'scripts/build-image-analysis-helper.py').read_text()
    assert source.index('check_static_libraries(') < source.index("'--build'")
