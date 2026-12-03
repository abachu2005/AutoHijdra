# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir build for the AutoHijdra desktop reviewer."""
import os
import sys

from PyInstaller.utils.hooks import collect_all, collect_data_files

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
ENTRY = os.path.join(SPECPATH, "autohijdra_app.py")
APP_NAME = "AutoHijdra"

sys.path.insert(0, SPECPATH)
try:
    from sync_version import read_version
    APP_VERSION = read_version(ROOT)
finally:
    sys.path.remove(SPECPATH)

datas = collect_data_files("autohijdra")
binaries = []
hiddenimports = ["PySide6.QtSvg", "PySide6.QtPrintSupport"]
for package in ("nibabel", "pydicom", "pyqtgraph"):
    package_data, package_binaries, package_hidden = collect_all(package)
    datas += package_data
    binaries += package_binaries
    hiddenimports += package_hidden
# AutoHijdra imports only scipy.ndimage. Let PyInstaller's SciPy hooks collect
# its compiled dependencies without recursively bundling SciPy's test suite.
hiddenimports += ["scipy.ndimage"]

# nnU-Net and the Charité research weights are deliberately external. The user
# supplies a licensed local runtime, model file, and SHA-256 when needed.
excludes = [
    "torch",
    "torchvision",
    "nnunet",
    "nnunetv2",
    "tensorflow",
    "pytest",
    "IPython",
    "jupyter",
    "PyQt5",
    "PyQt6",
]

a = Analysis(
    [ENTRY],
    pathex=[os.path.join(ROOT, "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    console=False,
    debug=False,
    strip=False,
    upx=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=APP_NAME,
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        bundle_identifier="org.autohijdra.desktop",
        info_plist={
            "CFBundleName": APP_NAME,
            "CFBundleDisplayName": APP_NAME,
            "CFBundleShortVersionString": APP_VERSION,
            "CFBundleVersion": APP_VERSION,
            "NSHighResolutionCapable": True,
            "NSHumanReadableCopyright": "Research use only; not a medical device.",
        },
    )
