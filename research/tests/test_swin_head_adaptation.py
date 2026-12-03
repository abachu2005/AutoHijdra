"""Lightweight experiment safeguards, not model-quality or training evidence."""
import ast
import copy
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from research.tools import adapt_swin_head as runner


def image(data=None, affine=None):
    values = np.zeros((2, 3, 4)) if data is None else np.asarray(data)
    return SimpleNamespace(shape=values.shape, affine=np.eye(4) if affine is None else affine,
                           dataobj=values)


def test_fixed_disjoint_development_splits():
    runner.validate_splits(runner.SPLITS)
    assert runner.SPLITS == {
        "training": [f"sah_rhuh_{i:03d}" for i in range(4, 14)],
        "selection": [f"sah_rhuh_{i:03d}" for i in range(14, 19)],
        "confirmation": [f"sah_rhuh_{i:03d}" for i in range(19, 24)],
    }
    changed = copy.deepcopy(runner.SPLITS)
    changed["confirmation"][0] = changed["training"][0]
    with pytest.raises(ValueError, match="fixed disjoint"):
        runner.validate_splits(changed)
    changed = copy.deepcopy(runner.SPLITS)
    changed["selection"].reverse()
    with pytest.raises(ValueError, match="fixed disjoint"):
        runner.validate_splits(changed)


def test_binary_geometry_preserves_empty_and_positive_annotations():
    assert not runner.validate_binary_geometry(image(), image()).any()
    label = np.zeros((2, 3, 4))
    label[0, 1, 1] = 1
    assert runner.validate_binary_geometry(image(), image(label)).sum() == 1


@pytest.mark.parametrize("value", [2, -1, .5, np.nan, np.inf])
def test_binary_geometry_rejects_invalid_labels(value):
    label = np.zeros((2, 3, 4))
    label[0, 0, 0] = value
    with pytest.raises(ValueError, match="binary"):
        runner.validate_binary_geometry(image(), image(label))


def test_geometry_requires_source_shape_affine_and_nonsingular_grid():
    with pytest.raises(ValueError, match="geometry"):
        runner.validate_binary_geometry(image(), image(np.zeros((3, 3, 4))))
    translated = np.eye(4)
    translated[0, 3] = 1
    with pytest.raises(ValueError, match="geometry"):
        runner.validate_binary_geometry(image(), image(affine=translated))
    for bad in (np.zeros((4, 4)), np.full((4, 4), np.nan)):
        with pytest.raises(ValueError, match="geometry"):
            runner.validate_binary_geometry(image(affine=bad), image(affine=bad))
    with pytest.raises(ValueError, match="geometry"):
        runner.validate_binary_geometry(image(np.zeros((2, 3, 4, 1))), image(np.zeros((2, 3, 4, 1))))


def test_pairwise_metrics_count_errors_and_empty_convention():
    assert runner.metrics([1, 1, 0, 0], [1, 0, 1, 0]) == {
        "dice": .5, "tp": 1, "fp": 1, "fn": 1,
    }
    assert runner.metrics([0, 0], [0, 0])["dice"] == 1
    assert runner.metrics([0, 0], [1, 0])["fp"] == 1
    assert runner.metrics([1, 0], [0, 0])["fn"] == 1
    with pytest.raises(ValueError, match="binary"):
        runner.metrics([1, 0], [2, 0])
    with pytest.raises(ValueError, match="matching"):
        runner.metrics([1, 0], [1])


def pairs():
    return [{"case_id": case, "status": "completed", "baseline": {"dice": .5, "fp": 10, "fn": 10},
             "candidate": {"dice": .6, "fp": 9, "fn": 9}} for case in runner.SPLITS["selection"]]


def test_acceptance_is_selection_only_complete_and_paired():
    rows = pairs()
    expected = runner.SPLITS["selection"]
    assert runner.acceptance(rows, expected)["accepted_for_research"]
    assert not runner.acceptance(rows[:-1], expected)["accepted_for_research"]
    assert not runner.acceptance(rows[:-1] + [rows[0]], expected)["accepted_for_research"]
    assert not runner.acceptance(rows, runner.SPLITS["confirmation"])["accepted_for_research"]
    rows[0]["status"] = "failed"
    assert not runner.acceptance(rows, expected)["accepted_for_research"]
    rows[0]["status"] = "completed"
    for row in rows:
        row["candidate"] = dict(row["baseline"])
    assert not runner.acceptance(rows, expected)["accepted_for_research"]


