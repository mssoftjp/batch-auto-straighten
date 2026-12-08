# Development

This repository contains the source needed to build Batch Auto Straighten.
Generated plug-in folders are kept out of Git. Users install the signed, notarized
ZIP or DMG attached to a GitHub Release; see [RELEASING.md](RELEASING.md).

## Repository layout

```text
src/
  lightroom/                 Lua plug-in code, strings and interface resources
    Resources/              Small, uncompressed PDF vector icons
  native/                   Swift camera metadata and crop-preview helper, C++ image-analysis helper
  batch_auto_straighten/     Python reference image analysis, for development and tests
    models/                 Model, compiled into the C++ helper
  installer/                Offline installation guide included in the DMG
scripts/                    Build, version, release and publication tools
tests/                      Python, Lua and native regression tests
docs/                       Development and release guides
licenses/                   Third-party license texts copied into releases
README.md                   User guide, English first with Japanese translation
CHANGELOG.md                Release changes
LICENSE                     License for this project's original code and model
NOTICE                      Third-party attribution and license inventory
SECURITY.md                 Security reporting instructions
pyproject.toml              Python package, dependency and test configuration
setup.cfg                   Python intermediate build directory
.github/                    Hosted CI and packaging checks
.githooks/                  Local publication checks
```

`src/` contains the product code and resources that become part of the plug-in
or installer, including both native helpers. The installation HTML lives with
the installer rather than with the build scripts.

`batch_auto_straighten/` is the Python import package, not a redundant copy of
the repository name. It is the reference that the C++ image-analysis helper is
checked against, and its model is the source of the helper's coefficients; no
Python ships in the plug-in. Imports, tests and the editable install use this
name. Keeping this boundary keeps Python modules out of the directories that
hold Lua and native files. Package discovery is restricted to this Python
package.

`scripts/` runs on the developer's machine or in CI to build and check products,
and `tests/` verifies them; neither is runtime code. `docs/` describes development
and release operations. Files at the root stay easy for users and tools to find.

The license files serve three different purposes: `LICENSE` covers the original
work, `NOTICE` lists third-party origins and license references, and `licenses/`
stores third-party license texts. Release packaging also adds the license texts
of the OpenCV build that the image-analysis helper links statically. See
`NOTICE` for the paths in the source repository and in the package.

## Runtime responsibilities

| Module | Responsibility |
|---|---|
| `BatchAutoStraighten.lua` | Batch lifetime, cancellation, grouping and the decision to apply each correction. |
| `CropControl.lua` | Lightroom selection/module ownership, crop-tool readiness and stable save verification. |
| `DirectCrop.lua` | Eligibility and geometry for crop writes that avoid opening Develop. |
| `HorizonMath.lua`, `RunPolicy.lua`, `GroupPlan.lua` | Angle math, user options and reference-photo selection. |
| `HelperLaunch.lua`, `HelperProtocol.lua` | Bounded helper invocation and validation of its JSON response. |
| `PhotoMarks.lua`, `QuickCollection.lua` | Queued photo marks, conflict checks and persistence verification. |
| `SaveCheckpoint.lua`, `RecoveryDialog.lua` | Durable evidence for the active save and recovery after interruption. |
| `RunReport.lua`, `ResultDialog.lua` | Shared result counts, diagnostic text and the results table. |
| `StartDialog.lua`, `ReviewDialog.lua`, `FallbackDialog.lua`, `PluginInfoProvider.lua` | Settings, angle approval, the camera-data fallback prompt and plug-in information. |
| `Localization.lua` | Read current translations when Lightroom retains a stale dictionary after reload. |

The batch owns changes to the selection and module state. Crop and mark writes
must recheck that state and the relevant settings after any SDK call that can
yield. An applied angle becomes a shared reference only after its complete crop
has settled. A reference photo that needs no correction takes both its shared
angle and its settings from a single unchanged catalog snapshot; when Develop is
open, the Develop control is also checked against that angle. Keep these guards
when changing how work is scheduled.

Save through `photo:applyDevelopSettings` in Library whenever `DirectCrop`
accepts the photo, in both display modes. `LrDevelopController` writes give no
completion signal, and Lightroom can ignore them, sometimes for the rest of the
readback window; they remain only for photos `DirectCrop` rejects. Show each
photo then opens the saved photo in Develop without writing to it, and stops
the batch if opening Develop changes the photo's settings. A changed crop or
angle also marks that photo Needs review; other filled-in settings keep its result.

RAW photos with unresolved As Shot white balance are prepared before the
analysis baseline is fixed. A preview request, or a read-only Develop load when
the preview is cached, lets Lightroom materialize those values. Preparation
guards existing settings and the photo's edit time; analysis then requests a
fresh preview and uses the normal strict comparison and save checks.

