"""Build a review-pending Hijdra atlas from the licensed Muschelli CT scaffold.

The source template does not publish Hijdra regions. This deterministic builder
uses its CSF and named anatomical labels to create search compartments for
registration/refinement. The result is not anatomically validated until a
qualified reviewer approves the generated overlay.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil

import nibabel as nib
import numpy as np
from scipy.ndimage import binary_dilation, distance_transform_edt


SOURCE_HASHES = {
    "template_2mm.nii.gz": "6fe77e2396d112bc1408fae4f5b2a9dd3e345841652dfbbd09abb50cd2202fbc",
    "csf_2mm.nii.gz": "53f7ec41269f351b41933d140e24f244e882bc284b649ada9bfbae31e5af3151",
    "lateral_ventricles_2mm.nii.gz": "34b1fb1a068e024eddd59d0bc4a66e32b426211d6458cf1d641ae618281afdda",
    "structures_2mm.nii.gz": "fe8bf46fa926e0ce5337c4ef8810f2bdcdde04507a168250d2e4cc4394520cea",
    "structure_labels.csv": "864231bd5da889950e35865386dc83f2552ba9884c8cb16afc86e3d7281b959d",
}

REGION_NAMES = {
    1: "interhemispheric_fissure",
    2: "left_lateral_sylvian_fissure",
    3: "right_lateral_sylvian_fissure",
    4: "left_basal_sylvian_fissure",
    5: "right_basal_sylvian_fissure",
    6: "left_suprasellar_cistern",
    7: "right_suprasellar_cistern",
    8: "left_ambient_cistern",
    9: "right_ambient_cistern",
    10: "quadrigeminal_cistern",
    11: "left_lateral_ventricle",
    12: "right_lateral_ventricle",
    13: "third_ventricle",
    14: "fourth_ventricle",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load(path: Path) -> tuple[nib.Nifti1Image, np.ndarray]:
    image = nib.load(str(path))
    return image, np.asarray(image.dataobj)


def _near(mask: np.ndarray, spacing: np.ndarray, distance_mm: float) -> np.ndarray:
    return distance_transform_edt(~mask, sampling=spacing) <= distance_mm


def build(source: Path, destination: Path) -> dict[str, object]:
    for name, expected in SOURCE_HASHES.items():
        actual = sha256(source / name)
        if actual != expected:
            raise ValueError(f"source checksum mismatch for {name}: {actual}")

    template, _ = _load(source / "template_2mm.nii.gz")
    _, csf_data = _load(source / "csf_2mm.nii.gz")
    _, structures_data = _load(source / "structures_2mm.nii.gz")
    structures = structures_data.astype(np.int16)
    csf = csf_data > 0
    spacing = np.linalg.norm(template.affine[:3, :3], axis=0)

    with (source / "structure_labels.csv").open(newline="", encoding="utf-8") as stream:
        names = {row["name"]: int(row["index"]) for row in csv.DictReader(stream)}

    def labels(*items: str) -> np.ndarray:
        return np.isin(structures, [names[item] for item in items])

    right = labels(
        "Right Cerebral White Matter", "Right Lateral Ventricle",
        "Right Thalamus Proper", "Right Caudate",
    )
    left = labels(
        "Left Cerebral White Matter", "Left Lateral Ventricle",
        "Left Thalamus Proper", "Left Caudate",
    )
    right_center = np.argwhere(right).mean(axis=0)
    left_center = np.argwhere(left).mean(axis=0)
    x_axis = int(np.argmax(np.abs(left_center - right_center)))
    midline = float((left_center[x_axis] + right_center[x_axis]) / 2)
    grid = np.indices(csf.shape)
    left_half = (
        grid[x_axis] >= midline if left_center[x_axis] >= right_center[x_axis]
        else grid[x_axis] <= midline
    )
    right_half = ~left_half

    seeds: dict[int, np.ndarray] = {
        1: csf & (np.abs(grid[x_axis] - midline) * spacing[x_axis] <= 5)
           & _near(labels("Right ACgG anterior cingulate gyrus",
                          "Left ACgG anterior cingulate gyrus"), spacing, 12),
        2: csf & left_half & _near(labels("Left AIns anterior insula", "Left PIns posterior insula",
                                          "Left CO central operculum",
                                          "Left FO frontal operculum"), spacing, 10),
        3: csf & right_half & _near(labels("Right AIns anterior insula",
                                          "Right PIns posterior insula",
                                          "Right CO central operculum",
                                          "Right FO frontal operculum"), spacing, 10),
        4: csf & left_half & _near(labels("Left TMP temporal pole", "Left PP planum polare"), spacing, 9),
        5: csf & right_half & _near(labels("Right TMP temporal pole", "Right PP planum polare"), spacing, 9),
        6: csf & left_half & _near(labels("Optic Chiasm", "Left Basal Forebrain"), spacing, 12),
        7: csf & right_half & _near(labels("Optic Chiasm", "Right Basal Forebrain"), spacing, 12),
        8: csf & left_half & _near(labels("Brain Stem", "Left PHG parahippocampal gyrus"), spacing, 10),
        9: csf & right_half & _near(labels("Brain Stem", "Right PHG parahippocampal gyrus"), spacing, 10),
    }
    brainstem = labels("Brain Stem")
    brainstem_points = np.argwhere(brainstem)
    posterior_axis = 1
    posterior_limit = np.percentile(brainstem_points[:, posterior_axis], 35)
    seeds[10] = (
        csf
        & _near(brainstem, spacing, 12)
        & (grid[posterior_axis] <= posterior_limit)
        & (np.abs(grid[x_axis] - midline) * spacing[x_axis] <= 14)
    )

    ventricular = {
        11: labels("Left Lateral Ventricle", "Left Inf Lat Vent"),
        12: labels("Right Lateral Ventricle", "Right Inf Lat Vent"),
        13: labels("3rd Ventricle"),
        14: labels("4th Ventricle"),
    }

    output = np.zeros(csf.shape, dtype=np.uint8)
    # Central/small structures own overlap before broad fissural territories.
    for region_id in (13, 14, 6, 7, 8, 9, 10, 4, 5, 1, 11, 12, 2, 3):
        region = ventricular.get(region_id, seeds.get(region_id))
        if region is None or not np.any(region):
            raise ValueError(f"derived region is empty: {REGION_NAMES[region_id]}")
        region = binary_dilation(region, iterations=1) if region_id <= 10 else region
        output[(output == 0) & region] = region_id

    destination.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source / "template_2mm.nii.gz", destination / "template_2mm.nii.gz")
    atlas_path = destination / "hijdra_regions_2mm.nii.gz"
    nib.save(nib.Nifti1Image(output, template.affine, template.header), str(atlas_path))
    counts = {REGION_NAMES[index]: int(np.count_nonzero(output == index)) for index in REGION_NAMES}
    manifest = {
        "schema_version": 1,
        "id": "autohijdra-muschelli-derived-v1",
        "status": "project-derived-qualified-review-pending",
        "license": "CC-BY-NC-SA-4.0",
        "source": "https://github.com/muschellij2/high_res_ct_template",
        "source_hashes": SOURCE_HASHES,
        "atlas": {"path": atlas_path.name, "sha256": sha256(atlas_path)},
        "regions": counts,
        "limitations": [
            "The source publishes structural and CSF labels, not Hijdra labels.",
            "Cisternal/fissural regions are deterministic search compartments derived by AutoHijdra.",
            "Qualified anatomical review is required before an anatomical-accuracy claim.",
        ],
    }
    (destination / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.destination), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
