"""Build a self-contained macOS .lrplugin zip; optionally sign native components."""
import argparse
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from release_privacy import check_bundle
import native_compat
from build_plugin import LIGHTROOM_SOURCE, copy_lightroom_sources, prepare_build_directory
OPENCV_LICENSES = ROOT / '.local/opencv-minimal/install/share/licenses/opencv5'
OPENCV_SOURCE = ROOT / '.local/opencv-source/opencv-5.0.0'
HELPERS = ('horizon-helper', 'image-analysis-helper')
PLUGIN_STEM = 'BatchAutoStraighten'
DISTRIBUTION_BUNDLE_NAME = f'{PLUGIN_STEM}.lrplugin'


def distribution_archive_name(version, arch):
    return f'{PLUGIN_STEM}-{version}-macos-{arch}.zip'


def run(*args, **kwargs):
    subprocess.run([str(arg) for arg in args], check=True, **kwargs)


def check_signing_identity(identity):
    """Accept no identity (local ad-hoc packaging) or a Developer ID Application identity."""
    if identity is not None and not (identity.startswith('Developer ID Application:')
                                     or re.fullmatch(r'[A-Fa-f0-9]{40}', identity)):
        raise ValueError('An explicit Developer ID Application identity is required')


def sign_helpers(bundle, identity):
    for name in HELPERS:
        run('/usr/bin/codesign', '--force', '--sign', identity, '--timestamp', '--options', 'runtime',
            '--identifier', f'jp.mssoft.lightroom.batchautostraighten.{name}', bundle / 'bin' / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--signing-identity', help='Developer ID Application identity; omission keeps local ad-hoc packaging')
    parser.add_argument('--work-dir', type=Path, help='New build directory; never replaces the active Lightroom copy')
    parser.add_argument('--output-dir', type=Path, help='New directory for the ZIP (default: out/unsigned)')
    args = parser.parse_args()
    try:
        check_signing_identity(args.signing_identity)
    except ValueError as error:
        parser.error(str(error))
    signing = args.signing_identity is not None
    if signing and os.environ.get('GITHUB_ACTIONS') == 'true':
        parser.error('Developer ID signing is local-only; do not use hosted workflow credentials')
    if signing and (args.work_dir is None or args.output_dir is None):
        parser.error('Signed packaging requires new --work-dir and --output-dir paths')
    if sys.platform != 'darwin':
        raise SystemExit('Build this package on macOS')
    arch = platform.machine()
    if arch != 'arm64':
        raise SystemExit('Build this package on Apple silicon')
    version = re.search(r'display = "([0-9.]+)"',
                        (LIGHTROOM_SOURCE / 'Info.lua').read_text()).group(1)
    work = args.work_dir.resolve() if args.work_dir else ROOT / '.local' / 'package-build' / arch
    output = args.output_dir.resolve() if args.output_dir else ROOT / 'out' / 'unsigned'
    if args.output_dir:
        output.mkdir(parents=True, exist_ok=False)
    if args.work_dir:
        work.mkdir(parents=True, exist_ok=False)
    else:
        prepare_build_directory(work)
    bundle = work / DISTRIBUTION_BUNDLE_NAME
    bundle.mkdir()
    copy_lightroom_sources(bundle)
    for name in ('LICENSE', 'NOTICE', 'README.md'):
        shutil.copy2(ROOT / name, bundle / name)
    run('bash', ROOT / 'scripts/build-horizon-helper.sh', bundle)
    run(sys.executable, ROOT / 'scripts/build-image-analysis-helper.py', bundle)
    if signing:
        sign_helpers(bundle, args.signing_identity)
    licenses = bundle / 'licenses'
    licenses.mkdir()
    shutil.copy2(ROOT / 'licenses/numpy-random-LICENSE.txt', licenses)
    shutil.copytree(OPENCV_LICENSES, licenses / 'opencv-built-components')
    for name in ('LICENSE', '3rdparty/libjpeg-turbo/LICENSE.md',
                 '3rdparty/libjpeg-turbo/README.ijg', '3rdparty/libpng/LICENSE',
                 '3rdparty/zlib/LICENSE', '3rdparty/ittnotify/include/ittnotify.h',
                 'hal/carotene/include/carotene/definitions.hpp',
                 'modules/flann/include/opencv2/flann.hpp',
                 'modules/flann/include/opencv2/flann/defines.h'):
        target = licenses / 'opencv' / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(OPENCV_SOURCE / name, target)
    # Validate assembled bytes, not just source or Git ignore rules.
    check_bundle(bundle)
    native_compat.check_bundle(bundle)
    output.mkdir(parents=True, exist_ok=True)
    archive = output / distribution_archive_name(version, arch)
    run('ditto', '-c', '-k', '--keepParent', '--norsrc', '--noextattr', bundle, archive)
    print(f'Package: {archive}')
    print(f'Plugin: {bundle}')


if __name__ == '__main__':
    main()
