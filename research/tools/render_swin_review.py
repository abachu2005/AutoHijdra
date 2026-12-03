"""Produce a fixed-case reference/prediction montage; not clinical review."""
from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import nibabel as nib
import numpy as np


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort", type=Path)
    parser.add_argument("replication", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    fig, axes = plt.subplots(3, 3, figsize=(10, 10), facecolor="#111827")
    for row, number in enumerate((1, 2, 3)):
        case_id = f"sah_rhuh_{number:03d}"
        image = nib.load(args.cohort / case_id / f"{case_id}_ct.nii.gz").get_fdata()
        reference = nib.load(args.cohort / case_id / f"{case_id}_seg.nii.gz").get_fdata() == 1
        predicted = nib.load(args.replication / case_id / "segmentation.nii.gz").get_fdata() == 1
        # This is an explicitly reference-selected display slice, never an
        # inference or case-selection input.
        z = int(np.argmax(reference.sum(axis=(0, 1))))
        lower, upper = np.percentile(image[image != 0], (1, 99))
        for column, (name, mask, color) in enumerate((
            ("CT", None, None), ("Reference", reference, "#22d3ee"),
            ("Swin prediction", predicted, "#fb923c"),
        )):
            axis = axes[row, column]
            axis.imshow(image[:, :, z].T, origin="lower", cmap="gray", vmin=lower, vmax=upper)
            if mask is not None:
                from matplotlib.colors import ListedColormap
                overlay = np.ma.masked_where(~mask[:, :, z].T, mask[:, :, z].T)
                axis.imshow(overlay, origin="lower", cmap=ListedColormap([color]), alpha=.65, vmin=0, vmax=1)
            axis.set_title(f"{case_id} · {name} · z={z}", color="white", fontsize=9)
            axis.axis("off")
    fig.suptitle(
        "Fixed cases 001–003 • technical replication, training overlap unknown\n"
        "One maximum-reference-burden axial slice per case; not a full-volume clinical review",
        color="white", fontsize=11,
    )
    fig.tight_layout(rect=(0, 0, 1, .94))
    fig.savefig(args.output, dpi=150, facecolor=fig.get_facecolor())
    plt.close(fig)


if __name__ == "__main__":
    main()
