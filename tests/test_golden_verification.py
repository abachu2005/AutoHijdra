import importlib.util
from pathlib import Path

import pytest


path = Path(__file__).resolve().parents[1] / "packaging/check_golden_verification.py"
spec = importlib.util.spec_from_file_location("golden_checker", path)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


def record(passed, profile="full"):
    minimums = checker._verification.required_suites(profile)
    return {"status": "passed", "source_unchanged": True,
            "profile": profile,
            "counts": {"passed": passed, "failures": 0, "errors": 0},
            "required_suite_minimums": minimums, "suite_passed": minimums.copy()}


def test_optional_counts_can_differ_without_losing_required_coverage():
    assert checker.check(record(550), record(560))["status"] == "passed"


def test_missing_required_suite_is_not_hidden_by_large_total():
    current = record(999)
    current["suite_passed"] = {}
    with pytest.raises(ValueError, match="required"):
        checker.check(record(550), current)


def test_changed_source_cannot_pass():
    current = record(550)
    current["source_unchanged"] = False
    with pytest.raises(ValueError, match="changed"):
        checker.check(record(550), current)


def test_public_rerun_uses_fixed_public_contract_against_legacy_full_golden():
    golden = record(550)
    del golden["profile"]
    current = record(400, "public")
    result = checker.check(golden, current, "public")
    assert result["profile"] == "public"
    assert result["frozen_profile"] == "full"
    assert "test_research_package" not in result["required_suite_minimums"]
    assert "test_public_ct_evaluation" in result["required_suite_minimums"]


def test_full_still_requires_private_spreadsheet_coverage():
    current = record(999)
    del current["suite_passed"]["test_research_package"]
    with pytest.raises(ValueError, match="test_research_package"):
        checker.check(record(550), current)


@pytest.mark.parametrize("suite", checker._verification.required_suites("public"))
def test_public_cannot_hide_missing_suite_with_large_totals(suite):
    current = record(999, "public")
    del current["suite_passed"][suite]
    with pytest.raises(ValueError, match=suite):
        checker.check(record(550), current, "public")


@pytest.mark.parametrize("label", ["golden", "current"])
@pytest.mark.parametrize("profile", ["full", "public"])
def test_caller_cannot_weaken_declared_contract(label, profile):
    golden, current = record(550, profile), record(560, profile)
    target = golden if label == "golden" else current
    target["required_suite_minimums"] = {"test_domain": 1}
    with pytest.raises(ValueError, match="weakened"):
        checker.check(golden, current, profile)


@pytest.mark.parametrize("value", [0, -1, True, "1", 1.0])
def test_invalid_declared_minimum_rejected(value):
    current = record(560, "public")
    current["required_suite_minimums"]["test_domain"] = value
    with pytest.raises(ValueError, match="invalid"):
        checker.check(record(550), current, "public")


@pytest.mark.parametrize("golden_profile,current_profile,requested", [
    ("full", "full", "public"),
    ("full", "public", "full"),
    ("public", "full", "full"),
])
def test_profile_mismatch_is_rejected(golden_profile, current_profile, requested):
    with pytest.raises(ValueError, match="profile"):
        checker.check(record(550, golden_profile), record(560, current_profile), requested)


def test_unlabelled_run_cannot_claim_public_coverage():
    current = record(560, "public")
    del current["profile"]
    with pytest.raises(ValueError):
        checker.check(record(550), current, "public")


def test_same_profile_retains_stronger_frozen_minimums():
    golden = record(550, "public")
    golden["required_suite_minimums"]["test_domain"] = 2
    with pytest.raises(ValueError, match="test_domain"):
        checker.check(golden, record(560, "public"), "public")


def test_current_declared_stronger_minimum_must_also_be_executed():
    current = record(560, "public")
    current["required_suite_minimums"]["test_domain"] = 2
    with pytest.raises(ValueError, match="test_domain"):
        checker.check(record(550), current, "public")


def test_unknown_profile_is_rejected():
    current = record(560)
    current["profile"] = "arbitrary"
    with pytest.raises(ValueError, match="profile"):
        checker.check(record(550), current)
