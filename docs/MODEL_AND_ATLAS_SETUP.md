# Setting up the anatomy atlas and the segmentation model

Neither asset is part of AutoHijdra. Both come from third parties under
noncommercial licences, and neither is bundled in the repository, the wheel,
the release archives or the installers. Two commands set them up on your
machine. Each downloads only after you pass a flag that acknowledges the
licence, and each checks every file against a pinned SHA-256.

| Asset | Needed for | Licence | Download size | Command |
| --- | --- | --- | --- | --- |
| Anatomy atlas | Any processing of a blood mask: imported masks and CT-only | CC BY-NC-SA 4.0 | under 1 MB | `autohijdra atlas build` |
| Segmentation model | CT-only processing | Weights CC BY-NC 4.0 | 349 MB | `autohijdra models fetch` |
| nnU-Net v2 and PyTorch | CT-only processing | Apache-2.0; BSD-3-Clause | several hundred MB to several GB | `python -m pip install torch nnunetv2` in a separate environment, or `python -m pip install -e '.[nnunet]'` from this checkout |

Manual CT-only review in the desktop needs none of them.

Read [THIRD_PARTY_ASSETS.md](THIRD_PARTY_ASSETS.md) before using either asset.
Passing the acknowledgement flag means accepting the upstream terms:
noncommercial use, attribution, and share-alike for the atlas.

This page describes the provisional 0.2.1 package, retaining the asset setup
commands introduced in 0.2.0. Release 0.1.1 has none of these commands.
AutoHijdra is not published on PyPI: install AutoHijdra from the source checkout,
a locally built wheel, or a verified release installer. The installers exclude
nnU-Net and PyTorch, so their users need the separate runtime environment below.

`autohijdra doctor` shows at any time which of the pieces below are in place.

## Anatomy atlas

An atlas directory holds two files:

- `template_2mm.nii.gz`, a CT intensity template;
- `hijdra_regions_2mm.nii.gz`, fourteen region labels on the same grid.

The template is the Muschelli high-resolution CT template. The region labels
do not exist upstream; AutoHijdra derives them from the template's CSF and
structure labels. They are search compartments defined by this project, not
published Hijdra anatomy, and no anatomist has reviewed them.

### Build it

```bash
autohijdra atlas build --accept-noncommercial-license
```

This downloads five files of the template from a pinned upstream commit
(`muschellij2/high_res_ct_template` at `135392e7782eb87b923c054ada1c50f97034e431`),
checks the SHA-256 of each against values pinned in the code, derives the
region labels, and writes `template_2mm.nii.gz`, `hijdra_regions_2mm.nii.gz`
and `manifest.json` to `~/.autohijdra/atlas`. It refuses to overwrite an
existing directory.

- `--destination DIR` writes the atlas somewhere else.
- `--source DIR` uses a folder that already holds the five template files
  (`template_2mm.nii.gz`, `csf_2mm.nii.gz`, `lateral_ventricles_2mm.nii.gz`,
  `structures_2mm.nii.gz`, `structure_labels.csv`) instead of downloading,
  for a machine without network access. The same checksums apply.
- Without `--accept-noncommercial-license` the command stops before
  downloading anything and names the licence.

From a source checkout, `python research/tools/build_hijdra_atlas.py SOURCE
DESTINATION` runs the same builder on a folder of downloaded template files.

### Check it

```bash
autohijdra atlas verify
```

prints the SHA-256 of both files, whether the directory is a structurally
valid atlas, and whether it is byte-identical to the reference build:

```text
template_2mm.nii.gz: sha256 6fe77e2396d112bc1408fae4f5b2a9dd3e345841652dfbbd09abb50cd2202fbc
hijdra_regions_2mm.nii.gz: sha256 bb376c755c016e289cbbba91dfa9b885b2f61f3e6432246c6783240d8e441391
```

These are the atlas hashes recorded in the run specification of the published
0.1.1 public evaluation, which ran on Linux. A build on macOS on 2026-12-04
with the command above produced the same two values. A different atlas that
is structurally valid is accepted by the pipeline and reported as "not the
reference build", so that results can be attributed to the right atlas.

### Where AutoHijdra looks for it

In this order: the `--atlas-directory` option; the environment variable
`AUTOHIJDRA_ATLAS_DIR`; `~/.autohijdra/atlas`, if it holds an atlas. This
applies to `run`, `imported-mask`, `batch`, `doctor`, `atlas verify` and the
desktop. In the desktop, **Atlas setup** selects a folder for the session, and
a model profile (below) can name one.

*Run on 2026-12-04:* `atlas build` with the real download, `atlas build
--source`, `atlas verify`, and processing with the resulting atlas.

