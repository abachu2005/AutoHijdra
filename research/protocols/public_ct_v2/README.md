# Declarations for the v2 corrected rerun

These files are inputs to the run described in
`../public_ct_v2_corrected_rerun.md`. They were written before any v2 result
existed and are frozen with the source archive that the run uses.

- `case_header_policies.json`: per cohort, the scans read under a declared
  NIfTI header policy, with the reason. Passed to the configuration
  generators as `--case-header-policies`.
- `flag_cases.json`: per cohort, descriptive flags. Passed as `--flag-cases`.
  Flags never change which cases are run.
- `accepted_regressions.json`: cases whose change from v0.1.1 is a stated
  refusal. Passed to `research.tools.compare_public_evaluations` as
  `--accepted-regressions`. Entries added after the run carry the measurement
  that justifies them and are recorded under "Deviations" in the protocol.
