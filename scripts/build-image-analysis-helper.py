"""Build the native image-analysis helper and its parity probe against the minimal static OpenCV.

CMake derives the link line from the OpenCV install's package files. Both
binaries must load on MACOS_MINIMUM and must not record local paths. The probe
is for development only. Given a plug-in bundle, the helper is also copied to
its bin/, where Lightroom runs it.
"""
import argparse
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from native_compat import MACOS_MINIMUM, check_bundle, check_static_libraries  # noqa: E402
OPENCV = ROOT / '.local/opencv-minimal/install/lib/cmake/opencv5'
BUILD = ROOT / '.local/native/build'
BIN = ROOT / '.local/native/bin'
HELPER = BIN / 'image-analysis-helper'
PROBE = BIN / 'image-analysis-probe'


def prefix_map_flag():
    spec = importlib.util.spec_from_file_location('opencv_build', ROOT / 'scripts/build-minimal-opencv.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    return builder.prefix_map_flag(ROOT)


def cmake_options():
    return {
        'CMAKE_BUILD_TYPE': 'Release',
        'CMAKE_MAKE_PROGRAM': Path(sys.executable).parent / 'ninja',
        'CMAKE_OSX_ARCHITECTURES': 'arm64',
        'CMAKE_OSX_DEPLOYMENT_TARGET': MACOS_MINIMUM,
        # NumPy rounds every operation; a fused multiply-add would change results.
        'CMAKE_CXX_FLAGS': f'{prefix_map_flag()} -ffp-contract=off',
        'CMAKE_RUNTIME_OUTPUT_DIRECTORY': BIN,
        'OpenCV_DIR': OPENCV,
        # Runs scripts/generate-native-model.py, which needs only the standard library.
        'Python3_EXECUTABLE': sys.executable,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', nargs='?', type=Path,
                        help='plug-in bundle whose bin/ receives the helper')
    bundle = parser.parse_args().bundle
    if not (OPENCV / 'OpenCVConfig.cmake').is_file():
        raise SystemExit('Run scripts/build-minimal-opencv.py first')
    try:
        check_static_libraries(OPENCV.parents[1])
    except ValueError as error:
        raise SystemExit(f'{error}\nRebuild with scripts/build-minimal-opencv.py') from None
    cmake = Path(sys.executable).parent / 'cmake'
    subprocess.run([str(cmake), '-S', str(ROOT / 'src/native'), '-B', str(BUILD), '-G', 'Ninja',
                    *[f'-D{k}={v}' for k, v in cmake_options().items()]], check=True)
    subprocess.run([str(cmake), '--build', str(BUILD)], check=True)
    check_bundle(BIN)
    for executable in (HELPER, PROBE):
        binary = executable.read_bytes()
        for path in (b'/Users/', str(ROOT).encode()):
            if path in binary:
                raise SystemExit(f'{executable} records a local path: {path.decode()}')
        print(executable)
    if bundle:
        target = bundle / 'bin' / HELPER.name
        target.parent.mkdir(parents=True, exist_ok=True)
        # A new file: macOS kills a signed binary whose bytes change in place.
        target.unlink(missing_ok=True)
        shutil.copy2(HELPER, target)
        print(target)


if __name__ == '__main__':
    main()