## Segmentation model (required for CT-only inference)

CT-only processing runs the Charité multiclass aSAH nnU-Net on your machine
through an nnU-Net v2 installation. Only the 3D full-resolution checkpoint is
supported. The 2D checkpoint is listed in the registry without a SHA-256,
because none has been verified by this project; `models fetch` refuses it.
Imported-mask processing does not need a segmentation model, but it still
requires a usable anatomy atlas.

The model's measured behaviour on public data under releases 0.1.1 and 0.2.0 is in
[PUBLIC_DATA_REPRODUCTION.md](PUBLIC_DATA_REPRODUCTION.md). Read that before
relying on the output; overlap with reference masks was low on both public
cohorts.

The historical 2026-12-04 setup audit ran `models`, `models verify` and `doctor`;
`models fetch` against a small local stand-in for the upstream record (the
licence refusal, a verified download, a rejected checksum, and an
already-complete directory); and `run` with a stub program in place of
`nnUNetv2_predict`. That audit did not run the real 349 MB download or
install nnU-Net/PyTorch and perform real inference. The current
[public-data workflow](PUBLIC_DATA_REPRODUCTION.md#current-executable-real-data-verification-route)
separately exercises upstream acquisition, verification and inference.
Its terminal reports and the versioned release's publication attestation,
not the historical stand-in tests or these instructions, establish what ran.

### 1. Install nnU-Net v2

From the root of a source checkout, in the environment used for AutoHijdra:

```bash
python -m pip install -e '.[nnunet]'
```

The `nnunet` extra declares `nnunetv2` and `torch`. AutoHijdra itself never
imports them; it runs the `nnUNetv2_predict` program as a subprocess. You can
therefore also install nnU-Net in an environment of its own and pass the
program's path with `--nnunet-executable`:

```bash
python3 -m venv ~/nnunet-env
~/nnunet-env/bin/python -m pip install torch nnunetv2
```

On Windows, create the environment with `py -3.12 -m venv nnunet-env`,
install with `nnunet-env\Scripts\python.exe -m pip install torch nnunetv2`,
and pass `nnunet-env\Scripts\nnUNetv2_predict.exe` as the executable.

Notes from the project's own records:

- The 0.1.1 evaluation ran on Linux x86-64 without a GPU, using CPU-only
  PyTorch 2.14.0.
- On one Linux cluster nnU-Net 2.8.1 could not be installed under Python 3.11
  and needed Python 3.12
  (`research/protocols/public-ct-loyola-gpu-20261203.md`).
- Follow the PyTorch installation instructions for your platform if you need a
  specific CPU or GPU build.

### 2. Fetch and verify the model files

```bash
autohijdra models fetch --accept-noncommercial-license
autohijdra models verify
```

`models fetch` downloads three files into `~/.autohijdra/models`
(`--destination DIR` for another place) in the layout nnU-Net expects.
The checkpoint alone is insufficient: both `plans.json` and `dataset.json`
must be present beside `fold_0`, with their expected SHA-256 values.

```text
~/.autohijdra/models/
  Dataset001_SAH/
    nnUNetTrainer__nnUNetPlans__3d_fullres/
      plans.json
      dataset.json
      fold_0/
        3d_checkpoint_best.pth
```

- The checkpoint comes from Zenodo record 12579491, DOI
  `10.5281/zenodo.12579491` ([record page](https://zenodo.org/records/12579491)),
  licensed CC BY-NC 4.0. `plans.json` and `dataset.json` come from the model
  authors' repository at a pinned commit.
- A file is kept only if its size, its SHA-256 and, for the checkpoint, the
  MD5 published by Zenodo all match the registry
  (`src/autohijdra/resources/models.json`). A file that does not match is
  deleted and the command fails. Files that are already present and correct
  are not downloaded again.
- Without `--accept-noncommercial-license` nothing is downloaded.

`models verify [DIR]` checks a results directory, however it was filled, and
prints one line per registered file: `ok`, `missing`, `mismatch` (with the
expected and the found SHA-256) or `unpinned`. It exits with status 0 only
when every pinned file of the checked models is present and correct. Add
`--model-id charite-asah-multiclass-3d` to check only the supported model.

Reference values for the 3D checkpoint, if you download by hand:

```text
size    348785233 bytes
MD5     db9ca88a66c63214ab3f9d6958d42459
SHA-256 8ae5593ec4cca45a5797fa8c8bb6d2af09e8ee7b1b38c3dbe08a79cdbbf54c9b
plans.json    SHA-256 b388277d45709182a9d82cf3d4ac3ed34f1ade85db2383be62e534f976e118f2
dataset.json  SHA-256 241d57d732768d655ab33101ac266edf5c3f5751e94d6f6c2d153cc18cd8dccf
```

The size and MD5 are published by Zenodo. The SHA-256 of the checkpoint is not
published upstream; it is the value recorded for the checkpoint this project
used, in `research/reproducibility/paused_ct_only_failure.json`. If your MD5
matches and your SHA-256 does not, stop and report it.

### 3. Run CT-only processing

```bash
autohijdra run scan.nii.gz --case-id study-002 --output cases
```

`scan.nii.gz` may also be a directory holding one conventional single-frame
CT DICOM series. With the atlas and the model in their default locations no
further asset-path option is needed, provided `nnUNetv2_predict` is available
on `PATH`. Build and verify the atlas as above before running this command;
fetching the model does not install an atlas. The options are:

| Option | Meaning | Default |
| --- | --- | --- |
| `--nnunet-results DIR` | nnU-Net results directory | `AUTOHIJDRA_MODELS_DIR`, then `~/.autohijdra/models` |
| `--nnunet-executable PATH` | the nnU-Net prediction program | `nnUNetv2_predict` on `PATH` |
| `--device auto\|cpu\|cuda\|mps` | device passed to nnU-Net | `auto`: `cuda` only when PyTorch reports a CUDA device, otherwise `cpu` |
| `--nnunet-arg=ARG` | one extra argument for nnU-Net; repeatable | none |
| `--model-id ID` | registered model | `charite-asah-multiclass-3d` |
| `--configuration`, `--fold` | nnU-Net configuration and fold | the registered ones |
| `--model-file PATH`, `--model-sha256 HEX` | a checkpoint in the results tree and its expected SHA-256 | the registered checkpoint and its pinned SHA-256 |
| `--companion-sha256 NAME=HEX` | expected SHA-256 of `plans.json` or `dataset.json`; needed only for a checkpoint that is not in the registry | the pinned values |

The command prints the device it chose. On a machine without a GPU, inference
is slow; the 0.1.1 evaluation used these settings on a four-core CPU machine,
where each BHSD scan took a median of about three minutes:

```bash
autohijdra run scan.nii.gz --device cpu \
  --nnunet-arg=--disable_tta --nnunet-arg=-npp --nnunet-arg=1 --nnunet-arg=-nps --nnunet-arg=1
```

AutoHijdra checks the CT's intensities, verifies the checkpoint and both
metadata files against their SHA-256 values, and only then starts nnU-Net. A
gantry-tilted scan is segmented on an orthogonal working copy and the labels
are mapped back to the scan's own grid.

The result is a saved case with unreviewed proposals. Review it as described
in the [quickstart](QUICKSTART.md).

### 4. Or use a desktop model profile

In the desktop, **Model setup** opens a JSON profile, verifies the checkpoint
and metadata hashes, and remembers the model for that session. After that,
**Open CT** offers **Run configured local model**. A usable atlas must also
be built and selected through **Atlas setup**, found in its default location,
or named by `atlas_directory` in the profile. Selecting a model does not
create the atlas.

```json
{
  "checkpoint": "~/.autohijdra/models/Dataset001_SAH/nnUNetTrainer__nnUNetPlans__3d_fullres/fold_0/3d_checkpoint_best.pth",
  "checkpoint_sha256": "8ae5593ec4cca45a5797fa8c8bb6d2af09e8ee7b1b38c3dbe08a79cdbbf54c9b",
  "nnunet_results": "~/.autohijdra/models",
  "executable": "nnUNetv2_predict",
  "dataset": "001",
  "configuration": "3d_fullres",
  "fold": "0",
  "checkpoint_name": "3d_checkpoint_best.pth",
  "extra_args": ["-device", "cpu", "--disable_tta", "-npp", "1", "-nps", "1"],
  "timeout_seconds": 1800
}
```

The first eight keys are required. `atlas_directory`, `extra_args`,
`environment`, `trainer`, `plans` and `timeout_seconds` (default 7200) are
optional. `companion_sha256` can be omitted only for the registered checkpoint,
whose companion hashes are pinned by AutoHijdra. For an unregistered checkpoint,
provide both `plans.json` and `dataset.json` hashes in `companion_sha256`;
the two files must exist in the results tree in either case.
`checkpoint`, `nnunet_results`,
`atlas_directory` and `executable` may start with `~`. Without
`atlas_directory` the profile uses the atlas the desktop already has. The
profile does not choose a device by itself: without `-device` in
`extra_args`, nnU-Net uses its own default, which is CUDA.

## What can go wrong

See [TROUBLESHOOTING.md](TROUBLESHOOTING.md) for the exact messages. The
common ones are a missing atlas, `nnUNetv2_predict` not being found, and a
checksum mismatch.