@pytest.mark.parametrize("field,value", [("dice", .49), ("dice", float("nan")),
                                       ("fp", 100), ("fn", 100)])
def test_acceptance_rejects_case_regression_or_total_error_increase(field, value):
    rows = pairs()
    rows[0]["candidate"][field] = value
    assert not runner.acceptance(rows, runner.SPLITS["selection"])["accepted_for_research"]


class FakeTensor:
    """Only the CPU tensor interface required by the backbone digest."""
    def __init__(self, values):
        self.values = np.asarray(values)

    def detach(self):
        return self

    def cpu(self):
        return self

    def contiguous(self):
        return self

    def numpy(self):
        return self.values


def test_backbone_hash_includes_batchnorm_buffers_but_excludes_head():
    state = {"encoder.weight": FakeTensor([1., 2.]),
             "encoder.running_mean": FakeTensor([0.]),
             "encoder.num_batches_tracked": FakeTensor(np.array(0, dtype=np.int64)),
             "out.conv.conv.weight": FakeTensor([3.])}
    initial = runner.backbone_hash(state)
    state["out.conv.conv.weight"] = FakeTensor([99.])
    assert runner.backbone_hash(state) == initial
    state["encoder.num_batches_tracked"] = FakeTensor(np.array(1, dtype=np.int64))
    assert runner.backbone_hash(state) != initial
    state["encoder.num_batches_tracked"] = FakeTensor(np.array(0, dtype=np.int64))
    state["encoder.running_mean"] = FakeTensor([.01])
    assert runner.backbone_hash(state) != initial


def test_fresh_attempt_records_checkpoint_failure_without_torch(tmp_path):
    checkpoint = tmp_path / "models/swin/checkpoint.pth"
    checkpoint.parent.mkdir(parents=True)
    checkpoint.write_bytes(b"not a trusted checkpoint")
    output = tmp_path / "attempt"
    result = subprocess.run(
        [sys.executable, runner.__file__, "--root", str(tmp_path), "--output", str(output)],
        capture_output=True, text=True,
    )
    assert result.returncode != 0
    record = json.loads((output / "record.json").read_text())
    assert record["status"] == "failed"
    assert record["error"] == "checkpoint checksum mismatch"
    assert record["independent_validation"] is False
    assert record["production_update"] is False
    assert record["spec_sha256"] == runner.sha256(output / "spec.json")
    assert record["checkpoint_sha256"] == runner.sha256(checkpoint)
    assert record["denominators"] == {
        "training": {"planned": 10, "completed": 0, "failed_or_not_completed": 10},
        "selection": {"planned": 5, "completed": 0, "failed_or_not_completed": 5},
        "confirmation": {"planned": 5, "completed": 0, "failed_or_not_completed": 5},
    }
    assert not (output / "candidate-research-only.pth").exists()
    before = (output / "record.json").read_bytes()
    repeated = subprocess.run(
        [sys.executable, runner.__file__, "--root", str(tmp_path), "--output", str(output)],
        capture_output=True, text=True,
    )
    assert repeated.returncode != 0
    assert (output / "record.json").read_bytes() == before


def test_missing_checkpoint_leaves_terminal_record(tmp_path):
    output = tmp_path / "attempt"
    result = subprocess.run(
        [sys.executable, runner.__file__, "--root", str(tmp_path), "--output", str(output)],
        capture_output=True, text=True,
    )
    assert result.returncode != 0
    record = json.loads((output / "record.json").read_text())
    assert record["status"] == "failed"
    assert record["error_type"] == "FileNotFoundError"


def test_source_contracts_for_safe_loading_and_frozen_evaluation():
    source = Path(runner.__file__).read_text()
    tree = ast.parse(source)
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    loads = [node for node in calls if isinstance(node.func, ast.Attribute)
             and isinstance(node.func.value, ast.Name) and node.func.value.id == "torch"
             and node.func.attr == "load"]
    assert len(loads) == 3
    assert all(any(k.arg == "weights_only" and isinstance(k.value, ast.Constant) and k.value.value is True
                   for k in node.keywords) for node in loads)
    assert not any(isinstance(node.func, ast.Attribute) and node.func.attr == "train" for node in calls)
    assert 'transform({"image": str(image_path)})' in source
    assert 'mode=("bilinear", "nearest")' in source
    assert 'for epoch in range(3)' in source and 'for _ in range(20)' in source
    assert 'lr=1e-4' in source and 'include_background=False' in source
    assert 'model.eval()' in source
    assert source.index('record["selection_decision"] = acceptance(') < source.index('record.update(status="completed"')
