import sys
import subprocess


def test_core_import_does_not_load_gui() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, autohijdra; "
            "assert autohijdra.ReviewSession; "
            "assert 'PySide6' not in sys.modules; "
            "assert 'pyqtgraph' not in sys.modules",
        ],
        check=False,
    )
    assert result.returncode == 0


def test_desktop_availability_is_boolean() -> None:
    from autohijdra.desktop import is_available

    assert isinstance(is_available(), bool)
