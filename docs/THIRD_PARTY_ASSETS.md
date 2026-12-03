# Third-Party Assets

No third-party datasets, model weights, images, fonts, or other binary assets
are bundled in this repository.

Runtime Python dependencies remain subject to their respective licenses. Test
images are generated synthetically at test time and contain no patient data.

## Optional research assets

- Río Hortega SAH CT/mask dataset, [Zenodo 8228847](http[local-path]
  CC BY 4.0, verified from the record API on 2026-12-02. Expert bleeding masks
  do not supply fourteen regional Hijdra grades or verified subtype labels.
  The record explicitly says resampled, skull-stripped and intensity-normalized;
  do not label these images as raw clinical HU. No new archive download was made
  for this registry audit; existing private research assets are not bundled.
- [BHSD](http[local-path] 192 pixel-annotated volumes,
  official 96/96 train/test split and labels 0 background, 1 epidural,
  2 intraparenchymal, 3 intraventricular, 4 subarachnoid, 5 subdural.
  SAH/IVH component references may select labels 3/4, with source attribution.
  The official README says **NCND, no commercial use, do not modify BHSD for
  another dataset**; its `dataset.json` says `licence: AIML` and its Hugging Face
  card says MIT. These are conflicting metadata, not evidence of permissive
  relicensing. Retain restrictive noncommercial/no-derived-dataset handling;
  do not redistribute images, masks or modified datasets. A CC version is not
  guessed from the paper's license. The official WuBiao Hugging Face link
  resolves to Wendy-Fly; its API reports public/ungated. Only `label_192.zip`
  is registered for acquisition, not the 15 GB slice-labeled/unlabeled archive.
- [Seg-CQ500](http[local-path] Zenodo annotation record is
  CC BY 4.0. The underlying CQ500 images have separate rights: Qure's
  [source announcement](http[local-path]
  states CC-BY-NC-SA. The original image host returned HTTP 500; the original
  individual-content EULA and exact version have not been reverified.
  Combined image/mask use remains noncommercial, no redistribution pending
  full rights audit. The [source paper](http[local-path]
  describes 51 ICH-positive volumes with binary ICH references, not SAH-only
  masks. They cannot measure SAH-specific Dice, SAH/IVH agreement or healthy
  specificity. Archive contents and stored voxel IDs still require inspection.
- [INSTANCE2022](http[local-path] candidate inventory
  only, **automatic ingestion blocked**. The home page announces public access
  on 2026-09-11, but anonymous `/Dataset/` returned HTTP 403 on 2026-12-02.
  [Participation terms](http[local-path]
  still require a signed agreement, challenge-only use and no redistribution
  or other algorithm development. They literally state “CC BY-NC-ND 6.0”,
  which is not a recognized CC release; no corrected license is assumed.
  The [unsigned agreement](http[local-path]
  is 107,522 bytes, Git blob SHA1
  `e4098cdae79e93d23ea9a1614a4c9482289f5fd3`; metadata was inspected but PDF
  text was not decoded in this environment. No agreement was signed, account
  registration performed or authentication bypass attempted. Authorized human
  access and written clarification of evaluation rights are prerequisites.
- Hemorica is withdrawn and excluded from acquisition and evaluation.
- Charité multiclass aSAH nnU-Net code and checkpoints, Zenodo 12579491:
  CC BY-NC 4.0. Weights are never bundled or redistributed. Use is restricted
  to license-compatible noncommercial research.
- Muschelli high-resolution CT template: the inspected GitHub repository did
  not declare a license. It is not bundled, downloaded, or redistributed by
  AutoHijdra.

Dependency and asset licensing must be re-audited before public release.

## Technical ingest workflow

`resources/datasets.json` is the source-linked acquisition registry, verified
2026-12-02. Publication of software does not make the patient images, annotations
or third-party weights Apache-2.0. Attribution must include the dataset creators,
record DOI and cited source papers. No clinical accuracy claim follows from an
engineering or segmentation component benchmark; no manuscript is produced.

Run from the repository root using the project's Python environment:

```bash
python -m research.tools.public_dataset_ingest list
python -m research.tools.public_dataset_ingest download bhsd_pixel_192 label_192.zip [local-path] --noncommercial
python -m research.tools.public_dataset_ingest extract [local-path] [local-path]
python -m research.tools.public_dataset_ingest inventory [local-path] [local-path]
python -m research.tools.public_dataset_ingest audit bhsd_pixel_192 [local-path] [local-path] [local-path] --noncommercial
```

Downloads are opt-in, HTTPS-only and streamed with a byte budget, exact registered
size and source checksum checks. A local observed SHA256 is always frozen in a
receipt and explicitly distinguished from upstream authenticity. Missing upstream
checksums require `--freeze-observed`; an observed hash is reproducibility evidence,
not source authentication. Existing destinations/manifests are not overwritten.
ZIP/TAR extraction rejects traversal, links, devices, encryption, duplicate/case
collisions and excessive expanded size before writing. **RAR is unsupported and
fails closed**: Río Hortega requires a separately audited extraction sandbox.
No external unchecked `unrar`, preprocessing, suffix correction or resampling
is automatically executed.

The case map is an object with `cases` and optional `selection`. Each case requires
`case_id`, `patient_id`, `patient_id_source`, `split`, `split_source`, a root-relative
`image`, and optional root-relative `reference`. Paths must identify original
images and independently held references, not mask-derived inputs. Patient IDs
must be sourced rather than silently replaced with scan IDs. For BHSD the first
`ID_<hex>` token is a candidate patient key; preserve both ID tokens as case ID
and confirm its meaning against RSNA/source metadata. The inspected official split
has zero overlap of first-ID tokens, but this does not establish independence
from a particular model's training data.

Selection accepts only `case_ids`, `splits` and a positive `limit`, sorted by case
ID. It never selects on reference foreground/subtype presence. Repeated patients
across splits, duplicate images/case IDs, and references used as images are
rejected before selection. Missing patient/source metadata blocks cohort export.
The audit records every file's relative path, bytes and SHA256, image orientation,
spacing, affine, qform/sform agreement, finite intensity range, label IDs and exact
image/reference geometry. Intensity ranges cannot prove HU semantics; registry
domains remain unverified unless source documentation establishes them.

Outputs are `audit.json`, **image-only** `inference_manifest.json`, and separate
`evaluation_references.json`. Do not pass the reference file to inference. Masks
may only be joined by case ID after predictions are frozen for evaluation under a
compatible target contract. The existing `benchmark_contracts` accepts SAH_IVH
only: Seg-CQ500/INSTANCE all-ICH references must remain incompatible. Río Hortega's
unverified labels must not be implicitly promoted to SAH_IVH. Model training
overlap remains unknown until separately audited.

## Frozen file metadata for later authorized download

- Río Hortega: `subarachnoid_hemorrhage_rhuh.rar`, 648,502,298 bytes;
  upstream MD5 `a67bf358ebb326f156071864c318ab42`;
  http[local-path]
- BHSD pixel annotations: `label_192.zip`, 1,446,135,083 bytes;
  upstream Git LFS SHA256
  `582bf184af993541a4958a4d209a6a44e3bbe702a5daefaf9fb1733a4e7a6e39`;
  http[local-path]
- Seg-CQ500: `Seg-CQ500.zip`, 2,459,717,672 bytes;
  upstream MD5 `e48ec9d89a42a859dcf0719498631ae6`;
  http[local-path]
- INSTANCE: no verified file URL, byte count or checksum; only the blocked dataset
  page and agreement metadata are registered. Do not guess a mirror.
