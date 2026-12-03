"""Perform safe structural and launch checks on a PyInstaller onedir build."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path


def find_executable(app: Path) -> Path:
    candidates = [
        app / "Contents" / "MacOS" / "AutoHijdra",
        app / ("AutoHijdra.exe" if os.name == "nt" else "AutoHijdra"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"no AutoHijdra executable found under {app}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", required=True, type=Path)
    parser.add_argument(
        "--launch",
        action="store_true",
        help="start the GUI briefly with Qt offscreen, then terminate it",
    )
    args = parser.parse_args(argv)

    executable = find_executable(args.app.resolve())
    if executable.stat().st_size == 0:
        print(f"FAIL: empty executable: {executable}", file=sys.stderr)
        return 1
    print(f"OK: executable exists: {executable}")

    bundle_root = executable.parent
    model_registry = list(args.app.rglob("models.json"))
    if not model_registry:
        print(f"FAIL: models.json missing under {bundle_root}", file=sys.stderr)
        return 1
    print(f"OK: model registry included: {model_registry[0]}")

    forbidden = ("*.pth", "*.pt", "*.ckpt", "*.onnx")
    weights = [path for pattern in forbidden for path in args.app.rglob(pattern)]
    if weights:
        print("FAIL: model-weight-like files were bundled:", file=sys.stderr)
        for path in weights:
            print(f"  {path}", file=sys.stderr)
        return 1
    print("OK: no model weight files detected")

    if args.launch:
        env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
        process = subprocess.Popen(
            [str(executable)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(timeout=10)
            print("OK: GUI remained alive for offscreen smoke interval")
        else:
            stdout, stderr = process.communicate()
            print(stderr or stdout, file=sys.stderr)
            print(f"FAIL: GUI exited early with {process.returncode}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