Results open after the progress context exits and its asynchronous UI teardown
has settled, on completion as well as cancellation and error paths. Keep the
run lock through that handoff. Results keep five aligned columns, a fixed header,
and all rows in one scrolling table. Details belong to their photo row; do not
replace the table with flattened list titles or a separate selected-row panel.
Rows to check come first (the photo the batch stopped at, then Needs review,
Skipped and Unprocessed), each group in selection order; the run report keeps
selection order. Details show only the plain reason. The internal reason and
error text of a Needs review row go in that cell's tooltip as one short line
without the home folder, because users report problems with a screenshot of it.
Validate large reports in Lightroom, including scrolling and closing the dialog.

Camera-level readers in `CameraRoll.swift` follow each vendor's record
structure and never consult a list of camera models. A model name is read only
where one tag has two incompatible layouts, as on the Pentax K-3 Mark III. Nikon
bodies encrypt the level inside ShotInfo, and its offset table differs by body,
so the reader decrypts it and accepts only the one block whose size, angle range
and accelerometer samples match an orientation record. A pitch beyond 60°, or a
Pentax or Ricoh up/down flag, reports `camera_level_vertical`; data that cannot
be read reports `camera_metadata_unavailable`. In camera-level mode, either
result, or Develop edits that the level cannot account for, opens
`FallbackDialog` before any image analysis. Its All Remaining answers last only
for the current batch and are never saved.

The current helper and checkpoint schemas are persisted contracts and are
independent of the plug-in version. Keep schema checks, recovery records,
camera-format readers and Lightroom normalization rules, even when removing
development-era code. The publication checker still inspects historical model
paths because it audits reachable Git history, and the release tools must be able
to resume from saved receipts.

The Python model pins the implementation hashes of `image_features.py` and
`image_geometry.py`. A change to either file requires reviewing model
consistency; the loader deliberately rejects a model paired with different
source bytes.

## Generated and local files

| Location | Purpose |
|---|---|
| `.local/development/BatchAutoStraighten.lrdevplugin/` | Generated development plug-in. |
| `.local/native/` | Native image-analysis build, the helper and the parity probe. |
| `.local/package-build/` | Default unsigned packaging work. |
| `.local/python-build/` | Python wheel build intermediates. |
| `.local/` (other subdirectories) | Local dependency builds, caches and private development material. |
| `.venv/` | Local Python environment. |
| `out/unsigned/` | Unsigned ZIPs for local or CI checks. |
| `out/releases/<candidate>/` | Isolated signing work and notarization records. |
| `out/public-assets/<release>/` | Verified ZIP/DMG and checksums exported for publication. |

Use `.local/` for intermediate work and `out/` for archives and release work.
The build scripts do not create top-level `build/` or `dist/` directories.
Keep existing release directories where they are, because saved DMG records can
refer to a completed ZIP by its absolute path. New release candidates use the
layout above. Only the files exported under `out/public-assets/` are intended for
publication.

These locations and all `.lrplugin` / `.lrdevplugin` directories are ignored.
`.gitignore` publishes `src/`, `scripts/`, `tests/`, `docs/`, `licenses/`,
`.github/` and `.githooks/` as whole directories and lists only root files
individually, so new source files in these directories need no allowlist entry.
Caches, generated plug-in bundles, Finder metadata and local test fixtures stay
excluded. Keep local notes and temporary material under `.local/`.

The publication checker applies the ignore rules saved with each snapshot it
inspects, including nested `.gitignore` files. Historical snapshots are checked
against their own rules.

The release assembly copies `src/lightroom/` using the same Git ignore rules,
including rules in nested `.gitignore` files. New Lua modules, translations and
resources are included automatically; the ignore files themselves are not
bundled. The angle-link icons are original vector paths stored as text-only PDFs,
so no generated raster files or fonts are needed.

ZIP and DMG assets, together with `SHA256SUMS`, are published through GitHub
Releases after the checks in [RELEASING.md](RELEASING.md). The repository's source
archives are for development. Generated folders and private release records stay
local.

## Build and test

