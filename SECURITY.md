# Security policy

AutoHijdra is research software that runs locally. It is not a medical device
and is not intended for use on systems that deliver patient care.

## Supported versions

Only the latest release receives fixes. At the time of writing that is 0.1.1.

## Reporting a vulnerability

Do not describe a vulnerability in a public issue.

GitHub's private vulnerability reporting was not enabled for the
`abachu2005/AutoHijdra` repository when this page was written (checked
2026-12-03). If the "Report a vulnerability" button is present on the
repository's Security tab, use it. Otherwise open an issue titled "Security
contact request" that contains no technical details, and a maintainer will
arrange a private channel.

Include, once you have a private channel:

- the AutoHijdra version and how it was installed (source or installer);
- the operating system and Python version;
- what an attacker needs (for example a crafted NIfTI, DICOM, case file or
  model profile) and what they gain;
- a reproduction that uses synthetic data only.

Never send patient images, identifiers or exports from real cases.

This is a volunteer research project. There is no guaranteed response time
and no bounty.

## What is in scope

- Code execution, file overwrite or path traversal caused by opening a
  crafted image, mask, DICOM folder, case file, model profile or archive.
- Ways in which an export or a published evidence file discloses data that
  the documentation says is removed.
- Weaknesses in checksum verification of model files or downloaded archives.

## Things to know when you run AutoHijdra

- The command line and the desktop application make no network requests.
  Only the research tools that download public datasets do, and only when
  you run them.
- CT-only inference starts an external program, `nnUNetv2_predict`, that you
  choose. A model checkpoint is a PyTorch file and loading one can execute
  code. Only use checkpoints you obtained from the documented source and
  whose SHA-256 you have checked; see
  [docs/MODEL_AND_ATLAS_SETUP.md](docs/MODEL_AND_ATLAS_SETUP.md).
- A desktop model profile is a JSON file that names an executable and its
  arguments. Treat a profile from someone else like a script from someone
  else.
- Case files and exports are plain, unencrypted JSON, CSV and HTML. They are
  stored wherever you put them (desktop cases under `.autohijdra/cases` in
  your home directory). Export replaces absolute file paths and
  home-directory names with `[redacted-path]`, but case identifiers, notes and
  file names are exported as entered, and the case files themselves are not
  redacted. Protect and share them accordingly; see
  [docs/USER_GUIDE.md](docs/USER_GUIDE.md).
- The desktop installers are unsigned. Verify them against `SHA256SUMS.txt`
  from the release page before running them.
