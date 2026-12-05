"""Local metadata validation must precede any remote deposition writes."""
import importlib.util
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("publish_zenodo", ROOT / "packaging/publish_zenodo.py")
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)


def metadata():
    return json.loads((ROOT / "packaging/zenodo_metadata.json").read_text())


def test_prepared_software_metadata_is_unwrapped_and_valid():
    assert publisher.validate_metadata(metadata())["version"] == "0.2.0"


@pytest.mark.parametrize("key", ["title", "description", "version", "license", "creators"])
def test_missing_required_metadata_is_rejected(key):
    payload = metadata()
    del payload[key]
    with pytest.raises(ValueError):
        publisher.validate_metadata(payload)


def test_wrapped_metadata_and_nonsoftware_upload_are_rejected():
    with pytest.raises(ValueError):
        publisher.validate_metadata({"metadata": metadata()})
    payload = metadata()
    payload["upload_type"] = "dataset"
    with pytest.raises(ValueError):
        publisher.validate_metadata(payload)
