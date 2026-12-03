"""Stable entry point for the frozen AutoHijdra desktop application."""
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


def main() -> int:
    _bootstrap()
    from autohijdra.desktop import launch

    return launch()


if __name__ == "__main__":
    raise SystemExit(main())
