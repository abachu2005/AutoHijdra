import json

import pytest

from research.tools.summarize_registration_timing import summarize


def inputs(root):
    for cohort in ("bhsd", "cq500", "rio"):
        for mode in ("new", "old"):
            name = f"{cohort}-{mode}-timing-dev3q.json"
            for folder in ("results", "status"):
                (root / folder).mkdir(exist_ok=True)
            result = {
                "partial": False, "denominator": 8,
                "cases": [{"status": "completed", "seconds_total": n + 1} for n in range(8)],
                "localization_sha256": "a" * 64,
                "itk_global_default_threads_env": "4",
                "settings": {"REGISTRATION_THREADS": 1},
                "cpu_count": 4, "simpleitk": "test", "numpy": "test",
            }
            (root / "results" / name).write_text(json.dumps(result))
            (root / "status" / name).write_text(json.dumps({
                "status": "completed", "runtime_seconds": 36,
            }))


def test_terminal_timings_stay_separate_and_descriptive(tmp_path):
    inputs(tmp_path)
    report = summarize(tmp_path)
    assert report["reader_time_savings"] is False
    assert set(report["cohorts"]) == {"bhsd", "cq500", "rio"}
    assert report["cohorts"]["bhsd"]["new"]["seconds_total_observed"]["median"] == 4.5
    assert report == summarize(tmp_path)


def test_partial_sample_is_not_called_complete(tmp_path):
    inputs(tmp_path)
    path = tmp_path / "results/bhsd-new-timing-dev3q.json"
    result = json.loads(path.read_text())
    result["partial"] = True
    path.write_text(json.dumps(result))
    with pytest.raises(ValueError, match="not terminal"):
        summarize(tmp_path)
