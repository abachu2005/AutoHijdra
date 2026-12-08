# Quickstart

AutoHijdra is research software. It is not a medical device, its regional
proposals are unvalidated, and nothing it produces should inform patient care.

This page takes you from a source checkout to a reviewed, exported case using
only synthetic data, and then shows the same steps for your own CT and blood
mask. It describes the 0.2.1 source and the compatible 0.2.0 workflow. Release 0.1.1 lacks several of the commands
used here; its own quickstart is in the 0.1.1 source archive.

Commands are for bash or zsh on macOS or Linux. On Windows the `autohijdra`
commands are the same in PowerShell; replace the line-continuation `\` with a
backtick or put the command on one line. Each section says what was actually
run when the page was checked on 2026-12-04 (macOS, Python 3.11, source
installation). The complete synthetic workflow subsequently passed from clean
installed wheels on Windows, Linux and macOS in
[the patch quickstart run](https://github.com/abachu2005/AutoHijdra/actions/runs/47738291850).
These are automated software checks, not a human usability study.

## 1. Install

Python 3.11 or newer is required. AutoHijdra is not on the Python package
index; install it from source.

```bash
git clone https://github.com/abachu2005/AutoHijdra.git
cd AutoHijdra
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[desktop,test]'
```

Leave out `desktop` if you only want the command line; processing, review and
export do not need Qt. The source archive for a release is the asset named
`AutoHijdra-source.zip` on the
[verified downloads page](https://abachu2005.github.io/AutoHijdra/),
with its checksum in `SHA256SUMS.txt`. The same page has unsigned desktop
installers for macOS, Windows and Linux. A 0.2.0 installer's application also
runs the command line when it is started with arguments; the 0.1.1 installers
contain the desktop application only.

The original manual check used an existing editable install; the later CI
run built and installed a wheel in clean environments. Installer-specific
checks are recorded separately in the release publication attestation.

Check the installation:

```bash
autohijdra --version
autohijdra doctor
python -m pytest -q
```

`doctor` prints the versions and, for each optional piece, whether it is
ready and what to do if it is not: the desktop packages, the anatomy atlas,
the nnU-Net program and the model files. It never fails because something
optional is missing. The test suite needs the `test` extra and takes a few
minutes. *Run for this page:* all three.

The rest of this page writes into the current directory. Work in a directory
outside the repository:

```bash
mkdir -p "$HOME/autohijdra-work" && cd "$HOME/autohijdra-work"
```

## 2. Run without patient data

No model, atlas, network access or display is needed for this section.
*Run for this page:* every command in this section, as written.

### 2.1 Generate and verify a synthetic case

```bash
autohijdra demo synthetic --output demo
autohijdra demo verify demo/synthetic_demo.json
```

This writes a 14 × 4 × 5 voxel synthetic "CT", a blood mask with 76 voxels and
a label volume with one label per Hijdra region, and checks the scoring
arithmetic against known answers (cisternal 13, ventricular 6, total 19). The
grades in this fixture are supplied by the fixture, not inferred from the
image. The output directory must not already exist.

The folder also contains two things for the next steps:

- `stand-in-atlas`, the synthetic volumes under the file names of an atlas
  directory. Processing a blood mask needs an atlas; the real one is built in
  section 3. The stand-in is not anatomy.
- `example_grades.json`, the fixture's fourteen grades in the format that
  `autohijdra grade --grades-file` reads.

### 2.2 Process it as an imported-mask case

```bash
autohijdra imported-mask demo/SYNTHETIC_ct.nii.gz demo/SYNTHETIC_blood.nii.gz \
  --atlas-directory demo/stand-in-atlas --case-id demo-001 --output cases

autohijdra inspect cases/demo-001.json
```

`imported-mask` prints the path of the saved case, `cases/demo-001.json`.
`inspect` lists the fourteen regions, each with its proposal and its review
status. All are `pending`: nothing is a score until a reviewer acts on it. In
this case the strict rules propose a grade for five regions and abstain on
the other nine. That is expected. The rules only propose grade 0 where no
blood is found and grade 1 for a narrow ventricular case; everything else is
left to the reviewer.

### 2.3 Review, correct, finalize and export

From the command line:

```bash
autohijdra grade cases/demo-001.json --accept-all --reviewer reviewer-01
autohijdra grade cases/demo-001.json --grades-file demo/example_grades.json
autohijdra grade cases/demo-001.json --set left_ambient_cistern=3 \
  --note "left_ambient_cistern=example correction"
