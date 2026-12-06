"""Check that bundled native code can load on the oldest supported macOS.

A newer build machine silently raises the minimum macOS of anything built or
installed on it. Mach-O files record that minimum, so the assembled bundle is
checked directly rather than trusting where its parts came from. Every bundled
Mach-O file is standalone, so it may load only system libraries.
"""
from pathlib import Path
import subprocess

# Keep in sync with README's requirements; tests check every native build uses it.
MACOS_MINIMUM = '26.0'
_MACHO_MAGICS = {bytes.fromhex(magic) for magic in
                 ('cffaedfe', 'cefaedfe', 'feedfacf', 'feedface', 'cafebabe', 'bebafeca')}
_ALLOWED_LOAD_PREFIXES = ('/usr/lib/', '/System/Library/')
_LOAD_COMMANDS = {'LC_LOAD_DYLIB', 'LC_LOAD_WEAK_DYLIB', 'LC_REEXPORT_DYLIB',
                  'LC_LAZY_LOAD_DYLIB', 'LC_LOAD_UPWARD_DYLIB'}


def _version(text):
    return tuple(int(part) for part in text.split('.'))


def _is_macho(path):
    with open(path, 'rb') as stream:
        return stream.read(4) in _MACHO_MAGICS


def _inspect(path):
    """Return the minimum macOS versions and libraries a Mach-O file records."""
    text = subprocess.run(['xcrun', 'otool', '-arch', 'all', '-l', str(path)],
                          check=True, capture_output=True, text=True).stdout
    minimums, loads, command = [], [], None
    for line in text.splitlines():
        words = line.split()
        if len(words) < 2:
            continue
        if words[0] == 'cmd':
            command = words[1]
        elif command == 'LC_BUILD_VERSION' and words[0] == 'minos':
            minimums.append(words[1])
        elif command == 'LC_VERSION_MIN_MACOSX' and words[0] == 'version':
            minimums.append(words[1])
        elif command in _LOAD_COMMANDS and words[0] == 'name':
            loads.append(words[1])
    return minimums, loads


def _too_new(minimums):
    return [minimum for minimum in sorted(set(minimums)) if _version(minimum) > _version(MACOS_MINIMUM)]


def problems(bundle):
    bundle = Path(bundle)
    found = []
    for path in sorted(bundle.rglob('*')):
        if path.is_symlink() or not path.is_file() or not _is_macho(path):
            continue
        relative = path.relative_to(bundle).as_posix()
        minimums, loads = _inspect(path)
        for minimum in _too_new(minimums):
            found.append(f'{relative}: requires macOS {minimum}')
        for name in loads:
            if not name.startswith(_ALLOWED_LOAD_PREFIXES):
                found.append(f'{relative}: loads {name}')
    return found


def check_bundle(bundle):
    found = problems(bundle)
    if found:
        raise ValueError(f'Native code must load on macOS {MACOS_MINIMUM} using only '
                         'system libraries:\n' + '\n'.join(found))


def check_static_libraries(directory):
    """Reject static libraries whose object code targets a newer macOS.

    A linked executable records the linker's minimum, so check_bundle cannot see
    object code built for a newer macOS.
    """
    directory = Path(directory)
    found = [f'{path.relative_to(directory).as_posix()}: built for macOS {minimum}'
             for path in sorted(directory.rglob('*.a')) for minimum in _too_new(_inspect(path)[0])]
    if found:
        raise ValueError(f'Static libraries must target macOS {MACOS_MINIMUM}:\n' + '\n'.join(found))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    check_bundle(parser.parse_args().bundle)
