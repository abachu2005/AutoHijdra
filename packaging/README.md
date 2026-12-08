# AutoHijdra release packaging

This directory builds native desktop downloads without modifying the existing
test workflow. Builds are intentionally lean: they include the desktop reviewer
and its Python dependencies, but never nnU-Net, PyTorch, patient data, or
Charité research-model weights.

## Versioning

The next package version is provisionally 0.2.1; publication and installer
availability are established by verified release assets, not by this document.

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
python packaging/verify_build.py --app packaging/dist/AutoHijdra --launch --command-line
```

On macOS, pass `packaging/dist/AutoHijdra.app`. Verification checks the desktop
executable, the resource registry and the licence notices, rejects common
model-weight file extensions, and can perform a short offscreen GUI launch and
exercise synthetic CT/mask import, fourteen-region review, immutable correction,
approval invalidation, finalization, JSON/CSV/HTML exports and saved-case reopening
through eighteen bundled executable launches. It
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

Distributions that are never bundled (nnU-Net and PyTorch) are left out.
Build-time tools are not attributed merely for use during building; embedded
PyInstaller runtime hooks/loader are inventoried separately.
The post-Analysis collector inventories actual modules, native libraries and
runtime hooks in `BUNDLED_COMPONENTS.json`, with installed versions and
component-specific licence-file hashes. `verify_build.py` fails on missing
required component attribution or altered licence files, as well as missing
`LICENSE`, `NOTICE`, `THIRD_PARTY_NOTICES.md` or either Qt licence text. The collection
is covered by `tests/test_distribution.py`. Each current native build is checked
by `verify_build.py` in CI. These automated checks do not establish whether
historical 0.1.1 installers contain the notices; inspect the actual bundle's
`licenses` folder when auditing a specific release.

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
dispatch is tested from source (`tests/test_distribution.py`) and in current
native builds by `verify_build.py --command-line`, which exercises the synthetic
saved review/correction/export workflow. The release workflow repeats
packaged-artifact checks.

## Research model setup

The Charité entries in `src/autohijdra/resources/models.json` are
CC-BY-NC-4.0 and explicitly non-redistributable. No release job downloads or
bundles them.

Authorized researchers must separately:

1. build the anatomy atlas with
   `autohijdra atlas build --accept-noncommercial-license` and verify it with
   `autohijdra atlas verify` (the atlas is not in the bundle);
2. install a compatible nnU-Net v2 and PyTorch runtime in a separate environment
   (neither is in the bundle; AutoHijdra is not published on PyPI);
3. obtain the checkpoint and its required `plans.json` and `dataset.json`
   companions from the official sources and accept their terms,
   either by hand or with
   `autohijdra models fetch --accept-noncommercial-license`, which downloads
   to the researcher's machine and verifies the checksums;
4. check all three files with `autohijdra models verify`; and
5. run `autohijdra run`, with `--nnunet-executable` when nnU-Net is not on
   `PATH`, and `--atlas-directory` if the atlas is outside its default location.

The full procedure is in
[docs/MODEL_AND_ATLAS_SETUP.md](../docs/MODEL_AND_ATLAS_SETUP.md).

Imported-mask workflows require the atlas but not model weights or nnU-Net.
Manual CT-only desktop review needs neither the atlas nor model runtime.
Keep weights outside the app
bundle and follow institutional governance for both model files and CT data.

## CI behavior

`.github/workflows/release-build.yml` runs on valid version tags or manual
dispatch. It tests first, builds natively on each OS, verifies the unpackaged
app, packages it, uploads short-lived GitHub Actions artifacts, and completes
only after a final job has downloaded all three native artifacts and verified
their recorded SHA-256 checksums.

On version tags, publication depends on both the software/evidence job and
the all-three-native-installers gate. It also requires successful test and
quickstart workflows for the same commit. The workflow assembles validated
positive-allowlist source and pixel-free evidence archives, native installers,
version metadata, citation metadata, verification and publication attestations,
and checksums. It uploads them to a draft, verifies every uploaded digest,
and only then publishes the release. A failed native build blocks publication;
native installers are not optional in this workflow.

The workflow uses the scoped GitHub Actions token. It does not deploy the static
page or perform developer signing/notarization. Once uploaded assets pass
verification it publishes the release with `--latest`.
`packaging/download/version.json` remains `"status": "unpublished"` until the
referenced assets are published and verified. Source/evidence availability does
not imply native installer availability. The page uses the hashed `downloads`
and `release_assets` entries, never the legacy `files` templates.

After publishing matching local archive bytes at the versioned GitHub release:

```bash
python packaging/update_download_manifest.py \
  --release-url https://github.com/OWNER/REPOSITORY/releases/tag/v0.2.1 \
  --assets release-assets --source-evidence
python packaging/sync_version.py --check --expect 0.2.1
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
object. Zenodo deposition is explicitly deferred for v0.2.1; validate locally
without credentials, network calls or receipt writes:

```bash
python packaging/publish_zenodo.py --validate-only \
  --metadata packaging/zenodo_metadata.json \
  --asset release-assets/AutoHijdra-source.zip \
  --asset release-assets/AutoHijdra-technical-evidence.zip \
  --receipt .research-cache/zenodo-receipt.json
```

If deposition is later authorized, supply `ZENODO_ACCESS_TOKEN` or
`ZENODO_TOKEN` in the local environment. A new operation requires a fresh
receipt path; omit `--publish` to leave an editable draft. For an interrupted
operation, use the same inputs and receipt with `--resume`. Recovery reconciles
remote asset checksums and metadata before retrying writes. An ambiguous
creation requires manually identifying the deposition and adding
`--deposition-id ID` to `--resume`; it never repeats creation blindly.
An ambiguous publication is reconciled read-only and cannot blindly repeat
publication. No deposit or DOI is claimed by local validation.
