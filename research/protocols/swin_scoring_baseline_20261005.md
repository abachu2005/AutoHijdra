# Frozen Swin output scoring replay — October 5, 2026

This run applies the current strict `source-linked-hijdra-v2` scorer to the
100 frozen Swin segmentation masks. It does not rerun inference or measure
end-to-end CT-only throughput.

Results:

- 100 cases attempted; 96 completed downstream processing.
- Four cases failed anatomical registration: 029, 046, 058, and 074.
- 712 of 1,344 regions in completed cases received numeric grades.
- 632 regions abstained (47.0% of processed regions).
- Three cases had complete cisternal and combined sums.
- 52 cases had complete ventricular subtotals.
- No cases had clinician-confirmed scores or expert Hijdra reference grades.

Failure denominators are not removed: complete combined-score coverage is
3/100 attempted cases, not 3/3 selected cases. The 56 regions in the four
registration failures are not evaluated; they are separate from the 632
scorer abstentions.

The paired reference-mask replay reused each prediction's saved anatomy. It
produced two complete sums. This is a technical comparison with expert blood
masks, not validation against expert Hijdra scores.

Local artifacts:

- `.research-cache/swin-scoring-20261005/case_scores.csv`
- `.research-cache/swin-scoring-20261005/regional_scores.csv`
- `.research-cache/swin-scoring-20261005/score_summary.json`
- `.research-cache/swin-scoring-20261005/records.json`
- `.research-cache/swin-scoring-20261005/run_spec.json`

The retrieved archive contains JSON/CSV records, not CT or mask payloads.
Remote image artifacts were integrity-checked before export.

Run specification SHA-256:
`d40f517af1fb848b2a83d9a0568ab9bb1858e831362f4d40767275a907dbb21d`

Records SHA-256:
`8fdc31c3ea0f13341650c6e2e234c9f3ffd04dde788de2e4e951697e64d9d373`

Retrieved archive SHA-256:
`ee041e672369851ff3292b7aaf1f48bad03ad11806fa8cd179b1c6bf2a625306`

Subsequent estimated-grade experiments must retain this baseline unchanged.
