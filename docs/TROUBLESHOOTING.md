# Troubleshooting

Messages are quoted as release 0.2.0 prints them. Release 0.1.1 words
several of them differently and reports many failures as a Python traceback.

A failed command prints one line that starts with `Error:` and exits with a
non-zero status. To see the full Python traceback, put `--debug` directly
after `autohijdra`, or set `AUTOHIJDRA_DEBUG=1`:

```bash
autohijdra --debug imported-mask ct.nii.gz mask.nii.gz
```

Start with `autohijdra doctor`. It reports the versions and what each
optional piece still needs.

If your problem is not listed, open an issue with the command, the full
output, your operating system and the output of `autohijdra doctor`. Never
attach patient images or identifiers.

## Installation and start-up

**`No module named 'research'`**
The research tools (dataset staging, evaluation and release tools) are not
installed with the package. Run them from the root of a source checkout. The
synthetic demo and the atlas builder do not need a checkout:
`autohijdra demo synthetic` and `autohijdra atlas build`.

**The desktop does not start, or `autohijdra doctor` says
`Desktop: not installed (optional; pip install 'autohijdra[desktop]')`**
Install the desktop extra: `python -m pip install -e '.[desktop]'`.

**Qt cannot load a platform plugin on Linux**
Qt needs system libraries that minimal Linux images lack. The project's test
workflow installs `libegl1 libgl1 libopengl0 libxkbcommon0 libdbus-1-3` on
Ubuntu. On a machine without a display, set `QT_QPA_PLATFORM=offscreen`; the
test suite needs this too.

**A command given to the installed Windows application prints nothing**
The installed application is a windowed program. Redirect its output to a
file, or install from source for command-line work.

## Atlas

**`No anatomy atlas is configured. Build one with `autohijdra atlas build
--accept-noncommercial-license` ...`**
Measuring a blood mask needs the atlas. Build it once; it is then found in
`~/.autohijdra/atlas`. To use an atlas elsewhere, pass `--atlas-directory` or
set `AUTOHIJDRA_ATLAS_DIR`. See
[MODEL_AND_ATLAS_SETUP.md](MODEL_AND_ATLAS_SETUP.md).

**`Atlas directory ... is incomplete (missing ...)`** or
**`Atlas directory does not exist: ...`**
The directory must contain both `template_2mm.nii.gz` and
`hijdra_regions_2mm.nii.gz`. `autohijdra atlas verify DIR` says what is wrong
with a directory.

**Desktop dialog "Anatomy atlas needed"**
The same situation in the desktop. The dialog offers to select an atlas
folder; **Atlas setup** in the toolbar or the **Setup** menu does the same at
any time.

**`The CT template is licensed CC BY-NC-SA 4.0 ... repeat the command with
--accept-noncommercial-license`**
`autohijdra atlas build` downloads nothing until you acknowledge the
template's licence with that flag.

**`... already exists and is not empty`** from `atlas build`
The builder does not overwrite. Check the existing directory with
`autohijdra atlas verify DIR`, or choose another `--destination`.

**`source checksum mismatch for <file>`** from `atlas build`
A template file is not the pinned version. With `--source`, download the file
again from the pinned commit named in
[MODEL_AND_ATLAS_SETUP.md](MODEL_AND_ATLAS_SETUP.md).

**`could not download ...`**
The machine cannot reach the upstream host. Download the five template files
on another machine and use `atlas build --source DIR`.

## Images and masks

**`Intensities are not in Hounsfield units: ...`**
More than 5% of the voxels exceed 3071 HU, or the median of the central third
of the volume exceeds 300 HU; the message says which and gives the measured
value. The file was typically exported without its rescale slope and
intercept, or with unsigned values. Re-export the scan with slope and
intercept applied. AutoHijdra reads intensities as HU for segmentation,
registration and blood measurement, so it does not process such a file.

**`conflicting NIfTI qform and sform: corner voxel centres differ by ... mm
(tolerance ... mm) and the difference is not explained by shear. ...`**
The file's two orientation transforms describe different grids, and the
difference is not the shear of a gantry tilt, which is the one conflict the
default policy resolves by itself. Find out which transform is right, for
example from the slice spacing and position in the original DICOM, then
repeat the command with `--header-policy sform` or `--header-policy qform`
(or set `AUTOHIJDRA_NIFTI_HEADER_POLICY`). If you cannot tell, fix the header
in the tool that produced the file.

**`... the two transforms share an orientation but state different voxel
spacings (sform [...] mm, qform [...] mm)`**
A special case of the message above: the transforms agree on direction and
disagree on voxel size. The spacing that matches the acquisition is the right
one.

**`conflicting NIfTI qform and sform; resolve geometry before review`**
The header policy is `strict`, which refuses every conflict. This was the
only behaviour of release 0.1.1; three of the 109 BHSD scans in its published
evaluation failed this way. In the evaluation of release 0.2.0 the same three
scans were read under a `qform` policy that was declared for each of them
before the run; see [LIMITATIONS.md](LIMITATIONS.md), section 3.2.