Run these commands from the repository root. Development requires macOS 26 or
later, the Xcode command line tools, Python 3.12 or later, and Lua 5.1 or LuaJIT
for the Lua tests.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev,package]'
.venv/bin/python scripts/build-minimal-opencv.py
.venv/bin/python scripts/build_plugin.py
```

The OpenCV build downloads its pinned source archive if it is not already cached
and builds static libraries for the image-analysis helper, plus Python bindings
for the reference. Rebuild it after changing the Python version; each run starts
from empty build and install folders. `build_plugin.py`
empties the development plug-in folder, copies the Lua sources and builds both
native helpers into its `bin/`.

To assemble a self-contained test ZIP:

```sh
.venv/bin/python scripts/package-plugin.py
```

The packager writes to `out/unsigned/` by default and keeps its temporary work
under `.local/package-build/`. Without `--signing-identity`, the helpers keep the
ad-hoc signatures the linker gives them.

The package must load on the oldest supported macOS (`MACOS_MINIMUM` in
`scripts/native_compat.py`). Both helpers and OpenCV are built for it. The
packager checks every Mach-O file in the assembled bundle and stops if one
requires a newer macOS or loads a library from outside the system. A linked
helper records only the linker's minimum, so the helper build first checks that
the static OpenCV libraries were built for `MACOS_MINIMUM`. If it reports a newer
macOS, rebuild OpenCV with `scripts/build-minimal-opencv.py`.
`scripts/smoke-helpers.py --zip PATH` extracts a ZIP and runs each helper on a
synthetic tilted scene using only the standard library; `--plugin PATH` takes an
extracted plug-in instead.

In Lightroom Classic's Plug-in Manager, add
`.local/development/BatchAutoStraighten.lrdevplugin`. After editing source, build
again and reload that same copy. Quit Lightroom or let any active plug-in run
finish before rebuilding. This copy is for local development only.

```sh
.venv/bin/python scripts/manage-version.py --check
.venv/bin/python -m pytest
for test_file in tests/*.lua; do
  luajit "$test_file"
done
```

Tests build the helpers under `.local/` and do not write binaries into `src/`.
The Lua suite runs the real runtime modules against a mocked SDK, covering
cancellation, concurrent edits, delayed saves, RAW/HEIF matching and recovery. The Python tests cover the native helpers, image analysis, assembly and
release tools, and also check module inclusion and translation completeness.

Follow [COPY_STYLE.md](COPY_STYLE.md) when editing UI text. Keep `LOC` text,
English and Japanese translation keys and format arguments in sync, and remove
both translations when a key is no longer used. Reload the built plug-in in
Lightroom to check labels and tooltips; automated checks cannot confirm that the
UI looks right.

## Native image-analysis port

The C++ files in `src/native/` port the image analysis and are checked against the
Python package, which stays the reference. The port repeats NumPy's float64
operations one at a time, so it is built with `-ffp-contract=off`, and makes
the same Accelerate BLAS and LAPACK calls as NumPy. It builds two programs: the
`image-analysis-helper` that Lightroom runs, and a probe that prints every
intermediate stage, for development only. Build both and compare them with the
reference:

```sh
.venv/bin/python scripts/build-minimal-opencv.py
.venv/bin/python scripts/build-image-analysis-helper.py
.venv/bin/python scripts/native-parity.py
```

`build-image-analysis-helper.py` links the static OpenCV through its CMake
package files and writes both programs to `.local/native/bin/`. Given a plug-in
bundle, as `build_plugin.py` and `package-plugin.py` do, it also copies the
helper to the bundle's `bin/`. The build first runs
`scripts/generate-native-model.py`, which applies the checks of `load_model` to
`src/batch_auto_straighten/models/image-analysis-v1.json` and writes its
coefficients and `geometry_config` to `.local/native/build/generated/model.hpp`.
The C++ code takes every configuration constant from that header.

`native-parity.py` writes a synthetic JPEG corpus to `.local/native-parity/` and
runs the reference with the same minimal OpenCV build. It then compares each
stage the probe prints, from decoding through the estimates, features and
prediction to the helper payload, then runs the helper itself on each image.
The corpus includes grayscale and color JPEGs, an EXIF-rotated image,
perspective scenes, and an empty and a corrupt file. Generated segment sets
then go past the line detector into both sides: the fixed cases in
`FIXED_CASES`, each from its own seed, and 300 fuzz cases by default, or
`--fuzz N`. The run reports the largest difference in each stage and counts
vanishing points that match only after a sign flip. Stages match exactly unless
`STAGES` sets a tolerance. The run fails if the images and the fixed cases do
not reach every branch in `BRANCHES`, so coverage never depends on the fuzz
count; add a fixed case when a new branch needs one. Both stage dumps are kept
beside the corpus.

The helper takes exactly `--id ID --image PATH --output PATH`; the model is
compiled in. It writes the payload to a new file beside `PATH` and renames it
over `PATH`, so a link there is replaced, not followed. Every analysis failure,
an unreadable image included, is a `kind: "error"` payload with exit status 0.
Only argument errors, an output that resolves to the image, and an unwritable
output exit non-zero, and SIGALRM ends a run after 15 seconds.
`tests/test_native_helper.py` checks this contract on the built helper and
passes its payloads through `HelperProtocol.lua`.

`tests/test_native_rng.py` compiles the port of NumPy's `choice` and compares it
with `tests/data/numpy-choice.json`. Run that file directly to regenerate the
fixture after a NumPy upgrade. `tests/test_native_model.py` checks that the
generator rejects every model `load_model` rejects. `tests/test_native_round.py`
checks the port of Python's `round(x, 1)` on the values where rounding `x * 10`
instead gives another result, which the fuzzer is too unlikely to hit.
`tests/test_native_parity.py` runs the harness and is skipped when the minimal
OpenCV build is absent.
