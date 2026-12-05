# Related work and positioning

Sources checked on 3 December 2026. Spelling is British in the prose; titles in
the reference list keep their published spelling.

## 1. Purpose and scope

This document places AutoHijdra among published grading scales, blood
quantification methods, segmentation tools, datasets and research-software
papers. It is written for a methods reviewer who wants to know what already
exists and what AutoHijdra adds.

AutoHijdra is research software, not a clinical tool. Its contribution is a
reproducible, inspectable workflow. The following have **not** been evaluated
and are not claimed anywhere in this document:

- clinical diagnostic accuracy;
- agreement with expert Hijdra graders (there is no expert regional Hijdra
  reference standard in the evaluation);
- reader time savings;
- prediction of vasospasm, delayed cerebral ischaemia (DCI) or functional
  outcome.

No AutoHijdra performance number appears here; the evaluation results are in
[VALIDATION_REPORT.md](VALIDATION_REPORT.md) and
[PUBLIC_DATA_REPRODUCTION.md](PUBLIC_DATA_REPRODUCTION.md). Numbers quoted from
other papers are attributed to their own cohort and metric. They come from
different patients, scanners, reference standards and definitions, so they must
not be compared with each other or with AutoHijdra.

How the sources were checked, and what could not be verified, is recorded in
[section 9](#9-verification-notes).

## 2. Grading scales for SAH blood burden on CT

**Hijdra sum score.** Hijdra et al. [1] graded the amount of blood separately
in 10 basal cisterns and fissures and in 4 ventricles on the initial CT. A
figure legend reproduced from that paper names the cisternal sites as the
frontal interhemispheric fissure, the lateral parts of the Sylvian fissure,
the basal parts of the Sylvian fissure, the suprasellar cistern, the ambient
cisterns and the quadrigeminal cistern [13]; counting the paired sites on each
side gives ten. Each cistern and ventricle is graded 0 to 3 and the components
are summed [13], so the cisternal sum spans 0 to 30, the ventricular sum 0 to
12 and the combined score 0 to 42. In 182 consecutive patients graded by three
observers, pairwise kappa was 0.35 to 0.65 for individual cisterns or fissures
and 0.47 to 0.74 for individual ventricles, and the rank correlation of the
summed scores was described as very high [1]. Only the abstract of [1] was
read for this document, so the wording of the grade definitions is not
reproduced here. AutoHijdra's own operational rules are in
[SCORING_PROTOCOL.md](SCORING_PROTOCOL.md).

**Fisher scale.** Fisher et al. [2] related the amount and distribution of
subarachnoid blood on CT to later vasospasm in 47 patients with a ruptured
aneurysm. Severe vasospasm followed in 1 of 18 patients with no or diffuse
blood and in 23 of 24 patients with clots larger than 5 x 3 mm or layers at
least 1 mm thick. The authors called the grading partly subjective and the
findings preliminary.

**Claassen and modified Fisher scales.** Claassen et al. [3] studied 276
patients and found that blood completely filling any cistern or fissure and
blood in both lateral ventricles were independent, additive risk factors for
DCI; they proposed a scale that counts both. Frontera et al. [4] defined the
modified Fisher scale from cisternal blood and intraventricular haemorrhage in
1,355 patients from the placebo arms of four trials. After adjustment, the
modified scale remained associated with symptomatic vasospasm (adjusted odds
ratio 1.28 per grade, 95% CI 1.06 to 1.54) and the original Fisher scale did
not.

**BNI scale.** Wilson et al. [5] assigned a grade of 1 to 5 from a single
measurement of maximal subarachnoid clot thickness in 250 patients. They
reported mean inter- and intra-observer kappa of 0.65 and 0.81 for their scale
and 0.51 and 0.35 for the Fisher scale.

**Inter-rater reliability.** The published evidence is mixed and depends on
the scale and the study:

- van Norden et al. [6], 132 patients, three observers: kappa 0.67 to 0.75 for
  Hijdra total sum scores and 0.37 to 0.55 for the Fisher scale.
- Kramer et al. [7], 271 patients, four readers: kappa was slightly better for
  the modified Fisher and Claassen scales than for the Fisher scale.
- Woo et al. [8], 165 patients, four observers, Fleiss kappa: Fisher 0.53,
  modified Fisher 0.42, Claassen 0.38, BNI 0.20, Hijdra 0.66.
- Melinosky et al. [9], 46 neurointensivists grading 15 scans: Kendall's
  coefficient of concordance 0.586 for the modified Fisher scale.
- Jiménez-Roldán et al. [10], 150 patients, two observers: weighted kappa
  below 0.65 for the qualitative scales, with very strong reproducibility for
  the Hijdra scores and for two semi-automatic volume measurements.

**Association with outcomes.** A systematic review of 53 studies found that
the Fisher scale, the modified Fisher scale and the Hijdra sum score were all
associated with clinical DCI; the Fisher scale was significantly associated in
62% of studies and the other scales in 88 to 100%, and no pooled odds ratio
could be calculated for the Hijdra score [11]. van Norden et al. [6] and Woo
et al. [8] reported associations between higher Hijdra scores and poor
outcome. For measured volume, Ko et al. [12] found in 160 patients that higher
quartiles of cisternal plus intraventricular blood volume, quantified on
digitised images, were associated with DCI (odds ratios 2.6, 4.1 and 6.1 against the lowest
quartile), with discrimination equivalent to the modified Fisher scale.
Jiménez-Roldán et al. [10] reported that larger volumes were related to DCI
and poor outcome. These studies motivate regional blood measurement. They do
not show that any automated proposal reproduces an expert's Hijdra grade.

## 3. Automated and semi-automated SAH blood quantification

No published method was found that automatically proposes the fourteen
regional Hijdra components. The search terms are listed in section 9; this is
a statement about what the search found on the date given, not proof that no
such work exists. The closest published work is described below.

### 3.1 Total blood volume

- **Boers et al. [14]** developed an automatic method for SAH volume and
  density. An atlas, built by registering the LPBA40 MR brain atlas to a
  reference CT with Elastix, labels brain structures on each scan, and blood
  is detected as a relative density increase. Validation used 30 patients
  against manual delineation by two radiologists (intraclass correlation for
  volume 0.98). Hijdra and Fisher grades were assigned by observers as
  comparators. Code or model availability is not stated in the article.
- **Zijlstra et al. [15]** applied that method to 333 patients and reported an
  adjusted odds ratio for DCI of 1.02 per millilitre of total blood (95% CI
  1.01 to 1.03).
- **Barros et al. [16]** segmented SAH with a convolutional network and
  reported agreement of automatic with manual volume (intraclass correlation
  0.97). The article states that data are available on request; no code link
  was found.
- **Thanellas et al. [17]** trained a 2D U-Net on 90 SAH and 22 control scans
  and tested identification and localisation of SAH on 1,379 external cases.
  The output is a binary blood mask. Code is public under GPL-3.0 [18]; the
  clinical data are not public.
- **García-García et al. [21]** trained a Swin UNETR model on 100 manually
  segmented scans from Río Hortega University Hospital and tested it on 10
  external patients. The pipeline outputs a blood mask, a volume and a PDF
  report. Code and a pretrained model are in a public repository under an
  Academic Non-Commercial licence [23], and the 100 scans with masks are on
  Zenodo under CC BY 4.0 [30]. A companion paper predicts mortality from the
  initial CT [22].
- **Kiewitz et al. [24]** (Charité, Berlin) trained 2D and 3D nnU-Net [45]
  configurations on 73 scans for six classes: subarachnoid, intraventricular,
  intracerebral and subdural haemorrhage, aneurysm and ventricles. They tested
  on 20 internal scans and 104 external scans of primary intracerebral
  haemorrhage. The abstract names automation of score assessment as a
  potential use of segmentation; the study itself evaluates segmentation.
  Checkpoints are on Zenodo under CC BY-NC 4.0
  [25]; the training data are not public. This is the model AutoHijdra runs.
- **Urbanos et al. [27]** trained nnU-Net models for aneurysmal subarachnoid,
  intraparenchymal and intraventricular haemorrhage on in-house and public
  data and related the volumes to six-month outcome. Code availability was not
  verified.
- **Li et al. [28]** quantified haemorrhage with a 3D U-Net inside a
  proprietary software product and compared the volumes with the modified
  Fisher scale and the Hijdra sum score for predicting DCI. Hijdra scores were
  assigned manually.

### 3.2 Regional or compartmental blood volume

- **Ko et al. [12]** quantified cisternal and intraventricular volumes on
  digitised images and noted more blood in the cisterns corresponding to the
  vascular territory where DCI developed.
- **van der Steen et al. [19]** segmented blood automatically in 282 patients
  and then classified it **manually** as cisternal, intraventricular,
  intraparenchymal or subdural. The adjusted odds ratio for DCI per millilitre
  was 1.02 (95% CI 1.01 to 1.04) for cisternal blood.
- **Yuan et al. [20]** trained three U-Nets for cisternal, sulcal and
  ventricular blood, where "sulcal" includes the Sylvian and interhemispheric
  fissures. In 190 patients, combined cisternal and sulcal volume correlated
  with the manually graded Hijdra sum score (Spearman rho 0.75). The output is
  three compartment volumes, not per-cistern grades. Code availability is not
  stated in the text that was read.
- **Simeone et al. [26]** used a density-based algorithm in 145 patients to
  segment total, supratentorial, cisternal and intraventricular blood.
  Cisternal volume correlated with the manually graded cisternal Hijdra score
  (R squared 0.79). Only the abstract was read.
- **Wirtz et al. (SAHVAI) [29]** describe a deep-learning volume measurement
  developed on 92 scans from 10 patients that covers five cisternal spaces
  (suprasellar, perimesencephalic, prepontine, Sylvian, interhemispheric) and
  renders 3D maps. Data are available on request; code availability is not
  stated.
- **Cepeda et al. (CEREBLEED) [31]**, a preprint, segments haemorrhage
  subtypes and intracranial structures, overlaps the haemorrhage mask with
  atlas-derived templates of the basal cisterns, posterior fossa and third and
  fourth ventricles, and computes its own severity index. It is offered as a
  web platform; the training data included BHSD, Seg-CQ500 and INSTANCE.
- **Föttinger et al. [32]** propose a simplified manual estimate, derived from
  the ABC/2 formula and applied to five cisternal compartments, evaluated in
  277 patients.

Across this group, regional output stops at a few compartments or uses manual
classification, and the Hijdra score appears only as a manually graded
comparator.

## 4. Intracranial haemorrhage tools and public datasets

### 4.1 Datasets

| Dataset | What it is | Licence or access terms (as verified) | Relation to AutoHijdra |
| --- | --- | --- | --- |
| Río Hortega SAH [30, 21] | 100 non-contrast CT scans of SAH with expert bleeding masks; resampled, skull-stripped and intensity-normalised | CC BY 4.0 (Zenodo record) | Used as data (n = 100). Images are not raw clinical CT. No Hijdra grades. |
| BHSD [33] | 192 volumes with voxel labels for five haemorrhage types, plus volumes with slice labels (2,200 in the abstract, 2,000 in the body text), rebuilt from the RSNA 2019 data | Conflicting: repository README says "NCND", no commercial use, no modification; the Hugging Face card says MIT | Used as data (n = 109 volumes with SAH labels). Treated under the most restrictive statement. |
| CQ500 [34] | 491 head CT scans with scan-level reads by three radiologists | CC BY-NC-SA 4.0 plus an end-user licence agreement, read from Internet Archive copies of the original host, which is offline (see [THIRD_PARTY_ASSETS.md](THIRD_PARTY_ASSETS.md)) | Source of the Seg-CQ500 images and of the CT template [44] from which the AutoHijdra atlas is derived. |
| Seg-CQ500 [35, 36] | Binary haemorrhage masks for 51 CQ500 scans, labelled by a radiology resident and a neuroradiologist | Masks CC BY 4.0 (Zenodo record); images under the CQ500 terms | Used as data (n = 51). Masks are all-haemorrhage, not SAH-specific. |
| RSNA 2019 [37] | 874,035 images from 25,312 examinations with image-level labels for five haemorrhage types | "Released under a noncommercial license" [37]; the licence text was not read | Not used directly. It is the source of BHSD. No voxel masks. |
| INSTANCE 2022 [38] | 200 scans (100 training, 30 validation, 70 test) with binary haemorrhage masks | Signed agreement; challenge use only; the terms name "CC BY-NC-ND 6.0" | Not used. |
| PhysioNet CT-ICH [39, 40] | 82 trauma CT scans with haemorrhage masks agreed by two radiologists | PhysioNet Restricted Health Data License 1.5.0 for version 1.3.1; registered users sign a data use agreement | Not used. |

None of these datasets carries regional Hijdra grades. That is why
AutoHijdra's public-cohort evaluation cannot address grading agreement.

### 4.2 Open segmentation tools

- **BLAST-CT** [41] segments intraparenchymal haemorrhage, extra-axial
  haemorrhage, perilesional oedema and intraventricular haemorrhage in
  traumatic brain injury. Code is Apache-2.0 and a pretrained model is
  downloaded on first use; the README states it is not intended for clinical
  use. An extension by Piçarra et al. [42] maps a CT atlas to the scan by
  linear registration, reports lesion volume per brain region and derives
  quality-control metrics that flag registration failures. It is the nearest
  precedent for atlas-based regional quantification with failure detection.
  Its regions are parenchymal atlas regions for trauma, not Hijdra cisterns,
  and traumatic SAH is merged into the extra-axial class.
- **DeepBleed** [43] segments intracerebral and intraventricular haemorrhage.
  It was trained on 112 scans from the MISTIE II trial and tested on 500 scans
  from MISTIE III. Code and weights are public under CC BY-NC-ND 4.0, with a
  Docker image.
- **Viola-UNet** [46] won the validation phase of INSTANCE 2022. Code is
  Apache-2.0; pretrained weights and Docker images are CC BY-NC-ND 4.0. The
  current README describes multi-class models (epidural, subdural,
  subarachnoid, intraparenchymal, intraventricular) and standalone Windows and
  macOS applications.
- **TotalSegmentator** [47] is Apache-2.0. Its `cerebral_bleed` task labels
  intracerebral haemorrhage and `ventricle_parts` labels ventricular
  subdivisions; both are open. Its `brain_structures` task, which includes a
  subarachnoid-space label and a ventricle label on CT, needs a separate
  licence that is free for non-commercial use. None of these tasks labels
  subarachnoid blood or individual cisterns.
- **nnU-Net** [45] is the Apache-2.0 framework underlying the Charité model
  and TotalSegmentator.

AutoHijdra does not bundle, call or depend on BLAST-CT, DeepBleed, Viola-UNet
or TotalSegmentator. In principle a blood mask from any of them could be
supplied through the imported-mask path, provided it is on the CT grid and its
label meaning is declared. This has not been tested, and a mask that excludes
subarachnoid blood would not be meaningful input for Hijdra regions.

## 5. Research-software precedents

Several widely used tools were introduced by papers whose main contribution is
the software and its availability, not a diagnostic accuracy claim:

- **3D Slicer** [48]: an overview of a free open-source platform for
  prototyping, developing and evaluating image analysis tools for clinical
  research, illustrated by use cases.
- **ITK-SNAP** [49]: the methods and software engineering behind an
  open-source segmentation application, with intra- and inter-rater
  reliability experiments for two structures.
- **nnU-Net** [45]: a self-configuring segmentation method released as an
  out-of-the-box tool and tested on 23 public datasets.
- **TotalSegmentator** [47]: a public model, toolkit and annotated dataset,
  with the sampled and excluded examinations counted (1,368 sampled, 164
  excluded for stated reasons, 1,204 used).
- **MONAI Label** [50], **FSL** [51] and **FreeSurfer** [52]: framework and
  package papers. Only their bibliographic records were checked.
- **CorridorKit** [53]: a bioRxiv preprint, not peer reviewed, sharing its
  first author with AutoHijdra. It presents open-source software for geometric
  comparison of surgical corridors and reports a reproducible phantom,
  numerical verification counts, input failure accounting (12 of 130 public
  image and label pairs failed a geometry agreement check), continuous
  integration on three operating systems, and a limitations paragraph.
  AutoHijdra follows the same reporting pattern.

Taken together, these papers report where the software and its assets can be
obtained and under which licence; what was verified and how to repeat it;
which inputs were excluded or failed, with counts; and what the software does
not establish. Piçarra et al. [42] add expert rating of registration quality
and an automatic failure flag. AutoHijdra's golden verification suite,
six-environment CI matrix, native installers and frozen, pixel-free evidence
archives with failure accounting are meant to meet that standard. They are
engineering evidence, not clinical validation.

## 6. Capability comparison

This is a capability table, not a performance table. Entries are **yes**,
**no**, **partly** or **not reported**, and describe what the cited public
sources state. "Not reported" means the sources read did not mention the
capability; it does not mean the capability is absent. "No" means the sources
describe a different output or delivery. The bracketed letter in each cell
points to the note for that row.

| Tool or method | Public source code | Public model weights | Regional blood output | Hijdra component proposals | Explicit per-region abstention | Reviewer correction interface | Provenance export | Gantry-tilt handling | Packaged installers | Public-cohort evidence archive |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Boers et al. 2014 | not reported [a] | not reported [a] | no [a] | no [a] | not reported [a] | not reported [a] | not reported [a] | not reported [a] | not reported [a] | not reported [a] |
| Barros et al. 2020 | not reported [b] | not reported [b] | no [b] | no [b] | not reported [b] | not reported [b] | not reported [b] | not reported [b] | not reported [b] | not reported [b] |
| Thanellas et al. 2023 | yes [c] | yes [c] | no [c] | no [c] | not reported [c] | not reported [c] | not reported [c] | not reported [c] | not reported [c] | not reported [c] |
| Yuan et al. 2023 | not reported [d] | not reported [d] | partly [d] | no [d] | not reported [d] | not reported [d] | not reported [d] | not reported [d] | not reported [d] | not reported [d] |
| Simeone et al. 2025 | not reported [e] | not reported [e] | partly [e] | no [e] | not reported [e] | not reported [e] | not reported [e] | not reported [e] | not reported [e] | not reported [e] |
| García-García et al. 2024 | yes [f] | yes [f] | no [f] | no [f] | not reported [f] | not reported [f] | not reported [f] | partly [f] | not reported [f] | not reported [f] |
| Kiewitz et al. 2024 (Charité) | yes [g] | yes [g] | no [g] | no [g] | not reported [g] | not reported [g] | not reported [g] | not reported [g] | not reported [g] | not reported [g] |
| SAHVAI (Wirtz et al. 2025) | not reported [h] | not reported [h] | partly [h] | no [h] | not reported [h] | not reported [h] | not reported [h] | not reported [h] | not reported [h] | not reported [h] |
| CEREBLEED (preprint, 2025) | not reported [i] | not reported [i] | partly [i] | no [i] | not reported [i] | not reported [i] | not reported [i] | not reported [i] | no [i] | not reported [i] |
| BLAST-CT | yes [j] | yes [j] | partly [j] | no [j] | partly [j] | not reported [j] | not reported [j] | not reported [j] | no [j] | not reported [j] |
| DeepBleed | yes [k] | yes [k] | no [k] | no [k] | not reported [k] | not reported [k] | not reported [k] | not reported [k] | partly [k] | not reported [k] |
| Viola-UNet | yes [l] | yes [l] | no [l] | no [l] | not reported [l] | not reported [l] | not reported [l] | not reported [l] | yes [l] | not reported [l] |
| TotalSegmentator (brain tasks) | yes [m] | partly [m] | partly [m] | no [m] | not reported [m] | not reported [m] | not reported [m] | not reported [m] | no [m] | not reported [m] |
| **AutoHijdra** | yes [n] | no [n] | yes [n] | yes [n] | yes [n] | yes [n] | yes [n] | yes [n] | yes [n] | yes [n] |

Notes:

- **[a]** Article [14] and its applications [15, 19]. Outputs total volume and
  density. Hijdra grades were manual comparators; in [19] the location classes
  were assigned manually. No code or model link in the article.
- **[b]** Article [16]. Outputs a blood segmentation and volume. Data on
  request; no code link found.
- **[c]** Article [17] and repository [18]. GPL-3.0. The README describes
  inference with the trained network; the weight files were not inspected.
  Output is a binary mask.
- **[d]** Article [20]. Three compartment volumes (cisternal, sulcal,
  ventricular). Hijdra scores were manual comparators.
- **[e]** Abstract of [26]. Total, supratentorial, cisternal and
  intraventricular volumes. Hijdra scores were manual comparators.
- **[f]** Article [21] and repository [23]. Academic Non-Commercial Source Code
  Licence, so the code is public but not under an open-source licence. A
  pretrained model link is in the README. Output is total volume with a PDF
  report; a graphical interface for Linux selects input and output
  directories. The preprocessing uses the tilt-corrected output of dcm2niix.
  The training scans and masks are public [30].
- **[g]** Article [24], repository and Zenodo record [25]. CC BY-NC 4.0. The
  repository holds nnU-Net configuration and inference instructions. Classes
  are haemorrhage types, ventricles and aneurysm, with no per-cistern output.
- **[h]** Article [29]. The segmentation covers five cisternal spaces;
  per-space volumes were not found in the text read. Data on request.
- **[i]** Preprint [31]. Region-specific volumes come from atlas templates of
  the basal cisterns, posterior fossa and third and fourth ventricles. It
  computes its own severity index, not a Hijdra score. Delivered as a web
  platform that returns masks and a PDF report; no code repository is named.
- **[j]** Article [41], extension [42] and repository README. Apache-2.0;
  weights download on first run. Per-region lesion volume uses linear atlas
  registration over brain-atlas regions, not Hijdra cisterns. Automatic
  quality-control metrics flag registration failures [42]; per-region
  abstention is not described. Distributed as a Python package.
- **[k]** Article [43] and repository. CC BY-NC-ND 4.0. Intracerebral and
  intraventricular haemorrhage only. A Docker image is provided.
- **[l]** Article [46] and repository README. Code Apache-2.0; weights and
  Docker images CC BY-NC-ND 4.0. Classes are haemorrhage types, not anatomical
  regions. Standalone Windows and macOS applications are linked from the
  README; they were not downloaded or tested.
- **[m]** Article [47] and repository README. Apache-2.0. `cerebral_bleed` and
  `ventricle_parts` are open; `brain_structures` needs a free non-commercial
  licence. The tasks give anatomy labels and an intracerebral haemorrhage
  label, with no per-cistern blood output. Distributed as a Python package.
- **[n]** From the AutoHijdra documentation ([METHODS.md](METHODS.md),
  [SCORING_PROTOCOL.md](SCORING_PROTOCOL.md),
  [THIRD_PARTY_ASSETS.md](THIRD_PARTY_ASSETS.md)). The source is Apache-2.0.
  AutoHijdra publishes no model weights of its own: it runs the third-party
  Charité checkpoints [25], which each researcher downloads separately, or
  takes an imported mask. Hijdra component proposals are uncalibrated and have
  not been compared with expert grades. Every "yes" in this row is a statement
  that the feature exists, not that it is accurate.

## 7. Where AutoHijdra sits and what it does not do

**The gap.** Published work gives total SAH volume, a few compartment
volumes, or haemorrhage-type masks. Where Hijdra scores appear, experts
assigned them by hand as a comparator. The step from a blood mask to the
fourteen regional components, with the evidence for each proposal open to
inspection, was not found in published or public software. AutoHijdra
addresses that step as research infrastructure:

- regional blood evidence in the 10 cisterns and fissures and 4 ventricles,
  from a registered and per-patient refined atlas;
- proposed component grades in a strict source-linked mode that abstains when
  evidence is insufficient, and a hybrid estimated mode labelled uncalibrated;
- per-region abstention with a stated reason, and totals only when every
  required region is available;
- a desktop review interface in which mask and score corrections are logged;
- a study table with provenance (model hash, atlas version, geometry handling,
  quality-control results, corrections);
- installers, a verification suite and frozen evidence archives so that other
  groups can repeat the technical checks.

Whether those proposals agree with expert graders is an open question that
this software is designed to help answer. It does not answer it.

**What AutoHijdra does not provide.**

- No diagnostic accuracy, grader agreement, reader time or outcome prediction
  result (section 1).
- No expert regional Hijdra reference standard. The public cohorts have blood
  masks only (section 4.1).
- No independent segmentation model. Blood segmentation depends on the
  third-party Charité checkpoints [24, 25], which are CC BY-NC 4.0, not
  bundled, and limited to non-commercial use. Errors in that model propagate
  to every regional measurement.
- No independently validated anatomy. The atlas is derived from a CC BY-NC-SA
  4.0 CT template [44]; its regions are project-defined search compartments
  that no anatomist has reviewed.
- No official thresholds. The 0 to 3 rules are the project's own computational
  reading of the published grades, not thresholds taken from [1].
- No held-out evaluation. The three public cohorts (Río Hortega n = 100, BHSD
  n = 109, Seg-CQ500 n = 51) were also used during development, so they are
  not an independent test set. The evaluation of release 0.2.0 is a rerun on
  these same cohorts after the defects found on them were corrected; it is
  post-correction evidence, not an untouched test. All known limitations are
  listed in [LIMITATIONS.md](LIMITATIONS.md).
- No claim of being better, more accurate or faster than any tool in this
  document. Section 6 compares stated capabilities only.

## 8. References

DOIs for all journal and conference items were resolved through the Crossref
API on 3 December 2026. "Read at" gives the page where the content used here
was read, when it differs from the DOI.

1. Hijdra A, Brouwers PJ, Vermeulen M, van Gijn J. Grading the amount of blood on computed tomograms after subarachnoid hemorrhage. Stroke. 1990;21(8):1156–1161. [doi:10.1161/01.STR.21.8.1156](https://doi.org/10.1161/01.STR.21.8.1156). Read at <https://pubmed.ncbi.nlm.nih.gov/2389295/>.
2. Fisher CM, Kistler JP, Davis JM. Relation of cerebral vasospasm to subarachnoid hemorrhage visualized by computerized tomographic scanning. Neurosurgery. 1980;6(1):1–9. [doi:10.1227/00006123-198001000-00001](https://doi.org/10.1227/00006123-198001000-00001). Read at <https://pubmed.ncbi.nlm.nih.gov/7354892/>.
3. Claassen J, Bernardini GL, Kreiter K, Bates J, Du YE, Copeland D, Connolly ES, Mayer SA. Effect of cisternal and ventricular blood on risk of delayed cerebral ischemia after subarachnoid hemorrhage: the Fisher scale revisited. Stroke. 2001;32(9):2012–2020. [doi:10.1161/hs0901.095677](https://doi.org/10.1161/hs0901.095677).
4. Frontera JA, Claassen J, Schmidt JM, Wartenberg KE, Temes R, Connolly ES, Macdonald RL, Mayer SA. Prediction of symptomatic vasospasm after subarachnoid hemorrhage: the modified Fisher scale. Neurosurgery. 2006;59(1):21–27. [doi:10.1227/01.NEU.0000218821.34014.1B](https://doi.org/10.1227/01.NEU.0000218821.34014.1B). Read at <https://pubmed.ncbi.nlm.nih.gov/16823296/>, which lists doi:10.1227/01.neu.0000243277.86222.6c for the same article.
5. Wilson DA, Nakaji P, Abla AA, Uschold TD, Fusco DJ, Oppenlander ME, Albuquerque FC, McDougall CG, Zabramski JM, Spetzler RF. A simple and quantitative method to predict symptomatic vasospasm after subarachnoid hemorrhage based on computed tomography: beyond the Fisher scale. Neurosurgery. 2012;71(4):869–875 (Crossref lists 869–876). [doi:10.1227/NEU.0b013e318267360f](https://doi.org/10.1227/NEU.0b013e318267360f). Read at <https://pubmed.ncbi.nlm.nih.gov/22801639/>.
6. van Norden AGW, van Dijk GW, van Huizen MD, Algra A, Rinkel GJE. Interobserver agreement and predictive value for outcome of two rating scales for the amount of extravasated blood after aneurysmal subarachnoid haemorrhage. J Neurol. 2006;253(9):1217–1220. [doi:10.1007/s00415-006-0205-0](https://doi.org/10.1007/s00415-006-0205-0).
7. Kramer AH, Hehir M, Nathan B, Gress D, Dumont AS, Kassell NF, Bleck TP. A comparison of 3 radiographic scales for the prediction of delayed ischemia and prognosis following subarachnoid hemorrhage. J Neurosurg. 2008;109(2):199–207. [doi:10.3171/JNS/2008/109/8/0199](https://doi.org/10.3171/JNS/2008/109/8/0199).
8. Woo PYM, Tse TPK, Chan RSK, Leung LNY, Liu SKK, Leung AYT, Wong HT, Chan KY. Computed tomography interobserver agreement in the assessment of aneurysmal subarachnoid hemorrhage and predictors for clinical outcome. J NeuroIntervent Surg. 2017;9(11):1118–1124 (online 2016). [doi:10.1136/neurintsurg-2016-012576](https://doi.org/10.1136/neurintsurg-2016-012576).
9. Melinosky C, Kincaid H, Claassen J, Parikh G, Badjatia N, Morris NA. The modified Fisher scale lacks interrater reliability. Neurocrit Care. 2021;35(1):72–78. [doi:10.1007/s12028-020-01142-8](https://doi.org/10.1007/s12028-020-01142-8). Read at <https://pubmed.ncbi.nlm.nih.gov/33200331/>.
10. Jiménez-Roldán L, Alén JF, Gómez PA, Lobato RD, Ramos A, Munarriz PM, Lagares A. Volumetric analysis of subarachnoid hemorrhage: assessment of the reliability of two computerized methods and their comparison with other radiographic scales. J Neurosurg. 2013;118(1):84–93. [doi:10.3171/2012.8.JNS12100](https://doi.org/10.3171/2012.8.JNS12100).
11. van der Steen WE, Leemans EL, van den Berg R, Roos YBWEM, Marquering HA, Verbaan D, Majoie CBLM. Radiological scales predicting delayed cerebral ischemia in subarachnoid hemorrhage: systematic review and meta-analysis. Neuroradiology. 2019;61(3):247–256. [doi:10.1007/s00234-019-02161-9](https://doi.org/10.1007/s00234-019-02161-9).
12. Ko SB, Choi HA, Carpenter AM, Helbok R, Schmidt JM, Badjatia N, Claassen J, Connolly ES, Mayer SA, Lee K. Quantitative analysis of hemorrhage volume for predicting delayed cerebral ischemia after subarachnoid hemorrhage. Stroke. 2011;42(3):669–674. [doi:10.1161/STROKEAHA.110.600775](https://doi.org/10.1161/STROKEAHA.110.600775).
13. Kole MJ, Shea P, Albrecht JS, Cannarsa GJ, Wessell AP, Miller TR, Jindal G, Gandhi D, Aldrich EF, Simard JM. Utility of the Hijdra sum score in predicting risk of aneurysm in patients with subarachnoid hemorrhage: a single-center experience with 550 patients. Neurosurgery. 2020;86(6):783–791. [doi:10.1093/neuros/nyz346](https://doi.org/10.1093/neuros/nyz346). Read at <https://pmc.ncbi.nlm.nih.gov/articles/PMC7225009/> (method description and figure legend reproduced from [1]).
14. Boers AM, Zijlstra IA, Gathier CS, van den Berg R, Slump CH, Marquering HA, Majoie CB. Automatic quantification of subarachnoid hemorrhage on noncontrast CT. AJNR Am J Neuroradiol. 2014;35(12):2279–2286. [doi:10.3174/ajnr.A4042](https://doi.org/10.3174/ajnr.A4042).
15. Zijlstra IA, Gathier CS, Boers AM, Marquering HA, Slooter AJ, Velthuis BK, Coert BA, Verbaan D, van den Berg R, Rinkel GJ, Majoie CB. Association of automatically quantified total blood volume after aneurysmal subarachnoid hemorrhage with delayed cerebral ischemia. AJNR Am J Neuroradiol. 2016;37(9):1588–1593. [doi:10.3174/ajnr.A4771](https://doi.org/10.3174/ajnr.A4771).
16. Barros RS, van der Steen WE, Boers AMM, Zijlstra I, van den Berg R, El Youssoufi W, Urwald A, Verbaan D, Vandertop P, Majoie C, Olabarriaga SD, Marquering HA. Automated segmentation of subarachnoid hemorrhages with convolutional neural networks. Inform Med Unlocked. 2020;19:100321. [doi:10.1016/j.imu.2020.100321](https://doi.org/10.1016/j.imu.2020.100321).
17. Thanellas A, Peura H, Lavinto M, Ruokola T, Vieli M, Staartjes VE, Winklhofer S, Serra C, Regli L, Korja M. Development and external validation of a deep learning algorithm to identify and localize subarachnoid hemorrhage on CT scans. Neurology. 2023;100(12):e1257–e1266. [doi:10.1212/WNL.0000000000201710](https://doi.org/10.1212/WNL.0000000000201710).
18. Thanellas A. segment-ncct-sah (software repository, GPL-3.0). <https://github.com/athanell/segment-ncct-sah>.
19. van der Steen WE, Zijlstra IA, Verbaan D, Boers AMM, Gathier CS, van den Berg R, Rinkel GJE, Coert BA, Roos YBWEM, Majoie CBLM, Marquering HA. Association of quantified location-specific blood volumes with delayed cerebral ischemia after aneurysmal subarachnoid hemorrhage. AJNR Am J Neuroradiol. 2018;39(6):1059–1064. [doi:10.3174/ajnr.A5626](https://doi.org/10.3174/ajnr.A5626).
20. Yuan JY, Chen Y, Jayaraman K, Kumar A, Zlepper Z, Allen ML, Athiraman U, Osbun J, Zipfel G, Dhar R. Automated quantification of compartmental blood volumes enables prediction of delayed cerebral ischemia and outcomes after aneurysmal subarachnoid hemorrhage. World Neurosurg. 2023;170:e214–e222. [doi:10.1016/j.wneu.2022.10.105](https://doi.org/10.1016/j.wneu.2022.10.105). Read at <https://pmc.ncbi.nlm.nih.gov/articles/PMC10995956/>.
21. García-García S, Cepeda S, Arrese I, Sarabia R. A fully automated pipeline using Swin transformers for deep learning-based blood segmentation on head computed tomography scans after aneurysmal subarachnoid hemorrhage. World Neurosurg. 2024;190:e762–e773. [doi:10.1016/j.wneu.2024.07.216](https://doi.org/10.1016/j.wneu.2024.07.216). Read at <https://arxiv.org/abs/2312.17553>.
22. García-García S, Cepeda S, Müller D, Mosteiro A, Torné R, Agudo S, de la Torre N, Arrese I, Sarabia R. Mortality prediction of patients with subarachnoid hemorrhage using a deep learning model based on an initial brain CT scan. Brain Sci. 2024;14(1):10. [doi:10.3390/brainsci14010010](https://doi.org/10.3390/brainsci14010010).
23. Subarachnoid_Hemorrhage_segmentation_and_mortality_prediction (software repository, Academic Non-Commercial Source Code Licence). <https://github.com/smcch/Subarachnoid_Hemorrhage_segmentation_and_mortality_prediction>.
24. Kiewitz J, Aydin OU, Hilbert A, Gultom M, Nouri A, Khalil AA, Vajkoczy P, Tanioka S, Ishida F, Dengler NF, Frey D. Deep learning-based multiclass segmentation in aneurysmal subarachnoid hemorrhage. Front Neurol. 2024;15:1490216. [doi:10.3389/fneur.2024.1490216](https://doi.org/10.3389/fneur.2024.1490216).
25. Charité Lab for Artificial Intelligence in Medicine (CLAIM). Models for deep learning-based multiclass segmentation in aneurysmal subarachnoid hemorrhage. Zenodo; 2024. CC BY-NC 4.0. [doi:10.5281/zenodo.12579491](https://doi.org/10.5281/zenodo.12579491). Code: <https://github.com/claim-berlin/aSAH-multiclass-segmentation>.
26. Simeone P, Corrias T, Bruder N, Boussen S, Cardoso D, Alonzo A, Reyre A, Brunel H, Girard N, Graillon T, Dufour H, Couret D, Velly L. Contribution of an automatic algorithm for quantifying the volume of aneurysmal subarachnoid hemorrhage to the evaluation of the risk of occurrence of delayed cerebral ischemia: a cohort study. Neurocrit Care. 2025;42(2):363–373. [doi:10.1007/s12028-024-02135-7](https://doi.org/10.1007/s12028-024-02135-7). Abstract only, read at <https://pubmed.ncbi.nlm.nih.gov/39379750/>.
27. Urbanos G, Castaño-León AM, Maldonado-Luna M, Baciu A, García-Posadas G, Tosi L, Loynaz CE, Sanz C, Juárez E, Lagares A. Deep learning-based segmentation of aneurysmal subarachnoid hemorrhage: toward accurate and scalable prognostic imaging. J Clin Neurosci. 2026;149:111993. [doi:10.1016/j.jocn.2026.111993](https://doi.org/10.1016/j.jocn.2026.111993). Abstract only, read at <https://pubmed.ncbi.nlm.nih.gov/41871480/>.
28. Li T, Liu Y, Li R, et al. A comparative analysis of deep learning-based quantitative hemorrhagic CT parameters versus traditional semiquantitative CT scores for predicting delayed cerebral ischemia in aneurysmal subarachnoid hemorrhage: a multicenter cohort study. Int J Surg. 2026 (March issue). <https://journals.lww.com/01279778-202603000-00087>. DOI, volume and pages not verified.
29. Wirtz M, Salman S, Wei Y, Patel VN, Sharma R, Gupta V, Gu Q, Dherin B, Reddy S, Tawk RG, Erickson BJ, Freeman WD. SAHVAI-3D and 4D: automated AI volumetric measurement of subarachnoid hemorrhage on noncontrast head CT. Stroke Vasc Interv Neurol. 2025;5(3):e001620. [doi:10.1161/SVIN.124.001620](https://doi.org/10.1161/SVIN.124.001620).
30. Cepeda S, García-García S. Non-contrast CT scans dataset for subarachnoid hemorrhage: bleeding segmentation. Zenodo; 2023. CC BY 4.0. [doi:10.5281/zenodo.8228847](https://doi.org/10.5281/zenodo.8228847).
31. Cepeda S, Estaban-Sinovas O, Arrese I, Sarabia R. CEREBLEED: automated quantification and severity scoring of intracranial hemorrhage on non-contrast CT. medRxiv; 2025 (preprint, not peer reviewed). [doi:10.1101/2025.06.13.25329546](https://doi.org/10.1101/2025.06.13.25329546).
32. Föttinger F, Sharma R, Salman SD, Weston AD, Erickson BJ, Huynh T, Tawk RG, Freeman WD. The ABCs of subarachnoid hemorrhage blood volume measurement: a simplified quantitative method predicts outcomes and delayed cerebral ischemia. J Am Heart Assoc. 2024;13(20):e032195. [doi:10.1161/JAHA.123.032195](https://doi.org/10.1161/JAHA.123.032195). Abstract only, read at <https://pubmed.ncbi.nlm.nih.gov/39392139/>.
33. Wu B, Xie Y, Zhang Z, Ge J, Yaxley K, Bahadir S, Wu Q, Liu Y, To MS. BHSD: a 3D multi-class brain hemorrhage segmentation dataset. In: Machine Learning in Medical Imaging (MLMI 2023). Lecture Notes in Computer Science, vol 14348. Springer; 2024:147–156. [doi:10.1007/978-3-031-45673-2_15](https://doi.org/10.1007/978-3-031-45673-2_15). Read at <https://arxiv.org/abs/2308.11298>. Data: <https://github.com/White65534/BHSD>, <https://huggingface.co/datasets/Wendy-Fly/BHSD>.
34. Chilamkurthy S, Ghosh R, Tanamala S, Biviji M, Campeau NG, Venugopal VK, Mahajan V, Rao P, Warier P. Deep learning algorithms for detection of critical findings in head CT scans: a retrospective study. Lancet. 2018;392(10162):2388–2396. [doi:10.1016/S0140-6736(18)31645-3](https://doi.org/10.1016/S0140-6736(18)31645-3).
35. Spahr A, Ståhle J, Wang C, Kaijser M. Label-efficient deep semantic segmentation of intracranial hemorrhages in CT-scans. Front Neuroimaging. 2023;2:1157565. [doi:10.3389/fnimg.2023.1157565](https://doi.org/10.3389/fnimg.2023.1157565).
36. Spahr A, Ståhle J, Wang C, Kaijser M. Seg-CQ500. Zenodo; 2023. CC BY 4.0. [doi:10.5281/zenodo.8063221](https://doi.org/10.5281/zenodo.8063221).
37. Flanders AE, Prevedello LM, Shih G, et al. Construction of a machine learning dataset through collaboration: the RSNA 2019 Brain CT Hemorrhage Challenge. Radiol Artif Intell. 2020;2(3):e190211. [doi:10.1148/ryai.2020190211](https://doi.org/10.1148/ryai.2020190211). Read at <https://pmc.ncbi.nlm.nih.gov/articles/PMC8082297/>.
38. Li X, Luo G, Wang K, et al. The state-of-the-art 3D anisotropic intracranial hemorrhage segmentation on non-contrast head CT: the INSTANCE challenge. arXiv:2301.03281; 2023. <https://arxiv.org/abs/2301.03281>. Terms: <https://instance.grand-challenge.org/Participation/>.
39. Hssayeni MD, Croock MS, Salman AD, Al-khafaji HF, Yahya ZA, Ghoraani B. Intracranial hemorrhage segmentation using a deep convolutional model. Data. 2020;5(1):14. [doi:10.3390/data5010014](https://doi.org/10.3390/data5010014).
40. Hssayeni M. Computed tomography images for intracranial hemorrhage detection and segmentation (version 1.3.1). PhysioNet; 2020. [doi:10.13026/4nae-zg36](https://doi.org/10.13026/4nae-zg36). Licence read at <https://physionet.org/content/ct-ich/1.3.1/>.
41. Monteiro M, Newcombe VFJ, Mathieu F, Adatia K, Kamnitsas K, Ferrante E, Das T, Whitehouse D, Rueckert D, Menon DK, Glocker B. Multiclass semantic segmentation and quantification of traumatic brain injury lesions on head CT using deep learning: an algorithm development and multicentre validation study. Lancet Digit Health. 2020;2(6):e314–e322. [doi:10.1016/S2589-7500(20)30085-6](https://doi.org/10.1016/S2589-7500(20)30085-6). Code: <https://github.com/biomedia-mira/blast-ct>.
42. Piçarra C, Winzeck S, Monteiro M, Mathieu F, Newcombe VFJ, Menon DK, Glocker B. Automatic localisation and per-region quantification of traumatic brain injury on head CT using atlas mapping. Eur J Radiol Open. 2023;10:100491. [doi:10.1016/j.ejro.2023.100491](https://doi.org/10.1016/j.ejro.2023.100491).
43. Sharrock MF, Mould WA, Ali H, Hildreth M, Awad IA, Hanley DF, Muschelli J. 3D deep neural network segmentation of intracerebral hemorrhage: development and validation for clinical trials. Neuroinformatics. 2021;19(3):403–415. [doi:10.1007/s12021-020-09493-5](https://doi.org/10.1007/s12021-020-09493-5). Code: <https://github.com/msharrock/deepbleed>.
44. Muschelli J. A publicly available, high resolution, unbiased CT brain template. In: Information Processing and Management of Uncertainty in Knowledge-Based Systems (IPMU 2020). Communications in Computer and Information Science, vol 1239. Springer; 2020:358–366. [doi:10.1007/978-3-030-50153-2_27](https://doi.org/10.1007/978-3-030-50153-2_27). Read at <https://pmc.ncbi.nlm.nih.gov/articles/PMC7274757/>. Template: <https://github.com/muschellij2/high_res_ct_template>.
45. Isensee F, Jaeger PF, Kohl SAA, Petersen J, Maier-Hein KH. nnU-Net: a self-configuring method for deep learning-based biomedical image segmentation. Nat Methods. 2021;18(2):203–211. [doi:10.1038/s41592-020-01008-z](https://doi.org/10.1038/s41592-020-01008-z). Code: <https://github.com/MIC-DKFZ/nnUNet>.
46. Liu Q, MacIntosh BJ, Schellhorn T, Skogen K, Emblem KE, Bjørnerud A. Voxels intersecting along orthogonal levels attention U-Net for intracerebral haemorrhage segmentation in head CT. In: 2023 IEEE 20th International Symposium on Biomedical Imaging (ISBI); 2023. [doi:10.1109/ISBI53787.2023.10230843](https://doi.org/10.1109/ISBI53787.2023.10230843). Read at <https://arxiv.org/abs/2208.06313>. Code: <https://github.com/samleoqh/Viola-Unet>.
47. Wasserthal J, Breit HC, Meyer MT, Pradella M, Hinck D, Sauter AW, Heye T, Boll DT, Cyriac J, Yang S, Bach M, Segeroth M. TotalSegmentator: robust segmentation of 104 anatomic structures in CT images. Radiol Artif Intell. 2023;5(5):e230024. [doi:10.1148/ryai.230024](https://doi.org/10.1148/ryai.230024). Code and task list: <https://github.com/wasserth/TotalSegmentator>.
48. Fedorov A, Beichel R, Kalpathy-Cramer J, et al. 3D Slicer as an image computing platform for the Quantitative Imaging Network. Magn Reson Imaging. 2012;30(9):1323–1341. [doi:10.1016/j.mri.2012.05.001](https://doi.org/10.1016/j.mri.2012.05.001).
49. Yushkevich PA, Piven J, Hazlett HC, Smith RG, Ho S, Gee JC, Gerig G. User-guided 3D active contour segmentation of anatomical structures: significantly improved efficiency and reliability. NeuroImage. 2006;31(3):1116–1128. [doi:10.1016/j.neuroimage.2006.01.015](https://doi.org/10.1016/j.neuroimage.2006.01.015).
50. Diaz-Pinto A, Alle S, Nath V, et al. MONAI Label: a framework for AI-assisted interactive labeling of 3D medical images. Med Image Anal. 2024;95:103207. [doi:10.1016/j.media.2024.103207](https://doi.org/10.1016/j.media.2024.103207).
51. Jenkinson M, Beckmann CF, Behrens TEJ, Woolrich MW, Smith SM. FSL. NeuroImage. 2012;62(2):782–790. [doi:10.1016/j.neuroimage.2011.09.015](https://doi.org/10.1016/j.neuroimage.2011.09.015).
52. Fischl B. FreeSurfer. NeuroImage. 2012;62(2):774–781. [doi:10.1016/j.neuroimage.2012.01.021](https://doi.org/10.1016/j.neuroimage.2012.01.021).
53. Bachu A, Rajesh R, Germanwala AV. CorridorKit: open-source software for geometric comparison of skull base surgical corridors. bioRxiv; 2026 (preprint, not peer reviewed). [doi:10.64898/2026.11.13.766552](https://doi.org/10.64898/2026.11.13.766552).

## 9. Verification notes

**Method.** Each source was located by web search on 3 December 2026 and its
bibliographic record was confirmed against the Crossref, Zenodo, arXiv,
PhysioNet or GitHub record. Statements about content come from the abstract
or the open full text. Repository licences were read from the GitHub API and
the README or licence file of the default branch on the same day. No dataset,
model or installer was downloaded.

**Search for automated Hijdra scoring.** Queries included "automated Hijdra
score", "automatic Hijdra sum score deep learning", "Hijdra automated scoring
cisterns segmentation", "cisternal blood quantification deep learning",
"regional subarachnoid blood volume atlas" and "automated modified Fisher
grading deep learning". They returned the work in section 3 and no method that
outputs per-cistern Hijdra grades. This was a general web search, not a
systematic review of bibliographic databases.

**Not verified, and therefore limited or omitted.**

- The exact wording of the 0 to 3 grade definitions in [1]. The full text was
  not read, so the definitions are not quoted here; the site list and the 0 to
  3 grading are taken from the description and figure legend in [13].
- The millimetre cut-offs of the BNI grades [5], seen only in secondary
  sources.
- The CQ500 licence text on its original host, which is offline. The licence
  is reported from Internet Archive copies of that host (2023-12-06 and
  2024-11-12), not from live terms.
- Code or model availability for [14], [16], [20], [26], [27], [28], [29] and
  [31] beyond what the articles state.
- An automated modified Fisher grading network that appeared in one search
  result without a traceable citation; it is not cited.
- The content of the MONAI Label, FSL and FreeSurfer papers [50–52].
- Full text of [26], [27] and [32]; the DOI, volume and pages of [28].
- The full RSNA 2019 licence text; the article [37] says only that the dataset
  was released under a non-commercial licence.
- A public web service for the method in [17], mentioned in secondary
  descriptions, which could not be traced to the article text.
- The weight files of [18], the standalone applications of [46] and the
  Docker image of [43], none of which were downloaded.
- The current INSTANCE data access route beyond the participation page quoted
  in section 4.1.
