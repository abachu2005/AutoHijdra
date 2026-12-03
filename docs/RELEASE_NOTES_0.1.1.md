# AutoHijdra 0.1.1 source release candidate

Status: **unpublished**. The package and citation version are 0.1.1; this does
not establish a PyPI upload, installer publication, DOI, or release date.
Cross-platform CI and the final source freeze must complete before a release
is represented as verified.

## Release verification
- Fresh-environment verification builds a wheel, installs its test, desktop,
  and research extras without an editable install, checks its version and
  bundled model registry, then runs the application and research suites.
  A session-start guard rejects accidental imports from the source checkout.
  Pip caching is disabled for this isolated build/install to avoid duplicating
  large desktop dependencies in the local cache.
- CI exercises Python 3.11 and 3.12 on Linux, macOS, and Windows with
  `QT_QPA_PLATFORM=offscreen`. JUnit, logs, actual test counts, skip reasons,
  package provenance, and source hashes are retained per environment.
- Acceptance requires zero test failures/errors, a successful pytest exit,
  minimum passing coverage of required core, review, correction, estimate,
  desktop, assisted-workflow, research-package, and verification-contract
  suites, and no skipped desktop acceptance tests. Exact counts are not a
  cross-platform invariant; optional dependencies can add coverage.
- Missing LibreOffice, including a macOS launcher whose target application is
  absent, produces an explicit skip only for external spreadsheet
  recalculation. A present application that fails conversion remains a test
  failure. Optional Torch skips remain visible in the record.
- The bounded SHA-256 source manifest includes current code, tests, package
  metadata, CI, documentation, model/atlas manifests, study schema, and workbook
  templates, including untracked inputs. It excludes unrelated epilepsy
  prognosis work, historical abstract archives, caches, generated packaging
  build/dist outputs, and imaging/model payloads. Workbook templates remain
  immutable hashed inputs; generation must finish before verification starts.
  Changes during execution invalidate the run.

Run after all concurrent release edits and packaging synchronization finish:

```console
python packaging/sync_version.py --check --expect 0.1.1
python research/tools/verify_assisted_workflow.py --clean-package --output .research-cache/release-0.1.1-NEW
```

Use Python 3.11 or newer. The output directory must not already exist.
The authoritative counts and hashes come from that fresh run's
`verification.json`, `source_manifest.json`, and `pytest.xml`, not from older
benchmark counts. Building and installing requires access to dependency
packages. The environment and wheel are retained under the output directory.

## Scope and limitations
Verified source software and a complete pixel-free technical-evidence archive
can be released independently of native installers. Download metadata records
SHA-256 and byte size for each available asset. Source/evidence publication never
enables absent installer links; the default installer publication mode still
requires all three native artifacts. An unfinished evaluation remains explicitly
partial and cannot establish complete evidence availability.

This is software regression evidence for the assisted research workflow.
It does not establish clinical accuracy, physician usability, reader
agreement, time savings, external native-CT model qualification, or installer
availability. The final freeze is intentionally deferred until all release
workstreams finish; no new successful release benchmark is claimed here.
