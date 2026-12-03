"""Explicit input-domain and reference semantics for segmentation evaluation.

Metadata is supplied from dataset documentation, not inferred from a favorable
overlap score. These checks establish compatibility declarations, not accuracy.
"""

from typing import Any, Mapping

import numpy as np


def validate_case_contract(item: Mapping[str, Any], model: Mapping[str, Any]) -> None:
    domain = item.get("input_domain")
    expected = model.get("input_domain")
    if not isinstance(domain, str) or not domain or not isinstance(expected, str) or not expected:
        raise ValueError("case and model must explicitly declare input_domain")
    if domain != expected:
        raise ValueError(
            f"incompatible input domains: case={domain!r}, model={expected!r}; "
            "use compatible source images or a separately validated model"
        )
    if not item.get("input_domain_source"):
        raise ValueError("input domain requires a dataset documentation source")
    if item.get("reference"):
        semantics = item.get("reference_semantics")
        if not isinstance(semantics, Mapping) or not semantics.get("source"):
            raise ValueError("reference requires source-linked label semantics")
        if semantics.get("target") != "SAH_IVH":
            raise ValueError("reference target must explicitly match model SAH_IVH")
        for name in ("allowed_labels", "foreground_labels"):
            labels = semantics.get(name)
            if (
                not isinstance(labels, list) or not labels
                or any(type(label) is not int or label < 0 for label in labels)
                or len(labels) != len(set(labels))
            ):
                raise ValueError(f"reference {name} must be unique nonnegative integers")
        if 0 in semantics["foreground_labels"] or not set(
            semantics["foreground_labels"]
        ).issubset(semantics["allowed_labels"]):
            raise ValueError("reference foreground must exclude background and be allowed")


def reference_blood_mask(data: np.ndarray, semantics: Mapping[str, Any]) -> np.ndarray:
    """Select declared target labels; never treat arbitrary multiclass IDs as blood."""
    if not np.isfinite(data).all() or not np.equal(data, np.floor(data)).all():
        raise ValueError("reference contains non-finite or non-integer labels")
    if not set(np.unique(data)).issubset(semantics["allowed_labels"]):
        raise ValueError("reference contains undeclared labels")
    return np.isin(data, semantics["foreground_labels"])
