"""Optional AutoHijdra desktop application.

Importing this module is safe without PySide6 or pyqtgraph installed.
"""

from __future__ import annotations


def is_available() -> bool:
    try:
        import PySide6  # noqa: F401
        import pyqtgraph  # noqa: F401
    except ImportError:
        return False
    return True


def launch(case_path: str | None = None) -> int:
    if not is_available():
        raise RuntimeError(
            "Desktop dependencies are not installed. "
            "Install AutoHijdra with the 'desktop' extra."
        )
    from .app import launch as _launch

    return _launch(case_path)


__all__ = ["is_available", "launch"]
