# Hybrid estimated scoring replay — October 5, 2026

The frozen `hybrid-estimated-hijdra-research-v1` estimator was applied to the
same predicted masks and registered anatomy used by the strict baseline.
No reference masks, expert Hijdra grades, or outcome labels were used by the
estimator. The prior baseline was retained unchanged.

Of 100 attempted scans, 96 had usable upstream anatomy and all 96 received
complete estimated cisternal (0–30), ventricular (0–12), and combined (0–42)
sums. The strict baseline supplied only three complete combined sums.

The hybrid output preserves 712 strict grades and supplies 632 morphology
fallback grades. The four upstream registration failures remain failures
(cases 029, 046, 058, and 074); no scores were imputed for them.

The threshold perturbation diagnostic flags 167 regional morphology candidates
as sensitive to the ±15% engineering threshold perturbation. This diagnostic
also exists for strict-preserved rows; it is not a confidence interval for the
active proposal. Per-region details distinguish preserved and fallback grades.

There are zero clinician-confirmed cases and no Hijdra accuracy or clinical
outcome validation results. Complete numerical coverage must not be described
as accurate automated scoring.

## Reproducibility

- Estimator configuration hash:
  `10abce9ae17a4976f32ffaa4c8429f77960e28868ac080bea58017b1669b3f6e`
- Frozen source archive hash:
  `687e1e8dbbd434890e116733c3687346d6032ee4b1ac3c389d940fa830bce7d8`
- Result records hash:
  `a51d4b36d531e8925f20e2ebd26dd62e851f069424972afc0a5a83f44bab84b0`
- Retrieved archive hash:
  `3d28f923d747b9277c65dc5c8e932fe2dbbcb122fab8e534ae6a3fa993c9a8b0`

The checksum-verified local bundle is under
`.research-cache/estimated-hijdra-20261005/`. `case_scores.csv` contains one
row per attempted scan and `regional_scores.csv` includes unavailable rows.
Blank scores are unavailable, not zero. JSON records preserve strict proposals
and estimator features/configuration. CT and mask payloads are not in the bundle.

For calibration and validation requirements, see
`estimated_hijdra_validation.md`.
