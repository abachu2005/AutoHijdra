# Contributing to AutoHijdra

AutoHijdra is research software. Bug reports, questions, documentation fixes
and code changes are welcome.

## Before anything else

- **No patient data, ever.** Do not attach or commit CT images, DICOM files,
  masks derived from patients, screenshots of patient scans, identifiers or
  export files from real cases. Reproduce problems with the synthetic case
  from [docs/QUICKSTART.md](docs/QUICKSTART.md) or describe the geometry
  (shape, spacing, affine, header codes) in text.
- **No third-party assets in the repository.** Model weights, the anatomy
  atlas, the CT template and dataset files have licences that do not allow
  redistribution here. See
  [docs/THIRD_PARTY_ASSETS.md](docs/THIRD_PARTY_ASSETS.md).
- **No unsupported claims.** Documentation and messages must not state or
  imply clinical accuracy, agreement with expert readers, time savings or
  outcome prediction. Report what was measured, with its denominator and its
  failures.

## Reporting a problem

Use the issue tracker of the `abachu2005/AutoHijdra` repository on GitHub and
pick the bug-report form. Include the output of `autohijdra doctor`, the exact
command, and the complete error message. For security problems see
[SECURITY.md](SECURITY.md).

## Development setup

Python 3.11 or newer.

```bash
git clone https://github.com/abachu2005/AutoHijdra.git
cd AutoHijdra
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[desktop,test]'
```

On Linux the desktop tests also need the Qt runtime libraries that the
project's CI installs:

```bash
sudo apt-get install -y libegl1 libgl1 libopengl0 libxkbcommon0 libdbus-1-3
```

Add the `research` extra (`'.[desktop,test,research]'`) if you work on the
spreadsheet or document tools under `research/tools`.

## Checks to run

From the repository root:

```bash
QT_QPA_PLATFORM=offscreen python -m pytest -q
python -m compileall -q src tests research/tools research/tests
python packaging/sync_version.py --check --expect 0.1.1
```

The test suite covers `tests/` and `research/tests/` and takes a few minutes.
`QT_QPA_PLATFORM=offscreen` lets the desktop tests run without a display.
These three commands were run on macOS with Python 3.11 when this page was
written on 2026-12-03; the setup commands above were not.

CI runs on Linux, macOS and Windows with Python 3.11 and 3.12. Instead of
plain `pytest` it runs
`python research/tools/verify_assisted_workflow.py --profile public --clean-package --output <new directory>`,
which builds a wheel, installs it into a fresh environment and runs the suite
against the installed package. You can run it locally; it needs network
access for the dependencies and several hundred megabytes of disk.

A second workflow, `.github/workflows/quickstart.yml`, builds the wheel,
installs it into a fresh environment and runs the walkthrough of
[docs/QUICKSTART.md](docs/QUICKSTART.md) (demo, import, grade, finalize,
export). `tests/test_distribution.py` runs the same `autohijdra` commands
from that file, so a change that breaks the walkthrough fails locally too.
If you change the walkthrough, change the workflow and the page together.

## Making a change

- Keep a change to one topic, and add or update tests for behaviour you
  change. Tests must use synthetic data only.
- Code is typed Python. There is no enforced formatter or linter; match the
  surrounding style. A strict `mypy` configuration exists in `pyproject.toml`
  but is not part of CI.
- If you change a command, an option, an error message or a file format,
  update the documentation in the same pull request. Commands shown in the
  documentation are expected to have been run; mark any that were not.
- If you change what a proposal, estimate or measurement means, update
  [docs/SCORING_PROTOCOL.md](docs/SCORING_PROTOCOL.md) or
  [docs/ANATOMY_PROTOCOL.md](docs/ANATOMY_PROTOCOL.md) and say so in
  [CHANGELOG.md](CHANGELOG.md).
- Add an entry under "Unreleased" in [CHANGELOG.md](CHANGELOG.md).

Two things maintainers handle at release time, so that you do not have to:

- `research/golden/source_manifest.json` records a hash of every source and
  documentation file. It is regenerated for a release; do not edit it by
  hand.
- The public source archive is built from an allowlist in
  `research/tools/build_technical_evidence.py`. A new top-level file or a new
  directory is not published until it is added there; mention it in the pull
  request.

## Licence of contributions

AutoHijdra is licensed under the Apache License 2.0. By submitting a
contribution you agree that it is provided under the same licence, as
described in section 5 of that licence. Do not submit code or data that you
are not entitled to license this way.

## Conduct

Participation is covered by the [code of conduct](CODE_OF_CONDUCT.md).
