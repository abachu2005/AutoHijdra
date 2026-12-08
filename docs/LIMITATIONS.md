# Limitations

Status: research software. Historical evaluation baseline: 0.2.0.
Not a medical device. Release publication and verification are established
by the versioned release's external attestations, not this source page.

This page lists in one place what the published AutoHijdra 0.2.0 baseline is known to do badly, what
it refuses, what has not been measured, and what its public-data evidence
cannot show. Each item gives the measurement behind it and the file that
records it. Where another page is shorter, this page is the reference.

The frozen v2 measurements below remain unchanged. Patch-specific
differences are labelled explicitly; see
[release verification](RELEASE_NOTES_0.2.1.md#verification-and-publication)
and [TECHNICAL_HANDOFF_0.2.1.md](TECHNICAL_HANDOFF_0.2.1.md).
A source fix does not remeasure historical evidence.

AutoHijdra has not been validated. Nothing here or elsewhere in the project
establishes diagnostic accuracy, agreement with expert readers, time savings
or outcome prediction.

## Terms and sources

- **Cohort.** One of three fixed sets of public scans: Río Hortega (100
  scans), BHSD scans with annotated subarachnoid haemorrhage (109 scans) and
  Seg-CQ500 (51 scans). The three cohorts measure different things and are
  never pooled into one number.
- **v0.1.1 run.** The public-data evaluation published with release 0.1.1.
- **v2 corrected rerun.** The rerun of the same three cohorts, with the same
  case lists, by the source of release 0.2.0, under the protocol
  `research/protocols/public_ct_v2_corrected_rerun.md` (written 2026-12-04,
  before any result of the rerun existed).
- **Development evidence.** Measurements made on the same three cohorts while
  the registration was being redesigned, before the protocol was written.
  They are not part of the v2 corrected rerun and are labelled as development
  evidence wherever they are cited.
- **Union Dice.** The Dice overlap between the predicted and the reference
  blood mask of one scan, each taken as the union of the classes named for
  that cohort.
- **Localization.** Registering the atlas to a scan and assigning its
  fourteen search regions.
- **Estimated total.** The sum of the grades proposed by the optional
  estimated mode. It is complete when all fourteen regions have a grade and
  partial otherwise.

The files cited below are:

| Short name | File | Contents |
| --- | --- | --- |
| the summary | `research/reproducibility/v2/public_ct_v2_summary.json` | Per-cohort results of the v2 corrected rerun |
| the transitions file | `research/reproducibility/v2/public_ct_v2_transitions.json` | Every case in the v0.1.1 run and in the v2 corrected rerun, side by side |
| the records | `research/reproducibility/v2/public_ct_v2_records.zip` | One pixel-free record per case of the v2 corrected rerun |
| the development summary | `research/reproducibility/v2/registration_development_summary.json` | Development evidence on the registration; not the v2 corrected rerun |

Figures are rounded (Dice to three decimals, volumes to one decimal). The
exact values are in the JSON files.

## 1. What the evidence is and is not

### 1.1 The cohorts were used to find the defects

The v2 corrected rerun is post-correction evidence on cohorts that were used
to find the defects it corrects. Every failure class of the v0.1.1 run was
traced to a cause on these scans, the software was changed, and the same
scans were run again. The registration was also developed and compared on
these scans: the development summary lists 26 BHSD, 4 Seg-CQ500 and 2 Río
Hortega scans that failed in an earlier development run of the new
registration and were then re-examined (`earlier_development_run_failures`).

The rerun therefore shows that the corrections work on the scans that
exposed the defects and that nothing else stopped working. It is not an
untouched test and not clinical validation. The summary records
`independent_validation: false` and `clinical_validation: false`. No held-out
cohort has been run.

### 1.2 No expert regional Hijdra grades exist for these cohorts

The public cohorts carry blood masks, not Hijdra grades. Regional grades are
therefore reported only as available or unavailable, never as correct. A
complete estimated total means that the software produced fourteen numbers;
it is not evidence that any of them is right. No comparison with a reader
has been made, and none is possible with these data.

### 1.3 Training overlap is unknown

Whether any scan of the three cohorts was used to train the segmentation
models is not documented and was not established. This applies to the
Charité nnU-Net model used on BHSD and Seg-CQ500 and to the Swin model whose
stored predictions are replayed on Río Hortega (the records label that
cohort `technical_replication_training_overlap_unknown`). The CT template
behind the atlas was built by its author from CQ500 scans
([RELATED_WORK.md](RELATED_WORK.md), reference 44), and the Seg-CQ500 images
also come from CQ500; the project's records do not say whether the two share
scans.

### 1.4 Three BHSD scans are the model's demonstration scans

Three BHSD scans (`ID_02b882cc_ID_a4892e60ae`, `ID_0c6b97a9_ID_6011bb9ce8`,
`ID_5adb32dc_ID_35dd6d3d56`) have the same shape, grid and slice-by-slice
tissue-area profile as the three demonstration scans distributed with the
segmentation model. They are treated as the same scans and flagged
`model_demonstration_scan`; whether they were also training cases is not
documented. Their union Dice values are 0.535, 0.338 and 0.584. BHSD overlap
is reported for all scored scans and again without these three: mean union
Dice 0.243 over 108 scans and 0.236 over 105 (medians 0.211 and 0.203).
Recorded in the summary under `cohorts.bhsd.segmentation`.

## 2. Segmentation

The blood mask comes from a third-party model that this project did not
train and cannot correct. Its errors pass into every regional measurement
and every proposed grade.

### 2.1 BHSD: low overlap, over-segmentation and class confusion

Denominator 109 scans; 108 were segmented and scored and one was refused
(section 3.1). The target is the union of predicted SAH and IVH against the
union of BHSD labels 4 (SAH) and 3 (IVH).

- **Low overlap.** Mean union Dice 0.243, median 0.211, range 0.000 to 0.701
  over the 108 scored scans. Union Dice is exactly zero in 16 of the 108, is
  below 0.1 in 41, and reaches 0.5 in 18. No prediction is empty: a Dice of
  zero means the model marked blood somewhere else.
- **Over-segmentation.** Mean precision is 0.209 (median 0.144) against a
  mean recall of 0.372 (median 0.403). The predicted volume exceeds the
  reference volume in 91 of the 108 scans and is more than twice the
  reference in 57. The signed volume error (predicted minus reference) has a
  mean of +7.2 mL and a median of +4.6 mL, with a range of −61.4 to +51.0 mL;
  the mean absolute volume error is 9.9 mL (median 5.8 mL). The median
  reference volume is 5.2 mL and the median predicted volume 11.5 mL. A
  reviewer should expect the mask to contain voxels that are not annotated
  blood.
- **Class confusion.** Summed over the 108 scans, 25.6% of the 1,532,498
  voxels predicted as SAH lie on reference SAH; 62.3% lie on reference
  background, 6.0% on intraparenchymal haemorrhage and 4.8% on subdural
  haemorrhage. Of the 787,232 reference SAH voxels, 49.8% are predicted as
  SAH and 46.8% as background. Of the 761,112 reference subdural voxels,
  12.8% are predicted as subdural and 72.5% as background. The model has no
  epidural class: 79.8% of the 48,883 reference epidural voxels are
  predicted as background. Of all voxels predicted in the model's four blood
  classes (SAH, IVH, ICH, subdural), 36.5% lie on reference background.

Per-class Dice, over the scans in which the reference contains the class:

| Reference class | Scans with the class | Mean Dice | Median Dice |
| --- | --- | --- | --- |
| Subarachnoid (SAH) | 108 | 0.167 | 0.081 |
| Intraventricular (IVH) | 61 | 0.471 | 0.585 |
| Intraparenchymal (model class ICH) | 76 | 0.463 | 0.523 |
| Subdural | 45 | 0.078 | 0.000 |
| All blood classes together | 108 | 0.438 | 0.401 |

The class table is descriptive and secondary to the prespecified union
target: classes are matched by documented name only. The reference is the
dataset's own annotation; its quality was not assessed here. The overlap on
the scans that were already scored in the v0.1.1 run did not change (105
scans, largest difference in union Dice 0.0), so the low overlap is a
property of the unchanged model on this cohort and was not improved by
release 0.2.0.

Recorded in the summary under `cohorts.bhsd.segmentation` and
`cohorts.bhsd.class_confusion`; the per-scan counts come from
`bhsd-records.json` in the records.

### 2.2 Seg-CQ500: an incomplete task and zero-overlap misses

Denominator 51 scans; all 51 were segmented and scored. No regional stage
was run on this cohort.

- **Incomplete task.** The reference is a binary mask of all intracranial
  haemorrhage, including epidural haemorrhage. The model has no epidural
  class; its SAH, IVH, ICH and subdural classes together are compared with
  the mask. The result is overlap on an incomplete task, not all-haemorrhage
  segmentation accuracy, and it says nothing about SAH specifically.
- **Overlap.** Mean union Dice 0.449, median 0.488, range 0.000 to 0.904 over
  51 scans; mean precision 0.443, mean recall 0.552.
- **Zero-overlap misses.** Union Dice is exactly zero in 7 of the 51 scans
  and below 0.1 in 11. In three of the seven the model marked almost nothing
  where the reference has a large haemorrhage: 0.3 mL predicted against
  112.3 mL (`CQ500-CT-480`), 1.3 mL against 34.2 mL (`CQ500-CT-65`) and
  1.0 mL against 22.0 mL (`CQ500-CT-139`). The signed volume error has a
  mean of −13.0 mL and a median of +0.8 mL, with a range of −441.3 to
  +27.2 mL; the mean absolute volume error is 20.9 mL (median 4.6 mL).
- **The higher mean is not a better model.** The v0.1.1 run scored 19 of the
  51 scans (mean 0.348). Those 19 are the axis-aligned scans, and their
  values are unchanged in the rerun (mean 0.348, median 0.361). The 32 scans
  scored for the first time are the gantry-tilted ones (mean 0.509, median
  0.606). The cohort mean rose because more scans are scored.

Recorded in the summary under `cohorts.seg-cq500.segmentation`; the per-scan
counts come from `seg-cq500-records.json` in the records.

### 2.3 Río Hortega: a replay of another model's stored predictions

No segmentation was run on Río Hortega in the v2 corrected rerun. The blood
masks are the stored predictions of a research Swin model from an earlier
experiment, replayed through the localization and grading stages of release
0.2.0. That model is not the nnU-Net model the software supports, its
training overlap with these scans is unknown, and the dataset's images are
described by their publisher as resampled, skull-stripped and
intensity-normalized, so they are not raw clinical CT. The replay measures
whether the regional stages complete on these inputs (100 of 100 did) and
nothing about segmentation. The Swin predictions are binary, so they
provide no ventricle label: ventricle refinement ran in 0 of the 100 scans
and the ventricular regions are the registered atlas outlines.

Recorded in the summary under `cohorts.rio-hortega`.

## 3. Inputs the software refuses or reads under a declared choice

### 3.1 Scans that are not in Hounsfield units are refused

A CT is refused before any processing when more than 5% of its voxels exceed
3071 HU or when the median of the central third of the volume exceeds
300 HU. One of the 260 cohort scans is refused: BHSD
`ID_a429fd9a_ID_2eabc43f3d`, in which 76.0% of voxels exceed 3071 HU. It
counts as failed and stays in the denominator. In the v0.1.1 run it was
processed and counted as completed, with a union Dice of zero and 13.9 mL of
predicted blood against 0.1 mL in the reference.

The check reads two statistics of the whole image. It was not tested on
scans with other intensity faults (for example a wrong rescale intercept of
a few hundred HU, or a partly corrupted series), and passing it does not
show that the intensities are right. The software does not repair such a
scan; the user must re-export it. Recorded in the summary under
`cohorts.bhsd.reasons` and in the protocol under "Input check".

### 3.2 Conflicting NIfTI headers need a declared choice

A NIfTI file whose qform and sform state different voxel spacings is refused
by default; the software does not guess which transform is right. Three BHSD
scans are of this kind (`ID_727c946e_ID_e1fd84171a`,
`ID_88dbe13f_ID_01c5078fbf`, `ID_cb4c887c_ID_ec2a4643f3`) and failed in the
v0.1.1 run. In the v2 corrected rerun they were read under the `qform`
policy, declared per case before the run with a written reason: the qform is
orthogonal and agrees with the voxel sizes stored in the header, the sform
does not, and the dataset's reference mask for each scan is stored with a
qform only.

This is an inference from header facts. The dataset is distributed as NIfTI
and no DICOM source was consulted, so which transform describes the
acquisition is not known. Physical volumes for these three scans rest on the
qform spacing. All three completed with a complete estimated total; their
union Dice values are 0.000, 0.250 and 0.000, which neither confirms nor
refutes the choice. Recorded in
`research/protocols/public_ct_v2/case_header_policies.json`, in the summary
under `cohorts.bhsd.declared_case_header_policies`, and per case in the
transitions file.

### 3.3 Imported masks need declared labels

AutoHijdra cannot know what the label numbers of a user's mask mean. Blood
labels are declared with `--blood-labels`, and no label is read as ventricle
or intraventricular blood unless it is named with `--ventricle-labels`.
Without that declaration the ventricular regions are the registered atlas
outlines and are not refined from the mask. A wrong declaration is not
detected. Masks are never resampled: a mask that is not on the CT's voxel
grid is refused.

### 3.4 The desktop import does not declare ventricle labels

**Import segmentation** in the desktop application has no field for
ventricle labels, so a mask imported there is processed without ventricle
refinement. The command line (`autohijdra imported-mask ... --ventricle-labels`)
is the only way to declare them. See [USER_GUIDE.md](USER_GUIDE.md).

## 4. Regions

### 4.1 An affine fit of one template

The fourteen regions are a label volume drawn on one CT template and moved
onto the scan by a single affine transform (translation, rotation, scale and
shear). The template is one fixed head; it does not contain the patient's
haemorrhage, mass effect, midline shift, atrophy or ventricular size, and an
affine transform cannot bend to follow them. The regions are project-defined
search compartments, not traced cisterns, and no anatomist has reviewed
them ([ANATOMY_PROTOCOL.md](ANATOMY_PROTOCOL.md)). No measurement of how
closely the transferred regions match a patient's cisterns exists, because
no cohort has regional annotations.

### 4.2 The plausibility bounds catch gross failures only

A registration is rejected when its determinant is not positive, a scale
factor leaves the range 2/3 to 1.5, its rotation exceeds 60 degrees, or the
warped template brain overlaps the scan's intracranial mask with a Dice
below 0.8. These limits are deliberately loose. Passing them shows that the
atlas was not mirrored, grossly compressed or placed mostly outside the
head; it does not show that any region lies on the right structure. In the
v2 corrected rerun the accepted BHSD registrations (101 scans) have an
overlap Dice between 0.843 and 0.965 (median 0.948), scale factors between
0.717 and 1.289, and rotations up to 52.0 degrees; the accepted Río Hortega
registrations (100 scans) have an overlap Dice between 0.935 and 0.978
(median 0.974). Recorded in the summary under
`cohorts.<cohort>.downstream.registration`.

The overlap limit was raised from 0.7 to 0.8 during development, after a
deliberately compressed synthetic head passed at 0.7. In the development
runs no cohort scan had an overlap between 0.7 and 0.8, so the change moved
no case (protocol, "Registration and regions").

### 4.3 Seven BHSD scans have no regions

Localization was attempted on the 108 segmented BHSD scans; 101 were
accepted and 7 were rejected. A rejected scan keeps its segmentation overlap
but has no regions, no proposals and no totals.

- **Six scans, scale out of range.** Their headers state a slice spacing of
  about 2.5 mm, under which the whole cranial cavity spans 80.0 to 98.4 mm
  from vertex to skull base (two 5 mm scans of the same cohort, measured as
  controls, span 125 and 151 mm). The atlas fits only with a stretch of 1.54
  to 1.85 along the slice axis, outside the limit of 1.5. Whether the header
  spacing is wrong for these files is an inference from these measurements;
  no DICOM source was available. The software does not correct the spacing;
  it refuses. In the v0.1.1 run localization counted as completed for these
  six scans, so they are regressions by the protocol's definition. They were
  declared as accepted regressions before the rerun, with the measurements,
  in `research/protocols/public_ct_v2/accepted_regressions.json`.
- **One scan, low overlap.** `ID_56faaf6f_ID_dd8f688dff` is a stack of 48
  slices of 0.5 mm (24 mm in all); 24% of the template brain lies inside its
  field of view and the overlap Dice is 0.610. It had no localization in the
  v0.1.1 run either, so it is not a regression. It shows that a scan covering
  a small part of the head can be rejected as a whole.

The seventh accepted regression is the scan refused by the intensity check
(section 3.1). Recorded in the summary under
`cohorts.bhsd.downstream.registration` and
`cohorts.bhsd.compared_with_v0_1_1.regressed_cases`.

### 4.4 Steep gantry tilt leaves little margin

A gantry-tilted series that is stored as an orthogonal stack is in truth
sheared by the tilt angle, and the registration has to absorb that shear in
its scale factors. The lower scale limit is 0.667. Development evidence, on
the 101 accepted BHSD scans: 58 have a header tilt, and across those 58 the
measured ratio of largest to smallest scale factor follows the ratio that
the shear predicts (Pearson r 0.759). The four scans tilted by more
than 25 degrees (the largest tilt among the accepted scans is 29.0 degrees)
have a smallest scale factor of 0.717 to 0.846, and the 24 scans tilted by
20 to 25 degrees reach down to 0.729, against 0.821 for the 43 untilted
scans. By the derivation in the source (`plausibility_report` in
`src/autohijdra/anatomy/localization.py`), a tilt of 30 degrees together
with a head clearly larger than the template falls below the limit. Such a
scan would be rejected although nothing is wrong with it. No cohort scan
was rejected for a scale factor below the lower limit. Recorded in the
development summary under `cohorts.bhsd.new.header_tilt_vs_scale`.

### 4.5 Some accepted registrations have weak independent support

Development evidence. Three checks that the software does not use were
applied to the accepted registrations: whether the scan is at least 5 HU
darker under the registered lateral ventricles than in brain, whether the
registered and the segmented ventricle centroids lie within 15 mm, and
whether the overlap Dice reaches 0.9. A scan failing any of them is listed
under `accepted_cases_with_weakest_independent_evidence`:

| Cohort | Accepted scans | Listed | Ventricles not darker by 5 HU | Centroids more than 15 mm apart | Overlap Dice below 0.9 | Lowest overlap Dice among listed |
| --- | --- | --- | --- | --- | --- | --- |
| BHSD | 101 | 24 | 8 | 13 | 9 | 0.843 |
| Seg-CQ500 | 51 | 4 | 1 | 2 | 1 | 0.876 |
| Río Hortega | 100 | 10 | 10 | not applicable | 0 | 0.958 |

A scan can fail more than one check. The Río Hortega predictions carry no
ventricle label, so the centroid check does not apply there. These scans
were accepted and were given regions and estimated grades; the checks
suggest that the placement of their ventricular regions deserves the most
doubt. The checks are themselves indirect: intraventricular blood, for
example, also makes a correctly placed ventricle fail the first one. The
Seg-CQ500 figures exist only as development evidence, because the v2
corrected rerun ran no regional stage on that cohort.

### 4.6 Ventricle refinement takes territory from the interhemispheric fissure

Where the segmentation labels ventricle or intraventricular blood within
20 mm of a registered ventricle, those voxels are assigned to the nearest
ventricular region, and this takes precedence over registered cistern
territory at the same voxels. The atlas territory of the interhemispheric
fissure is small (1.9 mL) and lies within 8 mm of the atlas ventricles, so
much of it is reassigned when a patient's ventricles are larger than the
template's. In the v2 corrected rerun, over the 101 localized BHSD scans:

| Cistern or fissure | Median share reassigned (%) | Mean (%) | Maximum (%) | Scans above 50% | Scans entirely reassigned |
| --- | --- | --- | --- | --- | --- |
| Interhemispheric fissure | 66.7 | 60.1 | 98.4 | 68 | 0 |
| Left ambient cistern | 6.4 | 7.3 | 21.9 | 0 | 0 |
| Right ambient cistern | 5.9 | 5.7 | 16.3 | 0 | 0 |
| Left basal Sylvian fissure | 0.0 | 0.0 | 0.9 | 0 | 0 |
| Right basal Sylvian fissure | 0.2 | 0.3 | 2.5 | 0 | 0 |
| Left lateral Sylvian fissure | 5.5 | 8.3 | 25.2 | 0 | 0 |
| Right lateral Sylvian fissure | 2.9 | 6.6 | 26.7 | 0 | 0 |
| Left suprasellar cistern | 6.8 | 8.1 | 32.8 | 0 | 0 |
| Right suprasellar cistern | 8.2 | 7.8 | 26.2 | 0 | 0 |
| Quadrigeminal cistern | 8.2 | 9.6 | 35.4 | 0 | 0 |

In 68 of the 101 scans more than half of the fissure's territory was
reassigned, and the fissure's measurement and grade then rest on the small
remainder. The fissure stayed available in all 101 scans, so this loss is
not visible in the availability counts. Blood that the model labels as
intraventricular inside the registered fissure territory is counted in a
ventricle, not in the fissure. The rule was fixed before the rerun and is
reported as a limitation of the regions, not as a result.

The 20 mm limit also leaves some segmented ventricle unassigned. Development
evidence, BHSD: in 22 of the 98 scans in which refinement ran, more than 5%
of the segmented ventricle voxels lay farther than 20 mm from every
registered ventricle and were assigned to no ventricular region (median
share unassigned 1.7%, largest 26.3%).

Recorded in the summary under
`cohorts.bhsd.downstream.registration.ventricle_refinement`, per case in the
records, and in the development summary under
`cohorts.bhsd.new.ventricle_refinement`.

### 4.7 Regional outputs of release 0.1.1 on raw head CT should not be used

Development evidence. The registration of release 0.1.1 was replayed on the
cohorts and judged by the bounds of section 4.2. It placed the atlas
implausibly, compressed onto part of the head, on all 108 replayed BHSD
scans (smallest scale factor: median 0.470, range 0.141 to 0.660; overlap
Dice: median 0.411 against 0.948 for the new registration on the same
scans) and on all 51 Seg-CQ500 scans (smallest scale factor: median 0.443,
range 0.123 to 0.605; overlap Dice: median 0.358 against 0.952). On Río
Hortega, whose images are skull-stripped, 6 of 100 replayed placements were
implausible. The refused scan of section 3.1 was not part of the BHSD
replay.

Release 0.1.1 did not fail these placements, so the regional counts
published for BHSD with release 0.1.1 (localization completed in 104 of 106
scans, complete estimated totals in 14) describe regions that were not on
the anatomy. They remain in the record as published and should not be used.
The union Dice values of release 0.1.1 do not depend on registration and
are unaffected. Recorded in the development summary under
`cohorts.<cohort>.old_replay` and `cohorts.<cohort>.paired_old_vs_new`.

The development summary was produced with a development revision of the
registration source, identified in the file by
`working_tree_localization_sha256`; that is not the checksum of the released
file. The seven BHSD rejections and the scale factors of the 101 accepted
BHSD scans in it are the same as in the records of the v2 corrected rerun.

## 5. Proposed grades

### 5.1 The strict rules rarely complete a case

The strict rules propose grade 0 where no blood is measured and grade 1 in
one narrow ventricular pattern, and abstain otherwise, because the original
rubric gives no numerical cut-offs. In the v2 corrected rerun they produced
a full set of fourteen proposals in 3 of 109 BHSD scans and 2 of 100 Río
Hortega scans (4 and 3 in the v0.1.1 run). A reviewer grades the rest.

### 5.2 The estimated mode uses uncalibrated thresholds

The optional estimated mode proposes grades 1 to 3 from the shape of the
blood in each region, using fixed cut-offs on thickness, extent, slice
coverage and peak slice area (`EstimateConfig` in
`src/autohijdra/scoring/estimates.py`). The cut-offs are engineering
estimates. They were not fitted to graded cases, have not been compared
with any reader, and were deliberately left unchanged between the v0.1.1
run and the v2 corrected rerun. See [SCORING_PROTOCOL.md](SCORING_PROTOCOL.md).

In the v2 corrected rerun the estimated mode gave a complete total in 99 of
109 BHSD scans (2 partial, 7 without regions, 1 refused) and in 100 of 100
Río Hortega scans. These are counts of availability. They rest on the
segmentation of section 2 and the regions of section 4, and no expert
grades exist to compare them with. In the two partial BHSD scans one
ventricular region was unavailable ("Anatomy territory is too small for
estimation."): the third ventricle in `ID_10c64d22_ID_4c9aad31ca` and the
fourth ventricle in `ID_faa3c13d_ID_c31106b8dc`.

Estimated totals are labelled unreviewed in the software and must not be
reported as Hijdra scores.

### 5.3 A grid rotated in-plane by exactly 45 degrees may get no estimate

Historical v0.2.0 behavior. The estimated mode names each voxel axis after the world axis it lies
closest to. On an orthogonal grid rotated in-plane by exactly 45 degrees
the two in-plane voxel axes are equally close to two world axes. Whether the
software then assigns the axes, or withholds all fourteen estimates with the
reason "Grid is too oblique to identify a slice axis", depends on how the
platform rounds two cosines. In the automated tests of this release a
synthetic grid of that kind was estimated on Linux and macOS and withheld on
Windows. Neither outcome gives a different grade: the estimate is either the
same as on the unrotated grid or absent. No scan of the three cohorts gave
this reason. The rule was not changed for 0.2.0, so that the released source
is the source that produced the v2 corrected rerun. Checked by
`tests/test_estimated_scoring.py`.

The v0.2.1 source detects ties between dominant normalized
direction cosines within `1e-12` and deterministically withholds estimates
with an explicit tie reason. Tests cover exact ties represented with
floating-point roundoff, different planes and reordered/flipped axes, plus
nearby non-tie angles. The six-environment patch matrix at `8132f271`
passed on macOS, Windows and Linux with Python 3.11/3.12:
[observed test run](https://github.com/abachu2005/AutoHijdra/actions/runs/47739829092).
Final published-asset verification remains a separate gate.
This removes the platform-dependent decision from the patch source;
it does not make the exactly tied grid estimable or change frozen v2 results.

## 6. Run time was measured on one machine, on CPU only

The v2 corrected rerun used a 16-vCPU cloud CPU worker without a GPU, with
the model limited to four threads and test-time augmentation off, and the
three cohorts ran on that worker at the same time. Per-case run time as
recorded by the evaluation runner, completed cases only:

| Cohort and stages | Cases | Mean (s) | Median (s) | Minimum (s) | Maximum (s) |
| --- | --- | --- | --- | --- | --- |
| BHSD: segmentation, localization, proposals | 108 | 107.5 | 101.8 | 44.9 | 209.2 |
| Seg-CQ500: segmentation only | 51 | 142.5 | 131.7 | 83.0 | 247.6 |

These figures are descriptive. They are not a benchmark, they were not
repeated, and they will differ on other hardware. They are not comparable
with the times published for release 0.1.1, which ran on 4 virtual CPUs. No
GPU run, no desktop-hardware run and no timing of a reviewer exist. Recorded
in the summary under `cohorts.<cohort>.runtime_seconds_completed`.

### 6.1 Recovered historical registration-only timing samples

Separate development evidence, not a new inference run:
`research/reproducibility/closure-v021/registration_timing_summary.json`
contains six verified terminal samples, new/old registration modes for
three cohorts, with 8/8 completed cases per sample. Selection was the first
eight cases in each development manifest. Median observed seconds, new
versus old: BHSD 16.471/11.707, Seg-CQ500 23.585/60.725, Río Hortega
15.388/7.290. The timing JSON names the latter cohorts `cq500` and `rio`.

The samples record four CPUs, one registration thread, ITK environment
threads 4, NumPy 2.4.6, SimpleITK 2.5.6 and source/status hashes.
Sequential execution was requested, but no independent utilization trace
was retained. These small convenience samples are registration/localization
only, not controlled CT-only throughput or reader-time measurements. They
do not establish general speedup, clinical efficiency or reader-time savings.
The frozen v2 whole-pipeline timings above remain separate.

## 7. Licences restrict what the optional routes may be used for

The AutoHijdra source is Apache-2.0, but the routes beyond manual review
depend on third-party assets with narrower terms: the segmentation model
weights are CC BY-NC 4.0, the CT template and the atlas derived from it are
CC BY-NC-SA 4.0, BHSD is handled as CC BY-NC-ND 4.0, and the CQ500 images
are CC BY-NC-SA 4.0 with an end-user licence agreement. None of them is
included in the repository or its releases. Use of the atlas or the model is
noncommercial research use, and the BHSD and CQ500 files may not be
redistributed, which is why only pixel-free records are published. Two of
the dataset licence readings are this project's conservative interpretation
of conflicting or archived statements. The details and the evidence are in
[THIRD_PARTY_ASSETS.md](THIRD_PARTY_ASSETS.md).

## 8. Not measured

- Accuracy of any regional grade or total against an expert reader.
- Agreement between readers with and without the software, review time, or
  any effect on a clinical decision or outcome.
- Accuracy of the region placement against anatomical annotations.
- Performance on a cohort that was not used during development.
- False-positive behaviour on scans without haemorrhage: every scan of the
  BHSD cohort has annotated SAH, and the Seg-CQ500 scans all have a
  haemorrhage mask.
- The CT-only route on DICOM input in the public cohorts: all three cohorts
  are NIfTI files.
- Segmentation on a GPU, and any effect of hardware on the predictions.
- Whether the public scans overlap the training data of either segmentation
  model.

## 9. Release verification and historical replication

The versioned release's publication and verification attestations identify
integrated CI, real upstream acquisition/real-data checks,
public-source/evidence rebuild and platform packaging; deployed-site checks
establish download availability. Source files or configured workflows alone
do not establish successful runs. The pixel-free bridge rebuilds historical
summaries/decisions but does not supply unpublished Río Swin inputs or
independently reconstruct that historical inference.

Zenodo publication is user-deferred. Historical Valkyrie Slurm job `11625`
completed for v0.1.1 replication, not v2 or the patch. Independent
artifact intake and result verification remain outstanding; access is
authorized for that intake. The bounded artifact intake described
in [TECHNICAL_HANDOFF_0.2.1.md](TECHNICAL_HANDOFF_0.2.1.md) requires
source/configuration/model/data hashes, CPU/GPU differences, separate
cohort denominators and failure accounting, with no exact-match promise.
Neither the separate replication intake nor deferred Zenodo excuses any
other in-scope closure deliverable.
PyPI, signing and clinical work are outside scope.
