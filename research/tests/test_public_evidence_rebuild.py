"""Public-only closure rebuild tests: no cache, network, pixels or weights."""
import json
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest

from research.tools import build_technical_evidence as evidence
from research.tools import rebuild_public_evidence as rebuild

ROOT = Path(__file__).resolve().parents[2]
CLOSURE = ROOT / rebuild.DIRECTORY


def assert_rebuilt_values(actual, expected, path="root"):
    """Allow only last-bit numerical variation across NumPy/platform versions."""
    if isinstance(expected, dict):
        assert isinstance(actual, dict) and actual.keys() == expected.keys(), path
        for key in expected:
            assert_rebuilt_values(actual[key], expected[key], f"{path}.{key}")
    elif isinstance(expected, list):
        assert isinstance(actual, list) and len(actual) == len(expected), path
        for index, value in enumerate(expected):
            assert_rebuilt_values(actual[index], value, f"{path}[{index}]")
    elif isinstance(expected, float):
        assert actual == pytest.approx(expected, rel=1e-12, abs=1e-12), path
    else:
        assert type(actual) is type(expected) and actual == expected, path


def test_public_inputs_rebuild_every_frozen_number_and_decision():
    origins = rebuild.read_json(CLOSURE / "provenance.json")
    result = rebuild.rebuild(rebuild.read_json(CLOSURE / "inputs.json"), origins)
    for key in ("summary", "transitions"):
        assert result[key] == rebuild.read_json(CLOSURE / f"rebuilt_{key}.json")
        assert result[key] == rebuild.read_json(
            ROOT / f"research/reproducibility/v2/public_ct_v2_{key}.json")
    assert result["summary"]["accounted_cases"] == 260
    assert result["transitions"]["unaccepted_regressions"] == 0
    registration = rebuild.registration_rebuild(
        CLOSURE, rebuild.read_json(CLOSURE / "registration_inputs.json"))
    assert_rebuilt_values(registration, rebuild.read_json(CLOSURE / "registration_summary.json"))
    historical = rebuild.read_json(
        ROOT / "research/reproducibility/v2/registration_development_summary.json")
    # Public export normalizes machine provenance in the frozen file. Compare
    # recovered numerical sections, not those deliberately normalized bytes.
    assert_rebuilt_values(
        {k: v for k, v in registration.items() if k != "provenance"},
        {k: v for k, v in historical.items() if k != "provenance"})


def test_registration_comparison_rejects_material_or_structural_changes():
    assert_rebuilt_values({"value": 0.1 + 0.2}, {"value": 0.3})
    for actual in ({"value": 0.300001}, {"other": 0.3}, {"value": None}):
        with pytest.raises(AssertionError):
            assert_rebuilt_values(actual, {"value": 0.3})


def test_original_and_normalized_hash_contracts_are_distinct():
    origins = rebuild.read_json(CLOSURE / "provenance.json")
    for name, expected in origins["normalized_members_sha256"].items():
        assert rebuild.digest((CLOSURE / name).read_bytes()) == expected
    inputs = rebuild.read_json(CLOSURE / "inputs.json")
    name = "bhsd-evaluation/records.json"
    assert rebuild.digest(evidence.json_bytes(inputs["after"][name])) != origins["after_members"][name]
    assert origins["historical"] is True
    assert origins["new_inference_run"] is False


def test_every_closure_member_is_allowlisted_and_sensitive_free():
    assert rebuild.MEMBERS <= {p.name for p in CLOSURE.iterdir() if p.is_file()}
    for name in rebuild.MEMBERS:
        data = (CLOSURE / name).read_bytes()
        evidence.check_closure_member(f"{rebuild.DIRECTORY}/{name}", data)
        evidence.refuse_private_identifiers({name: data}, evidence.private_identifiers(ROOT))
    assert not evidence.source_name_allowed(f"{rebuild.DIRECTORY}/private.json")
    assert not evidence.source_name_allowed(f"{rebuild.DIRECTORY}/pixels.nii.gz")


