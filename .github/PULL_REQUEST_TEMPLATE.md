## What this changes

<!-- One or two sentences. Link the issue if there is one. -->

## How it was checked

<!-- Commands you ran and their result. Say which platforms. Say what you did not run. -->

- [ ] `QT_QPA_PLATFORM=offscreen python -m pytest -q` passes
- [ ] New or changed behaviour has a test that uses synthetic data only

## Checklist

- [ ] No patient images, identifiers or exports from real cases are included
- [ ] No model weights, atlas, CT template or dataset files are included
- [ ] Documentation is updated for any changed command, option, message or file format, and commands shown in it were run (or are marked as not run)
- [ ] Nothing states or implies clinical accuracy, agreement with expert readers, time savings or outcome prediction
- [ ] `CHANGELOG.md` has an entry under "Unreleased"
- [ ] New top-level files or directories are mentioned here, because the public source archive is built from an allowlist
