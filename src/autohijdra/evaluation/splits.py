from __future__ import annotations

import hashlib
from collections.abc import Iterable


def patient_group_split(
    patient_ids: Iterable[str],
    *,
    test_fraction: float = 0.2,
    salt: str = "autohijdra-v1",
) -> dict[str, str]:
    """Stable patient-level development/test assignment without leakage."""
    if not 0 < test_fraction < 1:
        raise ValueError("test_fraction must be between zero and one")
    result: dict[str, str] = {}
    threshold = int(test_fraction * 10_000)
    for patient_id in patient_ids:
        value = int.from_bytes(
            hashlib.sha256(f"{salt}:{patient_id}".encode()).digest()[:8], "big"
        ) % 10_000
        result[patient_id] = "test" if value < threshold else "development"
    return result
