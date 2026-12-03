"""Cheap safeguards; these do NOT establish Swin runtime or model quality."""
import ast
import copy
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from research.tools import adapt_swin_decoder as runner


def test_peak_rss_reports_positive_bytes():
    value = runner.peak_rss_bytes()
    assert isinstance(value, int)
    assert value > 0


def pairs(delta=.02):
    return [
        {"case_id": case, "status": "completed",
         "baseline": {"dice": .5, "fp": 100, "fn": 100},
         "candidate": {"dice": .5 + delta, "fp": 90, "fn": 90}}
        for case in runner.SPLITS["selection"]
    ]


def test_fixed_disjoint_development_splits():
    runner.validate_splits(runner.SPLITS)
    assert runner.SPLITS == {
        "training": [f"sah_rhuh_{i:03d}" for i in range(4, 14)],
        "selection": [f"sah_rhuh_{i:03d}" for i in range(14, 19)],
        "confirmation": [f"sah_rhuh_{i:03d}" for i in range(19, 24)],
    }
    for role in runner.SPLITS:
        changed = copy.deepcopy(runner.SPLITS)
        changed[role].reverse()
        with pytest.raises(ValueError, match="fixed disjoint"):
            runner.validate_splits(changed)
    changed = copy.deepcopy(runner.SPLITS)
    changed["confirmation"][0] = changed["training"][0]
    with pytest.raises(ValueError, match="fixed disjoint"):
        runner.validate_splits(changed)


def test_gate_requires_complete_selection_only():
    expected = runner.SPLITS["selection"]
    assert runner.acceptance(pairs(), expected)["accepted_for_research"]
    for rows in (pairs()[:-1], pairs()[:-1] + [pairs()[0]], []):
        assert not runner.acceptance(rows, expected)["complete"]
    assert not runner.acceptance(pairs(), runner.SPLITS["confirmation"])["accepted_for_research"]
    rows = pairs()
    rows[0]["status"] = "failed"
    assert not runner.acceptance(rows, expected)["complete"]


@pytest.mark.parametrize("delta,accepted", [(0., False), (.009999, False), (.01, True), (.03, True)])
def test_gate_minimum_mean_improvement(delta, accepted):
    result = runner.acceptance(pairs(delta), runner.SPLITS["selection"])
    assert result["accepted_for_research"] is accepted
    assert result["mean_paired_dice_delta"] == pytest.approx(delta)


@pytest.mark.parametrize("dice,accepted", [(.48, True), (.4799, False)])
def test_gate_allows_at_most_point_zero_two_per_case_loss(dice, accepted):
    rows = pairs(.03)
    rows[0]["candidate"]["dice"] = dice
    assert runner.acceptance(rows, runner.SPLITS["selection"])["accepted_for_research"] is accepted


@pytest.mark.parametrize("field", ["fp", "fn"])
def test_gate_total_errors_nonincreasing_not_per_case(field):
    rows = pairs()
    rows[0]["candidate"][field] = 140  # total equals baseline: allowed
    assert runner.acceptance(rows, runner.SPLITS["selection"])["accepted_for_research"]
    rows[0]["candidate"][field] = 141
    assert not runner.acceptance(rows, runner.SPLITS["selection"])["accepted_for_research"]


@pytest.mark.parametrize("field,value", [
    ("dice", float("nan")), ("dice", float("inf")), ("dice", 1.1), ("dice", -.1),
    ("fp", -1), ("fn", float("inf")), ("fp", 1.5), ("fn", True), ("dice", "bad"),
])
def test_gate_rejects_invalid_metrics(field, value):
    rows = pairs()
    rows[0]["candidate"][field] = value
    assert runner.acceptance(rows, runner.SPLITS["selection"])["reason"] == "invalid_metrics"


def test_select_highest_eligible_mean_with_baseline_and_tie_break():
    rows = {100: pairs(.02), 200: pairs(.04), 300: pairs(.03)}
    result = runner.select_candidate(rows)
    assert result["selected"] == 200
    assert result["clinical_acceptance"] is False
    assert result["confirmation_role"] == "reused_development_assessment_not_held_out"
    rows[300] = pairs(.04)
    assert runner.select_candidate(rows)["selected"] == 200
    rows[200][0]["candidate"]["fp"] = 1000
    assert runner.select_candidate(rows)["selected"] == 300
    rows = {step: pairs(.001) for step in runner.SNAPSHOT_STEPS}
    result = runner.select_candidate(rows)
    assert result["selected"] == "baseline"
    assert not result["accepted_for_research"]


