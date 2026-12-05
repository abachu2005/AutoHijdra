import hashlib
import json
import zipfile

import pytest

from research.tools.summarize_public_freeze import parse_expectation, summarize


def test_partial_cohort_cannot_be_packaged_as_terminal(tmp_path):
    archive = tmp_path / "partial.zip"
    with zipfile.ZipFile(archive, "w") as source:
        source.writestr("bhsd-evaluation-corrected/records.json", "[]")
    rio = tmp_path / "rio.json"
    rio.write_text('{"status": "verified"}')
    with pytest.raises(ValueError, match="selection record"):
        summarize(archive, rio, release="v9.9.9")
    with zipfile.ZipFile(archive, "a") as source:
        source.writestr("bhsd-eligibility.json", '{"screened": 0, "selected": 0, "records": []}')
    with pytest.raises(ValueError, match="terminal"):
        summarize(archive, rio, release="v9.9.9")


def test_complete_terminal_cohorts_preserve_distinct_denominators(tmp_path):
    archive = tmp_path / "complete.zip"
    with zipfile.ZipFile(archive, "w") as source:
        for directory, count in (("bhsd-evaluation-corrected", 109), ("seg-cq500-evaluation-corrected", 51)):
            records = json.dumps([{"case_id": f"case_{n}", "status": "completed"} for n in range(count)]).encode()
            summary = {
                "records_sha256": hashlib.sha256(records).hexdigest(),
                "attempted": count, "completed": count, "failed": 0,
                "run_spec_sha256": "a" * 64,
            }
            source.writestr(f"{directory}/records.json", records)
            source.writestr(f"{directory}/summary.json", json.dumps(summary))
        source.writestr("bhsd-eligibility.json", json.dumps({
            "screened": 192, "selected": 109,
            "records": [{"eligible": n < 109} for n in range(192)],
        }))
    rio = tmp_path / "rio.json"
    rio.write_text('{"status": "verified", "original_runs_historical": true, '
                   '"attempted": 100, "completed": 100}')
    with pytest.raises(ValueError, match="name the release"):
        summarize(archive, rio)
    result = summarize(archive, rio, expect=parse_expectation("v0.1.1"))
    assert result["release"] == "v0.1.1"
    assert result["attempted"] == result["completed"] == 260
    assert result["cohort_summaries_not_pooled"]
    assert result["bhsd_selection"]["excluded_no_SAH"] == 83
    assert result["rio_hortega"]["original_runs_historical"]
    assert result["instance"]["attempted"] == 0


def write_results(root, cohorts, *, screened, selected):
    """A run directory as the generators and the runner leave it."""
    for directory, (completed, failed) in cohorts.items():
        records = json.dumps(
            [{"case_id": f"case_{n}", "status": "completed" if n < completed else "failed"}
             for n in range(completed + failed)]).encode()
        (root / directory).mkdir(parents=True)
        (root / directory / "records.json").write_bytes(records)
        (root / directory / "summary.json").write_text(json.dumps({
            "records_sha256": hashlib.sha256(records).hexdigest(),
            "denominator": completed + failed, "attempted": completed + failed,
            "completed": completed, "failed": failed, "run_spec_sha256": "b" * 64,
        }))
        (root / directory / "run_spec.json").write_text(
            json.dumps({"denominator": completed + failed}))
    (root / "bhsd-eligibility.json").write_text(json.dumps({
        "screened": screened, "selected": selected,
        "records": [{"eligible": n < selected} for n in range(screened)],
    }))


def test_counts_come_from_the_results_not_from_the_tool(tmp_path):
    """A run of any size is summarized; nothing about v0.1.1 is assumed."""
    results = tmp_path / "run"
    write_results(results, {"bhsd-evaluation": (5, 2), "seg-cq500-evaluation": (3, 0)},
                  screened=12, selected=7)
    rio = tmp_path / "rio.json"
    rio.write_text('{"status": "verified", "attempted": 4, "completed": 4}')
    result = summarize(None, rio, results=results, release="v9.9.9")
    assert result["release"] == "v9.9.9"
    assert (result["attempted"], result["completed"], result["failed"]) == (14, 12, 2)
    assert result["bhsd_selection"] == {
        "screened": 12, "selected": 7, "excluded_no_SAH": 5,
        "criterion": "every annotated SAH-positive scan; fixed before inference"}
    assert "among 12 BHSD volumes" in result["cohorts"]["bhsd"]["evaluation_scope"]
    assert result["initial_contract_failure"]["status"] == "not_applicable"
    assert result["provenance"]["retrieved_archive_sha256"] is None
    # Explicit expectations are assertions about the results, not substitutes for them.
    assert summarize(None, rio, results=results, release="v9.9.9",
                     expect=parse_expectation("attempted=14,bhsd=7,seg_cq500=3,rio_hortega=4"))
    with pytest.raises(ValueError, match="bhsd: expected 109 cases, results hold 7"):
        summarize(None, rio, results=results, release="v9.9.9",
                  expect=parse_expectation("bhsd=109"))
    with pytest.raises(ValueError, match="contradicts"):
        summarize(None, rio, results=results, release="v9.9.9",
                  expect=parse_expectation("v0.1.1"))


def test_inconsistent_results_are_refused(tmp_path):
    results = tmp_path / "run"
    write_results(results, {"bhsd-evaluation": (5, 2), "seg-cq500-evaluation": (3, 0)},
                  screened=12, selected=7)
    (results / "bhsd-evaluation/run_spec.json").write_text('{"denominator": 9}')
    rio = tmp_path / "rio.json"
    rio.write_text('{"status": "verified", "attempted": 4, "completed": 4}')
    with pytest.raises(ValueError, match="denominator"):
        summarize(None, rio, results=results, release="v9.9.9")
    with pytest.raises(ValueError, match="exactly one"):
        summarize(tmp_path / "archive.zip", rio, results=results, release="v9.9.9")


def test_frozen_v0_1_1_summary_is_reproduced_byte_for_byte(tmp_path):
    """The committed summary must stay reproducible from the maintainers' archive."""
    from pathlib import Path

    frozen = Path(__file__).resolve().parents[1] / "reproducibility"
    archive = frozen / "public-evaluation-terminal-20261203.zip"
    committed = frozen / "public_freeze_terminal_summary_20261203.json"
    if not archive.is_file() or not committed.is_file():
        pytest.skip("the results archive is not part of this checkout")
    result = summarize(archive, frozen / "rio_integrity_audit.json",
                       expect=parse_expectation("v0.1.1"))
    rebuilt = (json.dumps(result, indent=2, allow_nan=False) + "\n").encode()
    assert rebuilt == committed.read_bytes()
