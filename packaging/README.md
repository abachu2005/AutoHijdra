# AutoHijdra release packaging

This directory builds native desktop downloads without modifying the existing
test workflow. Builds are intentionally lean: they include the desktop reviewer
and its Python dependencies, but never nnU-Net, PyTorch, patient data, or
Charité research-model weights.

## Versioning

`src/autohijdra/__init__.py` is the source version. Keep the project metadata,
Windows installer, and static download metadata synchronized:

```bash
python packaging/sync_version.py --check
python packaging/sync_version.py
```

Release tags must be exactly `vMAJOR.MINOR.PATCH`; CI checks that the tag and
all version copies agree before building. To bump a release, update the package
and project versions through the normal project change, then run the second
command to propagate that version only to packaging-owned files.

## Local builds

Install the project and build dependencies:

```bash
python -m pip install '.[desktop,test]'
python -m pip install pyinstaller
pyinstaller packaging/autohijdra.spec --noconfirm --clean \
  --distpath packaging/dist --workpath packaging/build
```

Then package on the target operating system:

- macOS: `bash packaging/macos/build_dmg.sh`
- Windows: run Inno Setup on `packaging/windows/installer.iss`
- Linux: put `appimagetool` on `PATH`, then run
  `bash packaging/linux/build_appimage.sh`

Check the generated app bundle before packaging:

```bash
python packaging/verify_build.py --app packaging/dist/AutoHijdra --launch
```

On macOS, pass `packaging/dist/AutoHijdra.app`. Verification checks the desktop
executable, the resource registry and the licence notices, rejects common
model-weight file extensions, and can perform a short offscreen GUI launch. It
does not validate clinical behavior, signing, notarization, or installation on
a clean machine.

## Licence notices in the bundle

`autohijdra.spec` calls `license_datas()` in `packaging/collect_licenses.py`
and places the result in a `licenses` folder of the bundle:

- `LICENSE`, `NOTICE` and `THIRD_PARTY_NOTICES.md` of AutoHijdra;
- `Qt-PySide6/LGPL-3.0.txt` and `Qt-PySide6/GPL-3.0.txt`, copied from
  `packaging/licenses/` (Qt for Python is used under the LGPL; PyInstaller
  keeps the Qt libraries as separate, replaceable files);
- one folder per bundled Python distribution with the licence and notice
  files found in its installed metadata.

Distributions that are never bundled (nnU-Net, PyTorch, the build tools) are
left out. `verify_build.py` fails when `LICENSE`, `NOTICE`,
`THIRD_PARTY_NOTICES.md` or either Qt licence text is missing. The collection
is covered by `tests/test_distribution.py`. As of 2026-12-04 no installer has
been built with it, because PyInstaller is not available in the development
environment; open the `licenses` folder of the first build and check it.

## Command line inside the installed application

The bundle's entry point (`packaging/autohijdra_app.py`) opens the desktop
reviewer when started without arguments and otherwise passes its arguments to
the `autohijdra` command-line interface. Installer users can therefore run,
for example:

```bash
AutoHijdra --version
AutoHijdra demo synthetic --output demo
AutoHijdra atlas build --accept-noncommercial-license
AutoHijdra models verify
```

The executable is `AutoHijdra.app/Contents/MacOS/AutoHijdra` on macOS and
`AutoHijdra.exe` on Windows. The Windows build is a windowed application, so
its console output may not appear in the terminal that started it. The
dispatch is tested from source (`tests/test_distribution.py`), not from a
built bundle.

## Research model setup

The Charité entries in `src/autohijdra/resources/models.json` are
CC-BY-NC-4.0 and explicitly non-redistributable. No release job downloads or
bundles them.

Authorized researchers must separately:

1. install a compatible nnU-Net v2 runtime locally (it is not in the bundle);
2. obtain the weights from the official model source and accept its terms,
   either by hand or with
   `autohijdra models fetch --accept-noncommercial-license`, which downloads
   to the researcher's machine and verifies the checksums;
3. check the files with `autohijdra models verify`; and
4. run `autohijdra run`, with `--nnunet-executable` when nnU-Net is not on
   `PATH`.

The full procedure is in
[docs/MODEL_AND_ATLAS_SETUP.md](../docs/MODEL_AND_ATLAS_SETUP.md).

Imported-mask workflows do not require weights. Keep weights outside the app
bundle and follow institutional governance for both model files and CT data.

## CI behavior

`.github/workflows/release-build.yml` runs on valid version tags or manual
dispatch. It tests first, builds natively on each OS, verifies the unpackaged
app, packages it, uploads short-lived GitHub Actions artifacts, and completes
only after a final job has downloaded all three native artifacts and verified
their recorded SHA-256 checksums.

On version tags, the independent software/evidence job creates the GitHub
Release after public-profile clean-wheel verification and attaches validated
positive-allowlist source and pixel-free evidence archives, the protocol, and
checksums. It requires the committed terminal public-cohort summary. Optional
native installer builds do not block this software/evidence publication; the
installer job attaches binaries only after all native checks pass.

The workflow uses the scoped GitHub Actions token. It does not deploy the static
page, sign binaries, or promote a `latest` download.
`packaging/download/version.json` remains `"status": "unpublished"` until the
referenced assets are published and verified. Source/evidence availability does
not imply native installer availability. The page uses the hashed `downloads`
and `release_assets` entries, never the legacy `files` templates.

After publishing matching local archive bytes at the versioned GitHub release:

```bash
python packaging/update_download_manifest.py \
  --release-url https://github.com/OWNER/REPOSITORY/releases/tag/v0.1.1 \
  --assets release-assets --source-evidence
python packaging/sync_version.py --check --expect 0.1.1
```

This mode requires `AutoHijdra-source.zip` and
`AutoHijdra-technical-evidence.zip` to pass the archive validator, match the release,
and have complete evidence accounting. Partial evidence is not promoted to a
complete release. It enables only source/evidence links and clears installer
availability. Without `--source-evidence`, the updater retains the all-three-native-
installers requirement and hashes the verified local installer bytes. The updater
does not upload assets or query GitHub; publication must already have succeeded.
Run `sync_version.py --check` after updating publication metadata: the mutating
sync command deliberately resets availability to unpublished.

For Zenodo, `packaging/zenodo_metadata.json` is an unwrapped software metadata
object validated locally before creating a deposition. Supply
`ZENODO_ACCESS_TOKEN` or `ZENODO_TOKEN` in the local environment and invoke
`packaging/publish_zenodo.py` with the prepared archives and a fresh receipt
path. Without a token, publication remains pending; no DOI is fabricated.
