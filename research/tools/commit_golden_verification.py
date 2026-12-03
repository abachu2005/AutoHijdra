"""Write JSON-only golden evidence from a successful immutable-source run."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from research.tools.build_technical_evidence import redact_public


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("research/golden"))
    args = parser.parse_args()
    verification = json.loads((args.run / "verification.json").read_text())
    if verification["status"] != "passed" or not verification["source_unchanged"]:
        raise ValueError("cannot freeze a failed or source-changed verification")
    if verification["counts"]["errors"] or verification["counts"]["failures"]:
        raise ValueError("cannot freeze failed tests")
    public = redact_public(verification)
    public.update(release="v0.1.1", historical=False)
    # Required fields survive redaction and remain machine-readable for CI.
    for key in ("counts", "suite_passed", "required_suite_minimums", "source_unchanged",
                "desktop_acceptance_skipped", "required_suite_deficits"):
        public[key] = verification[key]
    args.output.mkdir(parents=True, exist_ok=True)
    for name, value in (
        ("assisted_verification.json", public),
        ("source_manifest.json", json.loads((args.run / "source_manifest.json").read_text())),
    ):
        path = args.output / name
        if path.exists():
            raise FileExistsError("golden evidence already exists; do not overwrite silently")
        path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")
    print(json.dumps(public["counts"]))


if __name__ == "__main__":
    main()
