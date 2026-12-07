"""Stable entry point for the frozen AutoHijdra application.

Started without arguments (a double click) it opens the desktop reviewer.
Started with arguments it runs the same command line as the ``autohijdra``
command of a source or wheel installation, for example::

    AutoHijdra atlas build --accept-noncommercial-license
    AutoHijdra demo synthetic --output demo

so installer users can build the atlas, run the synthetic demo and review
headlessly without a Python environment. On Windows the installed program is
a windowed executable: command output is only visible when it is redirected
to a file or run from a console that captures it.
"""
from __future__ import annotations

import multiprocessing
import os
import sys


def _bootstrap() -> None:
    multiprocessing.freeze_support()
    if getattr(sys, "frozen", False):
        for stream_name in ("stdout", "stderr"):
            if getattr(sys, stream_name) is None:
                setattr(sys, stream_name, open(os.devnull, "w"))


def _command_line_arguments(argv: list[str]) -> list[str]:
    """Arguments meant for the command line, ignoring launcher-injected ones."""
    # macOS passes a process serial number when an app bundle is opened.
    return [argument for argument in argv if not argument.startswith("-psn_")]


def _verify_review_correction(arguments: list[str]) -> int:
    """Packaging smoke-test hook: apply a real source-grid brush correction.

    This deliberately uses the same correction transaction as the desktop,
    not a replacement scoring or review implementation. All imports are
    statically visible to PyInstaller's Analysis; no extra module is needed.
    """
    import argparse
    from pathlib import Path

    import numpy as np

    from autohijdra.application import CaseStore
    from autohijdra.application.corrections import MaskEditor, apply_corrections
    from autohijdra.io import load_nifti
    from autohijdra.pipeline import evidence_header_policy
    from autohijdra.volume import Volume

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    args = parser.parse_args(arguments)
    try:
        store = CaseStore(args.case.parent)
        loaded = store.load_versioned(args.case.stem)
        evidence = loaded.data["evidence"]
        mask = load_nifti(Path(evidence["artifacts"]["mask"]["path"]),
                          header_policy=evidence_header_policy(evidence))
        editor = MaskEditor((mask.data != 0).astype(np.uint8), mask.affine)
        center = tuple(int(value) for value in np.argwhere(editor.data == 0)[0])
        radius = float(min(editor.spacing)) / 4
        if editor.paint(center, axis=2, radius_mm=radius, label=1) != 1:
            raise ValueError("synthetic correction must change exactly one voxel")
        corrected = apply_corrections(
            loaded.data, Volume(editor.data, mask.affine), None,
            args.case.parent / ".artifacts" / args.case.stem,
        )
        store.save_checked(args.case.stem, corrected, expected_token=loaded.token)
    except Exception as error:
        print(f"Error: review workflow correction: {error}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    _bootstrap()
    arguments = _command_line_arguments(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == "--verify-review-correction":
        return _verify_review_correction(arguments[1:])
    if arguments:
        from autohijdra.cli import app

        try:
            app(args=arguments, prog_name="AutoHijdra")
        except SystemExit as exit_request:
            code = exit_request.code
            return code if isinstance(code, int) else (0 if code is None else 1)
        return 0
    from autohijdra.desktop import launch

    return launch()


if __name__ == "__main__":
    raise SystemExit(main())