**`unknown NIfTI header policy ...`**
The policy must be `auto`, `strict`, `sform` or `qform`.

**`Imported mask shape does not exactly match source volume`** or
**`Imported mask affine does not match source volume (corner displacement
... mm exceeds tolerance ... mm)`**
The mask must be on the CT's voxel grid. The tolerance is 1% of the smallest
voxel spacing. AutoHijdra never resamples a mask. Resample it in your own
tooling, with nearest-neighbour interpolation, and check the result. A mask
that stores a gantry-tilted CT's grid without the shear is accepted and is
not affected by this message.

**`Imported mask labels must be integers`** or
**`Imported mask contains non-finite values`**
The mask must be a label image, not a probability map.

**A multi-label mask is counted entirely as blood**
Every nonzero label is blood unless you name the blood labels:
`--blood-labels 1,2`. In the desktop, **Import segmentation** asks for them.

**Ventricular regions ignore the ventricle labels of my mask**
No label of an imported mask is read as a ventricle unless it is named:
add `--ventricle-labels`, for example `--ventricle-labels 2,3` for a mask in
the supported segmentation model's convention. Releases before 0.2.0 read
labels 2 and 3 as ventricle evidence without being told, which misread masks
that use those numbers for other classes.

## Regions and registration

**A region has no proposal and says `outside the scan field of view`** or
**`not found near the scan after registration`**
That region is not covered by the scan, or registration did not place it on
the scan. Only that region is affected. Grade it from the image if you can,
or mark it ungradable. Subtotals that need it stay empty.

**A ventricle says `registered ventricle territory is entirely occupied by
other segmented structures`**
The segmentation contains no part of that ventricle, and the place where
registration put it is covered by other labels, so no ventricle outline is
left. Only that ventricle is affected. Look at the **Region overlay** in the desktop:
if the regions sit in the wrong place, treat the other proposals with the same
doubt.

**`registration produced no usable anatomy: 0 of 14 regions lie inside the
scan grid ...`**
No region was placed on the scan, so the case fails. The message lists the
share of each region inside the field of view.

**A cistern says `registered territory is entirely occupied by the segmented
ventricles`**
Every voxel where registration placed that cistern was labelled ventricle or
intraventricular blood by the segmentation, so no territory is left for it.
Only that cistern is affected. The interhemispheric fissure is the cistern
most exposed to this when the ventricles are large. In the public evaluation
of release 0.2.0 no cistern lost its whole territory in any of the 101
localized BHSD scans, but more than half of the fissure's territory was
reassigned in 68 of them; such a fissure stays available and is measured on
what remains ([LIMITATIONS.md](LIMITATIONS.md), section 4.6). Grade the
region from the image.

**`registration rejected as anatomically implausible: ...`**
The atlas could not be placed on this scan within the stated limits (scale
factors between 0.667 and 1.5, rotation up to 60 degrees, overlap of at
least 0.8 with the intracranial tissue of the scan). The message gives the
measured values, the volume and extent of the intracranial tissue it found,
and how much of the template brain lies inside the scan. Common causes are a
header with a wrong slice spacing (the head appears flattened or stretched),
a scan that covers only part of the head, and a file that is not a head CT.
The case has no regions.

**`no intracranial soft tissue found for registration: ...`**
No connected soft-tissue region (0 to 100 HU, thicker than 8 mm) was found.
Check that the file is a head CT in Hounsfield units.

**`rigid registration failed from every start: ...`** or
**`... registration could not be optimised at N mm: ...`**
The optimiser could not evaluate the scan against the template. Treat it as
a rejected registration and please report it with the full message.

In all of these cases you can still grade the scan by hand with **Open CT**
and **Manual CT-only review** in the desktop, which needs neither mask nor
atlas.

**Release 0.1.1 only: `registration lost required anatomy: [...]`**
In 0.1.1 a single empty region failed the whole case. The current source
withdraws only that region.

## Model

**`CT-only processing needs the third-party model files. ...`**
`autohijdra run` was called without `--mask` and no model directory was
found. Fetch the model (`autohijdra models fetch
--accept-noncommercial-license`), pass `--nnunet-results DIR`, or pass
`--mask` to use an existing blood mask. For manual grading use the desktop.

**`Model checkpoint not found: ...`** or
**`Model directory not found: ...`**
The results directory does not contain the registered files in the layout
shown in [MODEL_AND_ATLAS_SETUP.md](MODEL_AND_ATLAS_SETUP.md).
`autohijdra models verify DIR` lists every registered file as `ok`,
`missing`, `mismatch` or `unpinned`.

**`The model files are licensed CC-BY-NC-4.0 ... repeat the command with
--accept-noncommercial-license`**
`autohijdra models fetch` downloads nothing until you acknowledge the model's
licence with that flag.

**`Model ... has no pinned SHA-256 ... It is not supported by `models
fetch`.`**
Only the 3D checkpoint is supported. The 2D checkpoint has no verified
SHA-256.