def test_no_promotion_on_incomplete_candidate_search_or_inconsistent_baselines():
    rows = {step: pairs(.02) for step in runner.SNAPSHOT_STEPS}
    rows[300].pop()
    assert runner.select_candidate(rows)["reason"] == "incomplete_candidate_search"
    rows[300] = pairs(.02)
    rows[300][0]["baseline"]["fn"] += 1
    assert runner.select_candidate(rows)["reason"] == "inconsistent_baseline_pairs"
    assert runner.select_candidate({})["selected"] == "baseline"


@pytest.mark.parametrize("name,expected", [
    ("decoder1.transp_conv.conv.weight", True), ("decoder1.conv_block.norm1.weight", True),
    ("out.conv.conv.weight", True), ("decoder2.weight", False),
    ("decoder10.weight", False), ("decoder1_other.weight", False),
    ("swinViT.decoder1.weight", False), ("outlier.weight", False),
])
def test_exact_trainable_name_boundaries(name, expected):
    assert runner.is_trainable_name(name) is expected


class FakeTensor:
    def __init__(self, values):
        self.values = np.asarray(values)
        self.requires_grad = True
        self.grad = None

    def detach(self):
        return self

    def cpu(self):
        return self

    def contiguous(self):
        return self

    def numpy(self):
        return self.values

    def requires_grad_(self, value):
        self.requires_grad = value
        return self


class FakeModel:
    def __init__(self):
        self.parameters_by_name = {
            "encoder.weight": FakeTensor([1.]),
            "decoder2.weight": FakeTensor([2.]),
            "decoder1.weight": FakeTensor([3.]),
            "decoder1.norm.weight": FakeTensor([4.]),
            "out.weight": FakeTensor([5.]),
        }
        self.buffers_by_name = {
            "encoder.running_mean": FakeTensor([0.]),
            "decoder1.norm.running_mean": FakeTensor([0.]),
            "decoder1.norm.running_var": FakeTensor([1.]),
            "decoder1.norm.num_batches_tracked": FakeTensor(np.array(0, dtype=np.int64)),
            "out.running_mean": FakeTensor([0.]),
        }
        self.training = True

    def eval(self):
        self.training = False

    def named_parameters(self):
        return self.parameters_by_name.items()

    def named_buffers(self):
        return self.buffers_by_name.items()


def test_freeze_parameters_and_hash_all_buffers_separately():
    model = FakeModel()
    names = runner.configure_trainable(model)
    assert not model.training
    assert names == ["decoder1.weight", "decoder1.norm.weight", "out.weight"]
    assert all(p.requires_grad == runner.is_trainable_name(name) for name, p in model.named_parameters())
    frozen = runner.frozen_parameter_hash(model)
    buffers = runner.buffer_hash(model)
    model.parameters_by_name["decoder1.weight"] = FakeTensor([99.])
    model.parameters_by_name["out.weight"] = FakeTensor([99.])
    assert runner.frozen_parameter_hash(model) == frozen
    assert runner.buffer_hash(model) == buffers
    model.parameters_by_name["decoder2.weight"] = FakeTensor([99.])
    assert runner.frozen_parameter_hash(model) != frozen
    for name in model.buffers_by_name:
        before = runner.buffer_hash(model)
        model.buffers_by_name[name] = FakeTensor([99.])
        assert runner.buffer_hash(model) != before, name


def test_missing_decoder_parameters_rejected():
    model = FakeModel()
    model.parameters_by_name = {"out.weight": FakeTensor([1.])}
    with pytest.raises(ValueError, match="missing decoder1"):
        runner.configure_trainable(model)