@pytest.mark.parametrize("text", [
    "/mnt/secret/a", "/Users/private/file", "https://private.local/data",
    "https://account.blob.core.windows.net/a?sig=SECRET",
    "DefaultEndpointsProtocol=https;AccountKey=SECRET;", "192.168.1.2",
])
def test_publication_refuses_sensitive_closure_strings(text):
    with pytest.raises(ValueError):
        evidence.check_closure_member(
            f"{rebuild.DIRECTORY}/inputs.json", evidence.json_bytes({"value": text}))


@pytest.mark.parametrize("name", [
    "/source-frozen2/src/autohijdra/../../secret.py",
    "/source-frozen2/src/autohijdra/a.py/source-frozen2/src/autohijdra/a.py",
    "/source-frozen2/private/weights.json", "/unknown/private/records.json",
    "/source-frozen2/src/autohijdra/a\\b.py",
])
def test_frozen_map_refuses_unsafe_or_non_source_paths(name):
    with pytest.raises(ValueError):
        rebuild.frozen_map({name: "a" * 64})


def test_source_verifier_requires_real_bytes_and_semantic_registry(tmp_path):
    source = tmp_path / "source"
    name = "src/autohijdra/example.py"
    (source / name).parent.mkdir(parents=True)
    (source / name).write_bytes(b"pass\n")
    maps = {"cohort": rebuild.frozen_map({
        "/worker/source-frozen2/" + name: rebuild.digest(b"pass\n"),
        "/worker/swin-scoring-20261005/cohort.json": "a" * 64,
    })}
    assert rebuild.verify_source(maps, source)["processing_source_verified"]
    (source / name).write_bytes(b"raise RuntimeError\n")
    assert not rebuild.verify_source(maps, source)["processing_source_verified"]
    registry = "src/autohijdra/resources/models.json"
    (source / registry).parent.mkdir()
    (source / registry).write_bytes(b'{"a":1,"b":2}')
    frozen = b'{\n "b": 2,\n "a": 1\n}\n'
    maps = {"cohort": rebuild.frozen_map({
        "/worker/source-frozen2/" + registry: rebuild.digest(frozen)})}
    assert rebuild.verify_source(maps, source, frozen)["processing_source_verified"]
    (source / registry).write_bytes(b'{"a":3,"b":2}')
    assert not rebuild.verify_source(maps, source, frozen)["processing_source_verified"]


def test_public_cli_rebuild_is_byte_deterministic(tmp_path):
    for name in ("first", "second"):
        subprocess.run([
            sys.executable, "-m", "research.tools.rebuild_public_evidence", "rebuild",
            "--input", str(CLOSURE), "--output", str(tmp_path / name),
        ], cwd=ROOT, check=True, capture_output=True)
    for path in (tmp_path / "first").iterdir():
        assert path.read_bytes() == (tmp_path / "second" / path.name).read_bytes()


def test_archive_refuses_duplicate_symlink_and_traversal_inputs(tmp_path):
    for name in ("../bad.json", "/bad.json"):
        path = tmp_path / "unsafe.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(name, "{}")
        with pytest.raises(ValueError):
            rebuild.archive_jsons(path, [name])
    path = tmp_path / "duplicate.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("a.json", "{}")
        archive.writestr("A.json", "{}")
    with pytest.raises(ValueError, match="duplicate"):
        rebuild.archive_jsons(path, ["a.json"])


def test_acceptance_cannot_hide_unknown_cases():
    inputs = rebuild.read_json(CLOSURE / "inputs.json")
    inputs["accepted_regressions"]["bhsd:unknown"] = "accepted"
    with pytest.raises(ValueError, match="unexamined"):
        rebuild.rebuild(inputs, rebuild.read_json(CLOSURE / "provenance.json"))


def test_case_level_measurement_tampering_is_not_hidden_by_worker_summary():
    inputs = rebuild.read_json(CLOSURE / "inputs.json")
    inputs["after"]["bhsd-evaluation/records.json"][0]["class_confusion"][
        "voxel_counts_rows_predicted_columns_reference"][0][0] += 1
    with pytest.raises(ValueError, match="voxel aggregate"):
        rebuild.rebuild(inputs, rebuild.read_json(CLOSURE / "provenance.json"))