**`SHA-256 mismatch for ...`**, **`upstream MD5 mismatch for ...`** or
**`download of ... is N bytes; the registry says M`** from `models fetch`
The downloaded file is not the registered one and was discarded. Try again;
if it repeats, report it and do not use the file.

**`not enough free disk space in ...`**
The checkpoint needs about 350 MB.

**`Local nnU-Net executable not found: nnUNetv2_predict`**
nnU-Net is not installed in this environment or not on `PATH`. Install it
(`python -m pip install -e '.[nnunet]'`) or pass the program's full path with
`--nnunet-executable`.

**`Could not resolve exactly one configured nnU-Net checkpoint`**
`--nnunet-results` points at the wrong level, or `--configuration` or
`--fold` do not match the folder names.

**`Model checksum mismatch: <path>`** or
**`Model metadata checksum mismatch: <path>`**
The checkpoint, `plans.json` or `dataset.json` is not the pinned file. Run
`autohijdra models verify` and fetch the files again.

**`No SHA-256 is pinned in the model registry for ...; pass --model-sha256
(and --companion-sha256 for plans.json and dataset.json).`** or
**`Expected checksum required for selected model metadata: plans.json`**
You selected a checkpoint that is not in the registry. AutoHijdra runs only
files whose expected SHA-256 it has been given: pass `--model-sha256` and
`--companion-sha256 plans.json=... --companion-sha256 dataset.json=...`.

**`nnU-Net exited with status 1: <cause>`**
nnU-Net itself failed. The text after the colon is the last line nnU-Net
wrote, for example a PyTorch error. Common causes:

- The selected device is not available. `--device auto` picks `cuda` only
  when PyTorch reports it; pass `--device cpu` explicitly if in doubt. A
  desktop model profile must carry `"-device", "cpu"` in `extra_args`.
- Not enough memory. Add `--nnunet-arg=-npp --nnunet-arg=1 --nnunet-arg=-nps
  --nnunet-arg=1` to limit nnU-Net's worker processes.

In release 0.1.1 a gantry-tilted scan ended this way with
`ITK only supports orthonormal direction cosines`. The current source
segments such a scan on an orthogonal working copy.

## Review and export

**`cannot finalize; pending or stale regions: ...`**
Every region needs a disposition (accepted, overridden, unknown or
ungradable). Give the listed regions one with `autohijdra grade` or in the
desktop. In the desktop, pending mask edits must also be applied first; the
reason is shown in the status bar.

**`<region> has no proposal to accept; enter a grade with --set
<region>=GRADE`**
`--accept` only works for a region with a proposal.

**`unknown region ...`**, **`grade must be 0, 1, 2 or 3, got ...`** or
**`... is given two different dispositions`**
The `grade` command changed nothing. Region names are the ones `autohijdra
inspect` prints.

**`the case has no finalized revision; run `autohijdra finalize` first`** or
**`unknown revision ...; the case has revisions ...`** from `export
--revision`
Export without `--revision` to get a draft of unfinished work, or name an
existing revision.

**`Requires --research-unvalidated: estimates are not validated clinical
scores.`**
`autohijdra estimate` only runs with that flag, to make the status of its
output explicit.

**`research estimates require image, blood mask and localization
artifacts`**
The case was created by manual review, from `--proposals`, or by `run
--mask` of release 0.1.1, none of which stores a localization. Create it
again with `autohijdra imported-mask` or `autohijdra run --mask`.

**A subtotal or the total is missing from the export**
A region marked unknown or ungradable makes its subtotal and the combined
total unavailable. Missing grades are never counted as zero.

**An export shows `[redacted-path]`**
Exports replace every local file path with this marker. The case file keeps
the paths.

## Demo and data tools

**`demo destination already exists: ...`** from `demo synthetic`
Choose a new directory or remove the old one.

**`Both archives are for noncommercial research only ... repeat the command
with --accept-dataset-terms.`** from `stage_public_archives`, or **`explicit
noncommercial acknowledgement required; not a license grant`** from
`public_dataset_ingest`
Both tools download a public dataset only after you acknowledge its terms.
Read them in [THIRD_PARTY_ASSETS.md](THIRD_PARTY_ASSETS.md) first.

**`case paths must not contain symlinks`** from `public_dataset_ingest audit`
A file or folder inside the dataset directory is a symbolic link. The dataset
directory itself may be reached through one (as on macOS temporary
directories); links inside it are refused.

**`Frozen dependency checksum mismatch: ...`** from `run_public_ct_evaluation`
A source file, the atlas or the model changed after the configuration was
written. A frozen configuration belongs to one state of the source; write a
new configuration into a new run directory.

**The Río Hortega archive cannot be extracted**
It is a RAR archive, which `public_dataset_ingest extract` refuses. The
single-case demo `python -m research.tools.technical_demo public-rio` can
read it if the optional `rarfile` package and an unrar, unar or bsdtar
program are installed.
