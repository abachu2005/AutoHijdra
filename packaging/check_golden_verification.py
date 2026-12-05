"""Compare a current run with frozen coverage contracts, not platform counts."""
import argparse
from importlib import util
import json
from pathlib import Path


_spec = util.spec_from_file_location(
    "verification_contract", Path(__file__).resolve().parents[1]
    / "research/tools/verify_assisted_workflow.py")
_verification = util.module_from_spec(_spec)
_spec.loader.exec_module(_verification)


def _contract(record, label):
    # Frozen records predating profiles were always full/private runs.
    profile = record.get("profile", "full")
    minimums = _verification.required_suites(profile)
    declared = record.get("required_suite_minimums", {})
    if not isinstance(declared, dict) or any(
        type(value) is not int or value < 1 for value in declared.values()
    ) or any(declared.get(suite, 0) < minimum for suite, minimum in minimums.items()):
        raise ValueError(f"{label} required suite contract is weakened or invalid")
    return profile, declared


def check(golden, current, profile="full"):
    minimums = _verification.required_suites(profile)
    golden_profile, golden_minimums = _contract(golden, "frozen")
    current_profile, current_minimums = _contract(current, "current")
    if current_profile != profile:
        raise ValueError("current verification profile does not match requested profile")
    if golden_profile != profile and not (profile == "public" and golden_profile == "full"):
        raise ValueError("frozen verification profile cannot establish requested coverage")
    # A historical full golden can anchor a public rerun without imposing its
    # private-input suite. The public minimum is explicit code, never caller data.
    if golden_profile == profile:
        minimums.update(golden_minimums)
    for suite, minimum in current_minimums.items():
        minimums[suite] = max(minimums.get(suite, 0), minimum)
    if golden.get("status") != "passed" or current.get("status") != "passed":
        raise ValueError("both frozen and current verification must pass")
    if not current.get("source_unchanged"):
        raise ValueError("source changed during current verification")
    counts = current["counts"]
    if counts["failures"] or counts["errors"] or counts["passed"] <= 0:
        raise ValueError("invalid current test outcomes")
    if current.get("desktop_acceptance_skipped"):
        raise ValueError("desktop acceptance cannot be skipped")
    if current.get("required_suite_deficits"):
        raise ValueError("current required suite deficits cannot pass")
    for suite, minimum in minimums.items():
        if current["suite_passed"].get(suite, 0) < minimum:
            raise ValueError(f"missing required passing suite: {suite}")
    return {"status": "passed", "profile": profile, "frozen_profile": golden_profile,
            "required_suite_minimums": minimums,
            "frozen_counts": golden["counts"], "current_counts": counts,
            "comparison": "required suite coverage; exact optional/platform counts may differ"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--golden", type=Path, required=True)
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--profile", choices=("full", "public"), default="full")
    args = parser.parse_args()
    print(json.dumps(check(json.loads(args.golden.read_text(encoding="utf-8")), json.loads(args.current.read_text(encoding="utf-8")),
                           args.profile), indent=2))
