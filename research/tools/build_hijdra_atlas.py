"""Build a review-pending Hijdra atlas from the licensed Muschelli CT scaffold.

The builder now lives in the installed package
(:mod:`autohijdra.application.atlas_builder`) so that ``autohijdra atlas build``
works from a wheel or an installer. This module keeps the original
source-checkout entry point and names:

    python -m research.tools.build_hijdra_atlas SOURCE DESTINATION

``SOURCE`` holds the five template files; their SHA-256 values are enforced.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from autohijdra.application import atlas_builder as _builder
from autohijdra.application.atlas_builder import (  # noqa: F401 - re-exported names
    REGION_NAMES, SOURCE_HASHES, SOURCE_PATHS, SOURCE_REVISION, sha256,
)


def build(source: Path, destination: Path) -> dict[str, object]:
    # Read this module's SOURCE_HASHES at call time so a caller that rebinds
    # it (the synthetic-scaffold tests do) still controls the check.
    return _builder.build(source, destination, source_hashes=SOURCE_HASHES)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path, help="directory with the five template files")
    parser.add_argument("destination", type=Path, help="atlas directory to create")
    args = parser.parse_args()
    try:
        manifest = build(args.source, args.destination)
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    print(json.dumps(manifest, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
