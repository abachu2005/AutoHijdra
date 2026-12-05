import csv

import nibabel as nib
import numpy as np
import pytest

from autohijdra.domain import Region
from research.tools import build_hijdra_atlas as builder


@pytest.fixture
def synthetic_scaffold(tmp_path, monkeypatch):
    """Named geometric seeds test the builder, not a downloaded human atlas."""
    source = tmp_path / "synthetic-source"
    source.mkdir()
    shape = (80, 80, 48)
    affine = np.diag([4.0, 4.0, 4.0, 1.0])
    structures = np.zeros(shape, dtype=np.int16)
    csf = np.zeros(shape, dtype=np.uint8)
    groups = [
        ((20, 40, 35), ["Left Cerebral White Matter", "Left Lateral Ventricle",
                        "Left Thalamus Proper", "Left Caudate", "Left Inf Lat Vent"]),
        ((60, 40, 35), ["Right Cerebral White Matter", "Right Lateral Ventricle",
                        "Right Thalamus Proper", "Right Caudate", "Right Inf Lat Vent"]),
        ((40, 60, 30), ["Right ACgG anterior cingulate gyrus",
                        "Left ACgG anterior cingulate gyrus"]),
        ((20, 60, 40), ["Left AIns anterior insula", "Left PIns posterior insula",
                        "Left CO central operculum", "Left FO frontal operculum"]),
        ((60, 60, 40), ["Right AIns anterior insula", "Right PIns posterior insula",
                        "Right CO central operculum", "Right FO frontal operculum"]),
        ((20, 60, 20), ["Left TMP temporal pole", "Left PP planum polare"]),
        ((60, 60, 20), ["Right TMP temporal pole", "Right PP planum polare"]),
        ((20, 40, 20), ["Left Basal Forebrain"]),
        ((60, 40, 20), ["Right Basal Forebrain"]),
        ((40, 40, 20), ["Optic Chiasm"]),
        ((20, 20, 20), ["Left PHG parahippocampal gyrus"]),
        ((60, 20, 20), ["Right PHG parahippocampal gyrus"]),
        ((40, 20, 20), ["Brain Stem"]),
        ((40, 40, 35), ["3rd Ventricle"]),
        ((40, 20, 10), ["4th Ventricle"]),
    ]
    rows = []
    for center, names in groups:
        for offset, name in enumerate(names):
            index = len(rows) + 1
            point = (center[0], center[1] + offset, center[2])
            structures[point] = index
            rows.append({"index": index, "name": name})
        csf[center] = 1
    # Posterior CSF is within 12 mm of the brainstem but outside the 10 mm
    # ambient seeds, keeping the quadrigeminal compartment independently owned.
    csf[40, 17, 20] = 1
    with (source / "structure_labels.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("index", "name"))
        writer.writeheader()
        writer.writerows(rows)
    template = np.indices(shape, dtype=np.float32).sum(axis=0)
    for name, data in {
        "template_2mm.nii.gz": template,
        "csf_2mm.nii.gz": csf,
        "structures_2mm.nii.gz": structures,
        "lateral_ventricles_2mm.nii.gz": np.isin(
            structures, [row["index"] for row in rows if "Lateral Ventricle" in row["name"]]
        ).astype(np.uint8),
    }.items():
        nib.save(nib.Nifti1Image(data, affine), source / name)
    # Rebind only the fixture's source identity; production checksum validation
    # remains active and is separately tested against a corrupted input.
    monkeypatch.setattr(builder, "SOURCE_HASHES", {
        name: builder.sha256(source / name) for name in builder.SOURCE_HASHES
    })
    return source


def test_builder_reproduces_all_fourteen_regions(synthetic_scaffold, tmp_path) -> None:
    destination = tmp_path / "derived"
    manifest = builder.build(synthetic_scaffold, destination)
    labels = np.asarray(
        nib.load(str(destination / "hijdra_regions_2mm.nii.gz")).dataobj
    )
    assert set(np.unique(labels)) == set(range(15))
    assert set(manifest["regions"]) == {region.value for region in Region}
    assert all(count > 0 for count in manifest["regions"].values())
    assert manifest["status"] == "project-derived-qualified-review-pending"
    assert manifest["atlas"]["sha256"] == builder.sha256(
        destination / "hijdra_regions_2mm.nii.gz")
    repeat = tmp_path / "repeat"
    assert builder.build(synthetic_scaffold, repeat) == manifest
    assert (repeat / "hijdra_regions_2mm.nii.gz").read_bytes() == (
        destination / "hijdra_regions_2mm.nii.gz").read_bytes()


def test_builder_rejects_changed_source(synthetic_scaffold, tmp_path):
    (synthetic_scaffold / "structure_labels.csv").write_text("corrupted")
    destination = tmp_path / "derived"
    with pytest.raises(ValueError, match="source checksum mismatch"):
        builder.build(synthetic_scaffold, destination)
    assert not destination.exists()


# --- `autohijdra atlas build`: the same builder for wheel and installer users ---


def test_packaged_builder_pins_match_the_atlas_manifest():
    import json
    from pathlib import Path

    from autohijdra.application import atlas_builder as packaged

    manifest = json.loads(
        (Path(__file__).resolve().parents[2] / "resources/atlases/manifest.json").read_text())
    by_id = {item["id"]: item for item in manifest["atlases"]}
    upstream = by_id["muschelli-high-resolution-ct-template"]
    assert upstream["source_revision"] == packaged.SOURCE_REVISION
    assert upstream["source"] == packaged.SOURCE_REPOSITORY
    assert upstream["license"] == packaged.SOURCE_LICENSE
    assert upstream["files_used"] == {
        packaged.SOURCE_PATHS[name]: digest for name, digest in packaged.SOURCE_HASHES.items()}
    assert packaged.SOURCE_REVISION in packaged.SOURCE_DOWNLOAD_BASE
    derived = by_id["autohijdra-muschelli-derived-v1"]["expected_output_sha256"]
    assert {name: derived[name] for name in packaged.REFERENCE_OUTPUT_SHA256} == (
        packaged.REFERENCE_OUTPUT_SHA256)
    # The research tool is a wrapper around the packaged builder, not a copy.
    assert builder.SOURCE_REVISION == packaged.SOURCE_REVISION
    assert builder.REGION_NAMES == packaged.REGION_NAMES


def test_cli_builds_from_a_local_source_folder_and_from_a_download(
        synthetic_scaffold, tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from autohijdra.application import assets, atlas_builder as packaged
    from autohijdra.cli import app

    monkeypatch.setattr(packaged, "SOURCE_HASHES", dict(builder.SOURCE_HASHES))
    monkeypatch.delenv(assets.ATLAS_ENVIRONMENT_VARIABLE, raising=False)
    monkeypatch.setattr(assets, "default_atlas_directory", lambda: tmp_path / "home-atlas")
    runner = CliRunner()

    local = tmp_path / "from-source"
    result = runner.invoke(app, ["atlas", "build", "--accept-noncommercial-license",
                                 "--source", str(synthetic_scaffold), "--destination", str(local)])
    assert result.exit_code == 0, result.output
    assert f"Atlas written to {local}" in result.output
    # A synthetic scaffold is a valid atlas but not the documented build.
    assert "differs from the reference build" in result.output
    assert sorted(path.name for path in local.iterdir()) == [
        "hijdra_regions_2mm.nii.gz", "manifest.json", "template_2mm.nii.gz"]
    assert assets.inspect_atlas(local)["valid"]

    # The download path, against a local copy laid out like the upstream repository.
    upstream = tmp_path / "upstream"
    for name, relative in packaged.SOURCE_PATHS.items():
        target = upstream / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((synthetic_scaffold / name).read_bytes())
    result = runner.invoke(app, ["atlas", "build", "--accept-noncommercial-license",
                                 "--download-base", upstream.as_uri()])
    assert result.exit_code == 0, result.output
    fetched = tmp_path / "home-atlas"           # the default destination
    for name in ("hijdra_regions_2mm.nii.gz", "template_2mm.nii.gz"):
        assert (fetched / name).read_bytes() == (local / name).read_bytes()
    verified = runner.invoke(app, ["atlas", "verify"])
    assert verified.exit_code == 0 and "is valid" in verified.output

    # A tampered upstream file is refused and leaves no atlas behind.
    (upstream / packaged.SOURCE_PATHS["structure_labels.csv"]).write_text("tampered")
    refused = runner.invoke(app, ["atlas", "build", "--accept-noncommercial-license",
                                  "--download-base", upstream.as_uri(),
                                  "--destination", str(tmp_path / "tampered")])
    assert refused.exit_code == 1 and "SHA-256 mismatch" in refused.output
    assert not (tmp_path / "tampered").exists()
