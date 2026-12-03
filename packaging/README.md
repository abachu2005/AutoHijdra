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
executable and resource registry, rejects common model-weight file extensions,
and can perform a short offscreen GUI launch. It does not validate clinical
behavior, signing, notarization, or installation on a clean machine.

## Research model setup

The Charité entries in `src/autohijdra/resources/models.json` are
CC-BY-NC-4.0 and explicitly non-redistributable. No release job downloads or
bundles them.

Authorized researchers must separately:

1. obtain weights through the official model source and accept its terms;
2. install a compatible nnU-Net v2 runtime locally;
3. calculate the exact weight file's SHA-256 digest; and
4. provide `--model-file`, `--model-sha256`, and optionally
   `--nnunet-executable` to `autohijdra run`.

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
  --release-url http[local-path] \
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