def test_sampling_reproducibility_and_label_only_training():
    image = np.ones((72, 80, 90), dtype=np.float32)
    label = np.zeros_like(image)
    label[5, 70, 60] = 1
    kwargs = {"role": "training", "kind": "foreground"}
    a = runner.sample_center(image, label, rng=np.random.default_rng(2027), **kwargs)
    b = runner.sample_center(image, label, rng=np.random.default_rng(2027), **kwargs)
    assert a == b == {"sampled_voxel": [5, 70, 60], "crop_center": [32, 48, 58]}
    for role in ("selection", "confirmation", "pilot", "reused_development_assessment"):
        with pytest.raises(ValueError, match="ONLY in training"):
            runner.sample_center(image, label, role=role, kind="foreground", rng=np.random.default_rng(0))


def test_ct_sampling_does_not_access_labels():
    class ForbiddenLabel:
        def __array__(self, *args, **kwargs):
            raise AssertionError("CT-only center must never access label")

    image = np.zeros((64, 70, 80), dtype=np.float32)
    image[20, 40, 50] = 1
    result = runner.sample_center(image, ForbiddenLabel(), role="pilot", kind="ct_nonzero",
                                  rng=np.random.default_rng(2027))
    assert result["sampled_voxel"] == [20, 40, 50]
    assert result["crop_center"] == [32, 38, 48]


def test_sampling_empty_foreground_and_unpadded_dimensions_fail():
    data = np.zeros((64, 64, 64))
    for kind in ("foreground", "ct_nonzero"):
        with pytest.raises(ValueError, match="no support"):
            runner.sample_center(data, data, role="training", kind=kind, rng=np.random.default_rng(0))
    with pytest.raises(ValueError, match="pad spatial"):
        runner.sample_center(np.ones((32, 64, 64)), None, role="pilot", kind="ct_nonzero",
                             rng=np.random.default_rng(0))


def image(values, affine=None):
    values = np.asarray(values)
    return SimpleNamespace(shape=values.shape, dataobj=values,
                           affine=np.eye(4) if affine is None else affine)


def test_binary_geometry_and_metrics():
    data = np.zeros((2, 3, 4))
    assert not runner.validate_binary_geometry(image(data), image(data)).any()
    for value in (2, .5, np.nan, np.inf):
        wrong = data.copy()
        wrong[0, 0, 0] = value
        with pytest.raises(ValueError, match="binary"):
            runner.validate_binary_geometry(image(data), image(wrong))
    with pytest.raises(ValueError, match="geometry"):
        runner.validate_binary_geometry(image(data), image(data, np.zeros((4, 4))))
    assert runner.metrics([1, 1, 0, 0], [1, 0, 1, 0]) == {
        "dice": .5, "tp": 1, "fp": 1, "fn": 1,
    }
    assert runner.metrics([0], [0])["dice"] == 1.
    with pytest.raises(ValueError, match="binary"):
        runner.metrics([0, 1], [0, 2])


@pytest.mark.parametrize("pilot", [False, True])
def test_fresh_attempt_records_failure_before_torch_and_never_overwrites(tmp_path, pilot):
    checkpoint = tmp_path / "models/swin/checkpoint.pth"
    checkpoint.parent.mkdir(parents=True)
    checkpoint.write_bytes(b"not the original checkpoint")
    output = tmp_path / "attempt"
    command = [sys.executable, runner.__file__, "--root", str(tmp_path), "--output", str(output)]
    if pilot:
        command.append("--pilot")
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode != 0
    record = json.loads((output / "record.json").read_text())
    assert record["status"] == "failed"
    assert record["error"] == "checkpoint checksum mismatch"
    assert not record["independent_validation"]
    assert not record["production_update"]
    assert record["confirmation_previously_used_in_head_experiment"]
    assert record["confirmation_role"] == "reused_development_assessment_not_held_out"
    assert record["spec_sha256"] == runner.sha256(output / "spec.json")
    spec = json.loads((output / "spec.json").read_text())
    assert spec["steps"] == (10 if pilot else 300)
    assert spec["snapshot_steps"] == ([] if pilot else [100, 200, 300])
    assert spec["runner_sha256"] == runner.sha256(output / "runner-source.py")
    assert spec["checkpoint_sha256"] == runner.CHECKPOINT_SHA256
    assert not list(output.glob("*.pth"))
    assert all(item["completed"] == 0 for item in record["denominators"].values())
    original = {p.name: p.read_bytes() for p in output.iterdir() if p.is_file()}
    repeated = subprocess.run(command, capture_output=True, text=True)
    assert repeated.returncode != 0
    assert original == {p.name: p.read_bytes() for p in output.iterdir() if p.is_file()}


