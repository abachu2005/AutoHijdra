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


def main(argv: list[str] | None = None) -> int:
    _bootstrap()
    arguments = _command_line_arguments(sys.argv[1:] if argv is None else argv)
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