autohijdra finalize cases/demo-001.json
autohijdra export cases/demo-001.json --output export
```

- The first command accepts the five proposals. `inspect` would now show five
  accepted regions and nine pending ones, and `finalize` would refuse with
  the list of pending regions.
- The second enters a grade for every region from a file. Regions can also be
  given one at a time: `--set REGION=GRADE` enters or corrects a grade,
  `--accept REGION` accepts a proposal, and `--unknown REGION` or
  `--ungradable REGION` records that no grade can be given.
- The third corrects one region and stores a note with it.
- `finalize` records the reviewed grades as revision 1 and prints the totals:
  cisternal 13, ventricular 6, total 19.
- `export` writes `review.json`, `review.csv`, `review.html` and
  `manifest.json` for the finalized revision.

A region marked unknown or ungradable makes its subtotal and the combined
total unavailable; a missing grade is never counted as zero. Changing a grade
after finalization invalidates the approval; `finalize` then records
revision 2 and leaves revision 1 untouched. `export --revision 1` still
exports the earlier revision.

The same review can be done in the desktop application:

```bash
autohijdra desktop cases/demo-001.json
```

Select a region in the worksheet, then **Accept proposal**, or set a grade and
press **Override**, or press **Unknown** or **Ungradable**. Enter a reviewer
identifier. When every region has a disposition, press **Finalize and save**,
then **Export selected revision / draft** and choose a parent folder. The
[user guide](USER_GUIDE.md) describes the review rules.

Exports leave out local file paths, the account name in them, and all notes.
They keep the case identifier and the reviewer identifier you entered, so use
pseudonymous ones. The [user guide](USER_GUIDE.md) lists what an export
contains.

## 3. Your own CT with an existing blood mask

You need:

- a noncontrast head CT as a NIfTI file (`.nii` or `.nii.gz`) with
  intensities in Hounsfield units;
- a blood mask as a NIfTI file on the CT's voxel grid. Masks are never
  resampled; a mask on a different grid is refused with the measured
  difference;
- the anatomy atlas, built once (below). The atlas is derived from a
  CC BY-NC-SA 4.0 template, so this route is for noncommercial research only.

No model weights are needed for this route.

```bash
autohijdra atlas build --accept-noncommercial-license
autohijdra atlas verify
```

`atlas build` downloads five small files (under 1 MB) of the CT template from
a pinned upstream commit, checks their SHA-256, derives the fourteen-region
label volume and writes the atlas to `~/.autohijdra/atlas`. It takes a few
seconds. The flag is your acknowledgement of the template's licence; without
it nothing is downloaded. `--destination DIR` writes somewhere else. Every
processing command and the desktop find the atlas in `~/.autohijdra/atlas`,
or in the directory named by `--atlas-directory` or by the environment
variable `AUTOHIJDRA_ATLAS_DIR`.

```bash
autohijdra imported-mask ct.nii.gz blood_mask.nii.gz --case-id study-001 --output cases
autohijdra inspect cases/study-001.json
autohijdra desktop cases/study-001.json
```

Things to know:

- Use a pseudonymous `--case-id`. Without it the case is named after the CT
  file (`ct.nii.gz` becomes `ct`).
- Every nonzero voxel of the mask counts as blood unless you name the blood
  labels: `--blood-labels 1,2`.
- No label of an imported mask is read as a ventricle unless you say so. If
  your mask marks the ventricles or blood inside them, name those labels with
  `--ventricle-labels` (for the supported segmentation model's convention:
  `--ventricle-labels 2,3`); they are then used to outline the ventricular
  regions on this patient.
- A region that lies outside the scan, or that could not be located, has no
  proposal and says why. The other regions are unaffected. You can still
  record a grade for it, or mark it ungradable.
- Gantry-tilted and oblique scans are supported. If a NIfTI file's two
  orientation transforms disagree in a way a tilt does not explain, the
  command stops and tells you how far apart they are; see
  [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
- Cases opened through **Open CT** in the desktop are stored under
  `~/.autohijdra/cases`.

Review, finalize and export exactly as in section 2.3. For many cases at once,
`autohijdra batch DIRECTORY` processes every `NAME_ct.nii.gz` that has a
`NAME_seg.nii.gz` beside it.

*Run for this page:* `atlas build` with the real download (the result matched
the reference checksums), `atlas verify`, and `imported-mask`, `inspect`,
`grade`, `finalize` and `export` with the real atlas on the atlas template
itself and on a cropped copy of it standing in for a CT. No patient scan was
available.

## 4. CT only, with the third-party segmentation model

This route is optional. It needs an nnU-Net v2 installation and model weights
that are licensed for noncommercial research only:

```bash
python -m pip install -e '.[nnunet]'
autohijdra models fetch --accept-noncommercial-license
autohijdra models verify
autohijdra run scan.nii.gz --case-id study-002 --output cases
```

[MODEL_AND_ATLAS_SETUP.md](MODEL_AND_ATLAS_SETUP.md) explains each step,
including running on a machine without a GPU. The historical setup audit
used a small local stand-in for the download and a stub in place of nnU-Net.
The separate [real-data workflow](PUBLIC_DATA_REPRODUCTION.md#current-executable-real-data-verification-route)
checks permitted upstream acquisition and real inference; its terminal
reports and the release publication attestation establish observed results.

## 5. Where to go next

- [USER_GUIDE.md](USER_GUIDE.md): commands, review rules, corrections, input
  geometry, export contents.
- [TROUBLESHOOTING.md](TROUBLESHOOTING.md): error messages and what to do.
- [PUBLIC_DATA_REPRODUCTION.md](PUBLIC_DATA_REPRODUCTION.md): the published
  public-data evaluation and how to repeat it.
- [THIRD_PARTY_ASSETS.md](THIRD_PARTY_ASSETS.md): licences of dependencies,
  model, atlas and datasets.
