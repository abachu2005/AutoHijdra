import hashlib
import json
import zipfile

import pytest

from research.tools.summarize_public_freeze import summarize


def test_partial_cohort_cannot_be_packaged_as_terminal(tmp_path):
    archive = tmp_path / "partial.zip"
    with zipfile.ZipFile(archive, "w") as source:
        source.writestr("bhsd-evaluation-corrected/records.json", "[]")
    rio = tmp_path / "rio.json"
    rio.write_text('{"status": "verified"}')
    with pytest.raises(ValueError, match="terminal"):
        summarize(archive, rio)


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
    rio.write_text('{"status": "verified", "original_runs_historical": true}')
    result = summarize(archive, rio)
    assert result["attempted"] == result["completed"] == 260
    assert result["cohort_summaries_not_pooled"]
    assert result["bhsd_selection"]["excluded_no_SAH"] == 83
    assert result["rio_hortega"]["original_runs_historical"]
    assert result["instance"]["attempted"] == 0