def test_missing_checkpoint_and_write_once_manifest(tmp_path):
    output = tmp_path / "attempt"
    result = subprocess.run(
        [sys.executable, runner.__file__, "--root", str(tmp_path), "--output", str(output), "--pilot"],
        capture_output=True, text=True)
    assert result.returncode != 0
    record = json.loads((output / "record.json").read_text())
    assert record["error_type"] == "FileNotFoundError"
    assert record["status"] == "failed"
    with pytest.raises(FileExistsError):
        runner.write_new_json(output / "spec.json", {"changed": True})


def test_source_contracts_safe_loading_eval_detached_prefix_and_decision_lock():
    source = Path(runner.__file__).read_text()
    tree = ast.parse(source)
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    loads = [node for node in calls if isinstance(node.func, ast.Attribute)
             and isinstance(node.func.value, ast.Name) and node.func.value.id == "torch"
             and node.func.attr == "load"]
    assert len(loads) >= 4
    assert all(any(k.arg == "weights_only" and isinstance(k.value, ast.Constant)
                   and k.value.value is True for k in node.keywords) for node in loads)
    assert not any(isinstance(node.func, ast.Attribute) and node.func.attr == "train" for node in calls)
    assert "model.decoder1.register_forward_pre_hook(capture)" in source
    assert "tuple(t.detach() for t in inputs)" in source
    assert "with torch.no_grad():" in source
    assert "torch.allclose(full_logits, cached_logits" in source
    assert 'model.out(model.decoder1(*tensors["inputs"]))' in source
    assert 'mode=("bilinear", "nearest")' in source
    assert 'transform({"image": str(image_path)})' in source
    assert source.index('freeze_json("selection-decision.json"') < source.index(
        'evaluate(case, selected, "reused_development_assessment")')
    assert "class ExperimentInterrupted(BaseException)" in source


def test_real_torch_tiny_decoder_cache_backward_and_frozen_buffers(tmp_path):
    """Runs without MONAI when torch exists; NOT a Swin feasibility substitute."""
    torch = pytest.importorskip("torch")

    class Decoder(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.conv = torch.nn.Conv3d(4, 2, 1)
            self.norm = torch.nn.BatchNorm3d(2)

        def forward(self, hidden, skip):
            return self.norm(self.conv(torch.cat((hidden, skip), dim=1)))

    class Model(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.encoder = torch.nn.Conv3d(1, 2, 1)
            self.decoder1 = Decoder()
            self.out = torch.nn.Conv3d(2, 2, 1)

        def forward(self, x):
            hidden = self.encoder(x)
            return self.out(self.decoder1(hidden, hidden * .5))

    torch.manual_seed(2027)
    model = Model()
    runner.configure_trainable(model)
    frozen, buffers = runner.frozen_parameter_hash(model), runner.buffer_hash(model)
    trainable = runner.trainable_parameter_hash(model)
    x, y = torch.randn(1, 1, 4, 4, 4), torch.ones(1, 1, 4, 4, 4).long()
    path = tmp_path / "cache.pt"
    result = runner.cache_prefix(model, x, y, path)
    assert result["parity_passed"] and result["max_abs_logit_error"] <= runner.PARITY_ATOL
    cached = torch.load(path, map_location="cpu", weights_only=True)
    assert isinstance(cached["inputs"], tuple) and len(cached["inputs"]) == 2
    assert all(not tensor.requires_grad for tensor in cached["inputs"])
    optimizer = torch.optim.Adam([p for p in model.parameters() if p.requires_grad], lr=1e-4)
    for _ in range(10):
        optimizer.zero_grad(set_to_none=True)
        loss = torch.nn.functional.cross_entropy(model.out(model.decoder1(*cached["inputs"])), y[:, 0])
        loss.backward()
        assert all(p.grad is None for name, p in model.named_parameters() if not runner.is_trainable_name(name))
        optimizer.step()
    assert runner.frozen_parameter_hash(model) == frozen
    assert runner.buffer_hash(model) == buffers
    assert runner.trainable_parameter_hash(model) != trainable
    assert all(not module.training for module in model.modules())
    with pytest.raises(FileExistsError):
        runner.cache_prefix(model, x, y, path)
