from pathlib import Path

import pytest

from autohijdra.application import CREATE_ONLY, CaseConflictError, CaseStore


def test_checked_save_detects_stale_editor(tmp_path: Path) -> None:
    store = CaseStore(tmp_path)
    created = store.save_checked("case", {"value": 1}, expected_token=CREATE_ONLY)
    first = store.load_versioned("case")
    second = store.load_versioned("case")
    assert first.token == second.token == created.token

    saved = store.save_checked("case", {"value": 2}, expected_token=first.token)
    assert saved.token != first.token
    with pytest.raises(CaseConflictError):
        store.save_checked("case", {"value": 3}, expected_token=second.token)
    assert store.load("case") == {"value": 2}


def test_create_only_refuses_existing_case(tmp_path: Path) -> None:
    store = CaseStore(tmp_path)
    store.save_checked("case", {"value": 1}, expected_token=CREATE_ONLY)
    with pytest.raises(CaseConflictError):
        store.save_checked("case", {"value": 2}, expected_token=CREATE_ONLY)
